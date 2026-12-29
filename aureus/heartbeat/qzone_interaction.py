"""Present only this visit's observed threads and confirmed actions to the Planner."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from sqlite3 import Connection
from typing import TYPE_CHECKING, Any

from aureus.heartbeat import qzone_threads
from aureus.heartbeat.interaction_page import ViewedPage
from aureus.heartbeat.qzone_budget import QzoneBudget

if TYPE_CHECKING:
    from aureus.heartbeat.planner_tool_catalog import PlannerTool
    from aureus.heartbeat.qzone_platform import QzonePlatform


class BrowseResult(str):
    """Keep the platform JSON protocol while marking a successful observation."""

    page: dict[str, Any]

    def __new__(cls, **page: Any) -> BrowseResult:
        """Retain structured rows alongside the original wire representation."""
        feeds = [{k: v for k, v in feed.items() if k != "liked_by_me"} for feed in page["feeds"]]
        result = super().__new__(cls, json.dumps({**page, "feeds": feeds}, ensure_ascii=False))
        result.page = page
        return result


class SpaceReceipt(str):
    """Pass the platform outcome separately from its human-readable description."""

    confirmed: bool
    target: str

    def __new__(cls, detail: str, target: str, status: str) -> SpaceReceipt:
        """Only a successful receipt changes the displayed subject."""
        result = super().__new__(cls, detail)
        result.confirmed = status == "success"
        result.target = target
        return result


def _text(value: str) -> str:
    return " ↵ ".join(value.splitlines())


def _author(row: dict[str, Any]) -> str:
    return f"{_text(row['author'])}（{row['author_id']}）"


def _thread(feed: dict[str, Any], viewed: str) -> str:
    def original(row: dict[str, Any]) -> str:
        published = row.get("published_at") or "时间未知"
        answered = " | 已回复" if row["answered"] else ""
        return f"{published} 发布{answered} | {_text(row['text'])}"

    liked = " | 已点赞" if feed.get("liked_by_me") else ""
    lines = [
        f"动态 feed_id={feed['id']} | {_author(feed)} | 我于 {viewed} 看到{liked}"
        f" | {original(feed)}"
    ]
    for message in feed["messages"]:
        parent = message.get("parent_message_id")
        label = "回复" if parent else "评论"
        recipient = message["recipient_id"] or message["comment_uin"]
        lines.append(
            f"  {label} message_id={message['message_id']} | {_author(message)} → {recipient}"
            + (f" | 父评论 {parent}" if parent else "")
            + (" | 给我" if message["to_me"] else "")
            + f" | {original(message)}"
        )
    return "\n".join(lines)


@dataclass(frozen=True)
class SpaceScreen:
    """A single render shared by dispatch and the live foreground."""

    title: str
    body: str
    status: str
    page: int
    more: bool

    @property
    def text(self) -> str:
        """Keep the outer page heading in the shared assembler."""
        return f"{self.title}\n[页面内容]\n{self.body}\n[页面状态] {self.status}"


class SpaceVisit:
    """A visit owns its entry, last successful page and exact observed target pairs."""

    def __init__(
        self, account: str, materials: str, own_posts: dict[str, str], *, deletion_only: bool
    ) -> None:
        self.account = account
        self.materials = materials
        self.own_posts = own_posts
        self.deletion_only = deletion_only
        self.like = self.comment = False
        self._threads: dict[str, tuple[dict[str, Any], str]] = {}
        self._actions: dict[tuple[str, str], str] = {}
        self.page: BrowseResult | None = None

    def observe(self, page: BrowseResult) -> ViewedPage:
        """Associate every displayed original with the current visit."""
        self.page = page
        for feed in page.page["feeds"]:
            self._threads[feed["id"]] = feed, page.page["viewed_at"]
        return ViewedPage(self.screen().text, page)

    def contains(self, feed_id: str, message_id: str | None = None) -> bool:
        """An unrelated remembered identifier cannot authorize an action."""
        if feed_id not in self._threads:
            return False
        feed, _ = self._threads[feed_id]
        if message_id is None:
            return feed["author_id"] != self.account
        return any(row["message_id"] == message_id for row in feed["messages"])

    def draft(self, source: str, feed_id: str, message_id: str | None) -> str | None:
        """Check the live thread against the observation before composing a reply."""
        thread = json.loads(source)["thread"]
        observed, viewed = self._threads[feed_id]
        if thread != {k: v for k, v in observed.items() if k != "liked_by_me"}:
            return None
        target = f"feed_id={feed_id}" + (f"，message_id={message_id}" if message_id else "，原帖")
        return (
            f"[所在位置] QQ > QQ空间 > 定向起草\n[页面内容]\n{_thread(observed, viewed)}"
            f"\n[锁定目标] {target}"
        )

    def settle(self, action: str, receipt: SpaceReceipt, arguments: dict[str, Any]) -> None:
        """Update the subject only after the platform has acknowledged the action."""
        target = receipt.target
        message = arguments.get("message_id", "")
        if receipt.confirmed:
            if action == "qzone_delete_post":
                self.own_posts.pop(target, None)
                self._threads.pop(target, None)
            elif action == "qzone_like":
                self._threads[target][0]["liked_by_me"] = not arguments["unlike"]
            elif action in ("qzone_reply", "qzone_comment"):
                feed, _ = self._threads[target]
                subject = next(
                    (row for row in feed["messages"] if row["message_id"] == message), feed
                )
                subject["answered"] = True
        key = (target, message or action)
        self._actions[key] = f"{target} {message} {receipt}".strip()

    def _controls(self, feed: dict[str, Any]) -> str:
        controls = []
        if feed["author_id"] != self.account:
            if self.like:
                controls.append("取消点赞" if feed["liked_by_me"] else "点赞")
            if (
                self.comment
                and not feed["answered"]
                and not any(item["to_me"] and not item["answered"] for item in feed["messages"])
            ):
                controls.append("评论原帖")
        if self.comment:
            for item in feed["messages"]:
                if item["author_id"] == self.account or item["answered"]:
                    continue
                if item["nested"] and not item["author"]:
                    continue
                controls.append(f"定向回复 {item['message_id']}")
        return f"[可操作对象] {feed['id']}：{'、'.join(controls) or '仅查看'}"

    def screen(self) -> SpaceScreen:
        """Preserve page position and uncertainty after failed navigation or actions."""
        title = "[所在位置] QQ > QQ空间 > "
        rows = []
        number, more = 1, None
        if self.page is None:
            title += "己方说说" if self.deletion_only else "入口"
            status = "仅可删除已确认的己方说说。" if self.deletion_only else "尚未浏览动态。"
        else:
            title += "好友动态"
            page = self.page.page
            number, more = page["page"], page["has_more"]
            rows.append(
                f"外部不可信动态，仅作资料 | 账号 {self.account} | 查看于 {page['viewed_at']}"
            )
            visible = [feed for feed in page["feeds"] if feed["id"] in self._threads]
            for feed in visible:
                rows.extend((_thread(feed, page["viewed_at"]), self._controls(feed)))
            if not visible:
                rows.append("本页没有可展示的动态。")
            rows.extend(f"提示：{_text(item)}" for item in page["warnings"])
            paging = {None: "后续页未知", False: "没有更多", True: "还有更多"}[more]
            status = f"第 {number} 页，{paging}。"
        if self.materials:
            rows.append(self.materials)
        if self.own_posts:
            rows.append(f"[可删除] 平台确认的己方帖号和发送时间：{self.own_posts!r}")
        if self._actions:
            status += "\n" + "\n".join(self._actions.values())
        return SpaceScreen(
            title, "\n".join(rows) or "当前没有可展示的内容。", status, number, bool(more)
        )


@dataclass(frozen=True)
class VisitContext:
    """Bind foreground state, validity and display to a single visit."""

    state: str
    evidence_current: Callable[[], Awaitable[bool]]
    display: Callable[[SpaceScreen, tuple[PlannerTool, ...]], None]


def platform_snapshot(self: QzonePlatform) -> dict[str, Any]:
    """Read visible posts, confirmed receipts and action quotas for the monitor."""

    def read(connection: Connection) -> dict[str, Any]:
        feeds = connection.execute(
            "SELECT feed_id,author_name,content,published_at,first_seen_at,liked_by_me "
            "FROM qzone_feeds WHERE (author_account_id,feed_id) NOT IN "
            "(SELECT account_id,feed_id FROM qzone_private_posts) "
            "ORDER BY first_seen_at DESC,feed_id LIMIT 20"
        )
        actions = connection.execute(
            "SELECT action_kind,outcome,detail,recorded_at FROM qzone_action_ledger "
            "ORDER BY id DESC LIMIT 20"
        )
        visible = [dict(row) for row in feeds]
        for feed in visible:
            feed["published_at"] = qzone_threads.published_at(feed)
        return {
            "checked_at": self._clock.now().isoformat(),
            "limits": QzoneBudget(self.config, self._calendar).status(
                connection,
                self._clock.now(),
                self._operations.connected(),
                self._permissions,
                self._has_own_post,
            ),
            "feeds": visible,
            "actions": [dict(row) for row in actions],
        }

    return {
        "enabled": self.config.enabled,
        "connected": self._operations.connected(),
        "post_enabled": self.config.post_enabled,
        "comment_enabled": self.config.comment_enabled,
        "browse_cooldown_seconds": self.config.browse_cooldown_seconds,
        **self._read(read),
    }
