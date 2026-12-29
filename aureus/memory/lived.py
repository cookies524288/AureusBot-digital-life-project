"""Project immutable observations and receipts into the local episode index (D499)."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from aureus.memory.history import MemoryEvidence
from aureus.memory.message_boundary import EPISODE_EVENTS
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord

_ACTIONS = {
    "like": "点赞",
    "unlike": "取消点赞",
    "comment": "评论",
    "post": "发布说说",
    "delete": "删除说说",
}
_TOPIC_LIMIT = 400
_AUTHOR_LIMIT = 40


def _positive(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


def _text(value: object, limit: int = _TOPIC_LIMIT) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _source_id(kind: str, identifier: int, data: dict[str, Any]) -> int | None:
    if kind == "qzone_feed_read":
        if offset := _positive(data.get("root_observation_offset")):
            return _positive(identifier - offset)
        return _positive(data.get("root_observation_id"))
    if kind == "exploration_result":
        return _positive(data.get("started_id"))
    receipt = data.get("action_memory")
    if kind == "qzone_action" and isinstance(receipt, dict):
        return _positive(receipt.get("observation_id"))
    return None


def episode_evidence(
    identifier: int, kind: str, metadata: str | None
) -> tuple[MemoryEvidence, ...]:
    """Keep exact dependency keys on selected hits without rendering join IDs as prose."""
    if not metadata:
        return ()
    data = json.loads(metadata)
    evidence = [MemoryEvidence(kind, f"timeline:{identifier}")]
    if source := _source_id(kind, identifier, data):
        evidence.append(MemoryEvidence("origin", f"timeline:{source}"))
    for key in ("finding_id", "item_id"):
        if source := _positive(data.get(key)):
            evidence.append(MemoryEvidence(key, str(source)))
    return tuple(evidence)


def episode_text(text: str, edited: bool) -> str:
    """Keep the verified action label separate from a maintainer's annotation."""
    return f"维护者修订（不作为行动凭证）：{text}" if edited else text


def _topic(
    source: TimelineRecord, owner: str, feed: str, message: str, batch: str | None
) -> str | None:
    original = source.metadata
    author_id = original.get("author_id")
    if (
        source.event_type != "qzone_feed_read"
        or original.get("channel") != "qzone"
        or original.get("account_id") != owner
        or original.get("id") != feed
        or original.get("message_id", "") != message
        or (batch is not None and (not batch or batch != original.get("observation_batch")))
        or not author_id
        or source.actor_type != (ActorType.ME if author_id == owner else ActorType.PERSON)
    ):
        return None
    author = _text(original.get("author"), _AUTHOR_LIMIT) or "未署名"
    attribution = "我" if owner == author_id else f"{author}（QQ {author_id}）"
    label = "评论" if message else "说说"
    return f"{attribution}的{label}「{_text(source.content) or '无文字'}」"


def _interaction(record: TimelineRecord, source: TimelineRecord | None) -> tuple[str, str] | None:
    data = record.metadata
    account = data.get("account_id")
    if not account or data.get("channel") != "qzone":
        return None
    if record.event_type == "qzone_feed_read":
        feed = data.get("id")
        if (
            not feed
            or not data.get("message_id")
            or data.get("recipient_id") != account
            or data.get("author_id") == account
        ):
            return None
        body = _topic(record, account, feed, data["message_id"], None)
        if body is None:
            return None
        if source:
            batch = (
                data.get("observation_batch", "") if data.get("root_observation_offset") else None
            )
            root = _topic(source, account, feed, "", batch)
            if root is None:
                return None
            body += f"，原帖为{root}"
        return "我·收到空间评论", f"我（QQ {account}）收到{body}"
    receipt = data.get("action_memory")
    action = data.get("action")
    target = data.get("target_id")
    if (
        record.actor_type != ActorType.ME
        or not isinstance(action, str)
        or action not in _ACTIONS
        or data.get("outcome") != "success"
        or not isinstance(receipt, dict)
        or _positive(receipt.get("version")) != 1
        or receipt.get("action") != action
        or receipt.get("status") != "confirmed"
        or receipt.get("target") != target
        or receipt.get("account_id") != account
    ):
        return None
    verb = _ACTIONS[action]
    body = f"我（QQ {account}）在空间已{verb}"
    if source:
        if not target or action in ("post", "delete"):
            return None
        message = data.get("message_id", "") if action == "comment" else ""
        post = _topic(source, account, target, message, None)
        if post is None:
            return None
        body += f"，对象为{post}"
    return f"我·空间已{verb}", body


def _episode(
    record: TimelineRecord, source: TimelineRecord | None, finding: str | None
) -> tuple[str, str] | None:
    data = record.metadata
    if record.event_type in ("qzone_feed_read", "qzone_action"):
        return _interaction(record, source)
    if record.actor_type != ActorType.ME:
        return None
    if record.event_type == "agenda_closed":
        receipt = data.get("action_memory")
        if (
            _positive(data.get("item_id"))
            and data.get("status") == "done"
            and isinstance(receipt, dict)
            and _positive(receipt.get("version")) == 1
            and receipt.get("action") == "agenda_done"
            and receipt.get("status") == "confirmed"
        ):
            return "我·已完成约定", f"我已完成约定「{_text(data.get('content'))}」"
    projection = data.get("action_memory")
    if (
        record.event_type == "exploration_result"
        and isinstance(projection, dict)
        and _positive(projection.get("version")) == 1
        and projection.get("status") == "confirmed"
        and projection.get("action") == "explore"
        and data.get("outcome") == "found"
        and _positive(data.get("finding_id"))
        and finding
        and source
        and source.event_type == "exploration_started"
        and source.actor_type == ActorType.ME
        and source.metadata.get("interest_id") == data.get("interest_id")
        and source.metadata.get("open_loop_id") == data.get("open_loop_id")
    ):
        topic = _text(source.metadata.get("query"), _AUTHOR_LIMIT)
        return "我·探索收获", f"我探索了「{topic}」，读到{finding}"
    return None


def project_episodes(
    timeline: TimelineDatabase, records: Sequence[TimelineRecord], findings: Mapping[int, str]
) -> dict[int, tuple[str, str]]:
    """Bind only marked records, even on a delayed replay with different settings."""
    marked = [
        record
        for record in records
        if record.event_type in EPISODE_EVENTS
        and type(record.metadata.get("lived_episode")) is int
        and record.metadata["lived_episode"] == 1
    ]
    links = {
        record.id: _source_id(record.event_type, record.id, record.metadata) for record in marked
    }
    ids = {key for key in links.values() if key}
    originals = {row.id: row for row in timeline.get_many(ids)} if ids else {}
    projected = {}
    for record in marked:
        key = links[record.id]
        if key and (key >= record.id or key not in originals):
            continue
        episode = _episode(record, originals.get(key or 0), findings.get(record.id))
        if episode:
            projected[record.id] = episode
    return projected
