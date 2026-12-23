"""QQ Zone threads, original message identities and receipt-backed targets (D398)."""

import json
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from sqlite3 import Connection
from typing import Any, NamedTuple
from uuid import uuid4

from aureus.attention.experience import OBSERVATIONS_PER_GROUP
from aureus.heartbeat.events import EVENT_QZONE_FEED_READ
from aureus.timeline import ActorType, TimelineRecord
from aureus.timeline.database import PrivateEvent

type Row = dict[str, Any]
BROWSE_AGE_DAYS = 7
_MILLISECOND_THRESHOLD = 100_000_000_000


class ViewedPage(NamedTuple):
    """Visible threads and pre-D398 roots whose existing timeline IDs need selection."""

    feeds: list[Row]
    legacy_ids: list[int]


def watched(connection: Connection, me: str) -> tuple[dict[str, Row], set[str]]:
    """Read watched threads and confirmed privacy exclusions for this account."""
    rows = connection.execute(
        "SELECT feed_id,author_account_id,author_name,published_at FROM qzone_feeds f "
        "WHERE author_account_id=? OR "
        "EXISTS(SELECT 1 FROM qzone_messages m WHERE m.feed_id=f.feed_id "
        "AND account_id=? AND answered=1) OR (commented_by_me=1 AND "
        "NOT EXISTS(SELECT 1 FROM qzone_messages m WHERE m.feed_id=f.feed_id)) "
        "ORDER BY first_seen_at DESC,feed_id",
        (me, me),
    )
    roots = {
        key: {"tid": key, "uin": owner, "nickname": name, "published_at": published}
        for key, owner, name, published in rows
    }
    private = connection.execute(
        "SELECT feed_id FROM qzone_private_posts WHERE account_id=?", (me,)
    )
    return roots, {key for (key,) in private}


def identifier(value: object) -> str:
    """Keep zero-valued comment IDs and reject lossy address conversion."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    token = str(value)
    return token if re.fullmatch(r"\S{1,160}", token) else ""


def account(value: object) -> str:
    """Accept only the QQ account format supported by the configured connection."""
    text = str(value)
    return text if re.fullmatch(r"[1-9][0-9]{0,19}", text) else ""


def reply_confirmed(receipt: object, params: Row) -> bool:
    """An older peer may accept the request but ignore the reply address."""
    return (
        isinstance(receipt, dict)
        and identifier(receipt.get("parent_comment_id")) == params["comment_id"]
        and account(receipt.get("parent_comment_uin")) == str(params["comment_uin"])
    )


def _timestamp(value: object) -> str | None:
    """Normalize QQ timestamps and stored originals without inventing a missing time."""
    try:
        if isinstance(value, str):
            value = value.strip()
            if not value.isdecimal():
                moment = datetime.fromisoformat(value)
                return moment.astimezone(UTC).isoformat() if moment.tzinfo else None
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            return None
        seconds = value / 1000 if value >= _MILLISECOND_THRESHOLD else value
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def published_at(row: Row) -> str | None:
    """Use the original feed or detail time, including the legacy stored field."""
    return _timestamp(row.get("published_at")) or _timestamp(row.get("time"))


def is_old(published: str | None, now: datetime) -> bool:
    """Only known publication times can establish the end of recent posts."""
    return published is not None and now - datetime.fromisoformat(published) > timedelta(
        days=BROWSE_AGE_DAYS
    )


def needs_detail(row: Row, watched: bool) -> bool:
    """Request partial comments or a detail record for a feed summary."""
    if "comments" not in row:
        return watched or "key" in row or bool(row.get("comment_num")) or "content" not in row
    return (
        isinstance(row["comments"], list)
        and isinstance(row.get("comment_num"), int)
        and len(row["comments"]) < row["comment_num"]
    )


class _FeedText(HTMLParser):
    """Extract visible feed text without interpreting links, markup or scripts."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.images: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.hidden = True
        if tag == "img" and not self.hidden:
            self.images.append(dict(attrs).get("alt") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.hidden = False

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def feed_text(row: Row) -> str:
    """Prefer structured detail content over the feed's HTML summary."""
    parser = _FeedText()
    parser.feed(str(row.get("html") or ""))
    parser.close()
    text = row.get("content")
    text = text.strip() if isinstance(text, str) else " ".join(" ".join(parser.parts).split())
    images = row.get("images")
    captions = parser.images
    if isinstance(images, list) and images:
        captions = [item.get("caption") if isinstance(item, dict) else None for item in images]
    for index, caption in enumerate(captions, start=1):
        label = f"[图片 {index}]"
        if isinstance(caption, str) and caption.strip():
            label += " " + caption.strip()
        text = f"{text} {label}".strip()
    return text


def _message(row: Row, parent: Row | None, feed_id: str, owner: str, me: str) -> Row | None:
    author = account(row.get("uin"))
    original = identifier(row.get("comment_id"))
    if not author or not original:
        return None
    # A nested reply has its own ID but SnowLuma addresses its first-level parent.
    root = parent["comment_id"] if parent else original
    root_author = parent["author_id"] if parent else author
    address = [feed_id, root, root_author, original if parent else None, author]
    opaque = sha256(json.dumps(address).encode()).hexdigest()
    recipient = account(row.get("reply_uin")) or (root_author if parent else owner)
    return {
        "message_id": opaque,
        "author_id": author,
        "author": str(row.get("name") or "").strip(),
        "text": feed_text(row),
        "comment_id": root,
        "comment_uin": root_author,
        "nested": parent is not None,
        "to_me": recipient == me and author != me,
        "recipient_id": account(row.get("reply_uin")) or ("" if parent else owner),
        **({"parent_message_id": parent["message_id"]} if parent else {}),
        "published_at": published_at(row),
    }


def messages(
    rows: list[Any],
    feed_id: str,
    owner: str,
    me: str,
    allowed: tuple[str, ...],
    warnings: list[str],
) -> list[Row]:
    """Flatten the server's inline replies in thread order and keep their destinations."""
    result: dict[str, Row] = {}
    for row in rows:
        parent = _message(row, None, feed_id, owner, me) if isinstance(row, dict) else None
        if parent is None:
            warnings.append("评论缺少可核验的编号或作者，无法读取。")
            continue
        if allowed and parent["author_id"] not in (*allowed, me):
            continue
        result[parent["message_id"]] = parent
        replies = row.get("replies", [])
        if not isinstance(replies, list):
            warnings.append("平台未返回有效的楼中楼列表。")
            continue
        for child in replies:
            reply = _message(child, parent, feed_id, owner, me) if isinstance(child, dict) else None
            if reply is None:
                warnings.append("回复缺少可核验的编号或作者，无法读取。")
            elif not allowed or reply["author_id"] in (*allowed, me):
                result[reply["message_id"]] = reply
                # A reply addressed to another participant in the same branch
                # cannot establish which individual message received an answer.
                if reply["author_id"] == me and (
                    "reply_uin" not in child or account(child["reply_uin"]) == parent["author_id"]
                ):
                    parent["answered"] = True
    if any(item["nested"] for item in result.values()):
        warnings.append("平台仅返回内联回复。未指定接收人时，按一级评论作者识别回复。")
    return list(result.values())


def _refresh_times(connection: Connection, me: str, feed: Row) -> dict[str, bool]:
    """Keep publication times for previously viewed messages without reopening the thread."""
    markers = {
        key: (bool(answered), published)
        for key, answered, published in connection.execute(
            "SELECT message_id,answered,json_extract(payload,'$.published_at') "
            "FROM qzone_messages WHERE account_id=? AND feed_id=?",
            (me, feed["id"]),
        )
    }
    for item in (feed, *feed["messages"]):
        key = item.get("message_id", "")
        if key not in markers:
            continue
        stored = markers[key][1]
        if item["published_at"] is None:
            item["published_at"] = _timestamp(stored)
        elif item["published_at"] != stored:
            connection.execute(
                "UPDATE qzone_messages SET payload=json_set(payload,'$.published_at',?) "
                "WHERE account_id=? AND feed_id=? AND message_id=?",
                (item["published_at"], me, feed["id"], key),
            )
    return {key: answered for key, (answered, _) in markers.items()}


def _confirmed_targets(replies: list[Row], me: str) -> set[str]:
    """QQ may show our own answer even when the original send receipt was lost."""
    targets = {item["message_id"] for item in replies if item.get("answered")}
    if any(item["author_id"] == me and not item["nested"] for item in replies):
        targets.add("")
    return targets


def observation_id(
    connection: Connection, account_id: str, feed_id: str, message_id: str | None = None
) -> int | None:
    """Look up a single action target by the reader and exact address at settlement."""
    row = connection.execute(
        "SELECT id FROM timeline WHERE event_type=? AND json_extract(metadata,'$.account_id')=? "
        "AND json_extract(metadata,'$.id')=? "
        "AND coalesce(json_extract(metadata,'$.message_id'),'')=? "
        "ORDER BY id DESC LIMIT 1",
        (EVENT_QZONE_FEED_READ, account_id, feed_id, message_id or ""),
    ).fetchone()
    return row[0] if row else None


def _bind_observations(
    connection: Connection,
    me: str,
    events: list[PrivateEvent],
    legacy: list[str],
    recorded: str,
    lived: bool,
) -> list[int]:
    """Bind only observations from the actual displayed page, before the audited insert."""
    batch = uuid4().hex
    new: dict[tuple[str, str], int] = {}
    counts: dict[str, int] = {}
    references: list[tuple[Row, str, tuple[str, str]]] = []
    for index, event in enumerate(events):
        if event.event_type != EVENT_QZONE_FEED_READ:
            continue
        data = event.metadata
        feed = data["id"]
        chunk = counts.get(feed, 0)
        counts[feed] = chunk + 1
        data.update(
            observed_at=recorded,
            observation_batch=batch,
            observation_chunk=chunk // OBSERVATIONS_PER_GROUP,
        )
        new[(feed, data.get("message_id", ""))] = index
        if not data.get("message_id"):
            continue
        if lived and me and data.get("recipient_id") == me and data["author_id"] != me:
            data["lived_episode"] = 1
        data["root_message_id"] = ""
        for role in ("root", "parent"):
            if (message := data.get(f"{role}_message_id")) is None:
                continue
            key = (feed, message)
            if key in new:
                data[f"{role}_observation_offset"] = index - new[key]
            else:
                references.append((data, role, key))
    if not references and not legacy:
        return []
    keys = {(feed, "") for feed in legacy} | {key for _, _, key in references}
    rows = connection.execute(
        "SELECT id,json_extract(metadata,'$.id'),"
        "coalesce(json_extract(metadata,'$.message_id'),''),"
        "json_extract(metadata,'$.account_id') FROM timeline WHERE event_type=? "
        "AND json_extract(metadata,'$.channel')='qzone' AND "
        "(json_extract(metadata,'$.account_id')=? OR "
        "json_extract(metadata,'$.account_id') IS NULL) "
        "AND (json_extract(metadata,'$.id'),coalesce(json_extract(metadata,'$.message_id'),'')) "
        "IN (SELECT json_extract(value,'$[0]'),json_extract(value,'$[1]') FROM json_each(?)) "
        "ORDER BY id",
        (EVENT_QZONE_FEED_READ, me, json.dumps(list(keys))),
    )
    known = {(owner, feed, message): number for number, feed, message, owner in rows}
    for data, role, (feed, message) in references:
        if number := known.get((me, feed, message)):
            data[f"{role}_observation_id"] = number
    return [known[(None, key, "")] for key in legacy if (None, key, "") in known]


def observation_ids(records: list[TimelineRecord]) -> list[int]:
    """Verify same-batch links against the writer's actual IDs before publishing any row."""
    observed = {r.id: r.metadata for r in records if r.event_type == EVENT_QZONE_FEED_READ}
    for number, data in observed.items():
        for role in ("root", "parent"):
            if offset := data.get(f"{role}_observation_offset"):
                target = observed.get(number - offset)
                if (
                    not target
                    or target.get("message_id", "") != data[f"{role}_message_id"]
                    or any(
                        data[key] != target[key]
                        for key in ("account_id", "id", "observation_batch")
                    )
                ):
                    raise ValueError(f"QQ 空间观察 {number} 的关联记录与写入批次不符")
    return list(observed)


def record_page(
    connection: Connection,
    me: str,
    feeds: tuple[Row, ...],
    recorded: str,
    include_read: bool,
    events: list[PrivateEvent],
    privacy_changes: dict[str, bool] | None,
    *,
    lived: bool = False,
) -> ViewedPage:
    """Only mark a thread read when this page will actually display it."""
    visible: list[Row] = []
    now = datetime.fromisoformat(recorded)
    legacy_ids: list[str] = []
    if privacy_changes:
        for key, private in privacy_changes.items():
            connection.execute(
                "INSERT INTO qzone_private_posts(account_id,feed_id) VALUES (?,?)"
                if private
                else "DELETE FROM qzone_private_posts WHERE account_id=? AND feed_id=?",
                (me, key),
            )
    for feed in feeds:
        key = feed["id"]
        previous = connection.execute(
            "SELECT author_account_id,commented_by_me,NOT EXISTS ("
            "SELECT 1 FROM qzone_messages WHERE feed_id=? AND message_id=''),"
            "published_at,liked_by_me "
            "FROM qzone_feeds WHERE feed_id=?",
            (key, key),
        ).fetchone()
        if previous and previous[0] != feed["author_id"]:
            continue
        if previous:
            feed["published_at"] = feed["published_at"] or _timestamp(previous[3])
            if feed["published_at"] and feed["published_at"] != previous[3]:
                connection.execute(
                    "UPDATE qzone_feeds SET published_at=? WHERE feed_id=?",
                    (feed["published_at"], key),
                )
        seen = _refresh_times(connection, me, feed)
        # D300 has no reader account on legacy originals. Respect both original flags.
        own = feed["author_id"] == me
        legacy = bool(previous and previous[2] and not own)
        unseen = not seen and not legacy and not own
        replies = feed["messages"]
        answers = _confirmed_targets(replies, me)
        old = is_old(feed["published_at"], now)
        show = ((include_read or unseen) and not old) or any(
            item["to_me"]
            and item["message_id"] not in seen
            and (not old or not is_old(item["published_at"], now))
            for item in replies
        )
        # A known own post can receive comments after it has left the feed.
        # Discovery does not confer deletion rights or mark any comments read.
        if not previous and (show or own):
            connection.execute(
                "INSERT INTO qzone_feeds(feed_id,author_account_id,author_name,content,"
                "published_at,first_seen_at) VALUES (?,?,?,?,?,?)",
                (
                    key,
                    feed["author_id"],
                    feed["author"],
                    feed["text"],
                    feed["published_at"],
                    recorded,
                ),
            )
        if not show:
            for message_id in answers:
                if message_id in seen and not seen[message_id]:
                    connection.execute(
                        "UPDATE qzone_messages SET answered=1 "
                        "WHERE account_id=? AND feed_id=? AND message_id=?",
                        (me, key, message_id),
                    )
            continue
        if legacy:
            legacy_ids.append(key)
        original = {k: v for k, v in feed.items() if k != "messages"}
        feed["answered"] = "" in answers or seen.get("", bool(legacy and previous[1]))
        for item in (original, *replies):
            message_id = item.get("message_id", "")
            answered = (
                message_id in answers or seen.get(message_id, False)
                if message_id
                else feed["answered"]
            )
            payload = (
                item
                if message_id
                else {**original, "visible_ids": [reply["message_id"] for reply in replies]}
            )
            connection.execute(
                "INSERT INTO qzone_messages(account_id,feed_id,message_id,payload,answered)"
                " VALUES (?,?,?,?,?) ON CONFLICT(account_id,feed_id,message_id) "
                "DO UPDATE SET payload=excluded.payload,answered=excluded.answered",
                (me, key, message_id, json.dumps(payload, ensure_ascii=False), answered),
            )
            if message_id:
                item["answered"] = answered
            if message_id not in seen and (message_id or not legacy):
                events.append(
                    PrivateEvent(
                        EVENT_QZONE_FEED_READ,
                        item["text"],
                        ActorType.ME if item["author_id"] == me else ActorType.PERSON,
                        {
                            "channel": "qzone",
                            "account_id": me,
                            "id": key,
                            **{k: v for k, v in item.items() if k != "text"},
                        },
                    )
                )
        visible.append({**feed, "liked_by_me": bool(previous and previous[4])})
    return ViewedPage(
        visible, _bind_observations(connection, me, events, legacy_ids, recorded, lived)
    )


def comment_target(
    connection: Connection, me: str, feed_id: str, message_id: str | None, allowed: tuple[str, ...]
) -> tuple[Row, Row] | None:
    """Resolve both text and destination from previously viewed originals."""
    rows = connection.execute(
        "SELECT message_id,payload,answered FROM qzone_messages "
        "WHERE account_id=? AND feed_id=? AND (account_id,feed_id) NOT IN "
        "(SELECT account_id,feed_id FROM qzone_private_posts)",
        (me, feed_id),
    )
    thread = {
        key: {**json.loads(payload), "answered": bool(answered)} for key, payload, answered in rows
    }
    for item in thread.values():
        item["published_at"] = published_at(item)
    root = thread.pop("", None)
    if not root:
        return None
    owner = root["author_id"]
    if allowed and owner not in (*allowed, me):
        return None
    visible_ids = root.pop("visible_ids")
    root["messages"] = [
        item
        for item in (thread[key] for key in visible_ids)
        if not allowed
        or (item["author_id"] in (*allowed, me) and item["comment_uin"] in (*allowed, me))
    ]
    params: Row = {"tid": feed_id, "target_uin": int(owner)}
    if message_id is None:
        if (
            owner == me
            or root["answered"]
            or any(item["to_me"] and not item["answered"] for item in root["messages"])
        ):
            return None
    else:
        target = thread.get(message_id)
        if (
            not target
            or target not in root["messages"]
            or target["answered"]
            or target["author_id"] == me
        ):
            return None
        params.update(comment_id=target["comment_id"], comment_uin=int(target["comment_uin"]))
        if target["nested"]:
            if not target["author"]:
                return None
            params.update(reply_uin=int(target["author_id"]), reply_name=target["author"])
    return root, params
