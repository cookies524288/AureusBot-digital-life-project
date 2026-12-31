"""QQ 会话范围内的聊天工具与定时回看，不建立第二条发送通道（D147）。"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Row
from typing import Literal, cast

from aureus.common import Clock, HeartbeatConfig
from aureus.common.async_cleanup import wait_for_cleanup
from aureus.common.sqlite import open_connection, write_transaction
from aureus.memory.meme_catalog import MemeCatalog
from aureus.memory.meme_wiki import MemeWiki

from .chat_capabilities import (
    GroupMembership,
    MemeEntry,
    find_group_memberships,
    format_meme_result,
    lookup_meme,
)
from .inbox_store import ConversationKey, InboxMessage, InboxStore
from .perception import Perception, TrustLevel, VisibilityScope
from .tool_result_store import ToolReceipt

type GroupReader = Callable[[Perception], Awaitable[list[tuple[str, str]]]]
type AssetNames = Callable[[ConversationKey], tuple[str, ...]]

_SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS chat_pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, source TEXT NOT NULL,
    message TEXT NOT NULL, actor TEXT NOT NULL, target TEXT NOT NULL, note TEXT NOT NULL,
    due REAL NOT NULL, UNIQUE(kind, source, message)
)
""",
    "CREATE INDEX IF NOT EXISTS chat_pending_due ON chat_pending(due) WHERE kind <> 'nudge'",
    "CREATE INDEX IF NOT EXISTS chat_pending_target ON chat_pending(target, kind)",
)
_MAX_PENDING = 20
_UNAVAILABLE = ToolReceipt("未获准、目标不存在或参数不适用，没有执行。", "rejected")


@dataclass(frozen=True)
class MemeMatch:
    """Keep the actual dictionary independent of the entry's free-text attribution."""

    entry: MemeEntry
    kind: Literal["glossary", "wiki", "catalog"]


@dataclass(frozen=True)
class ChatRequest:
    """规划工具的请求；目标和时限还要按来信原件复核。"""

    operation: str
    text: str = ""
    seconds: int = 0
    identifier: int = 0
    target_kind: Literal["group", "private"] | None = None
    target_id: str = ""


@dataclass(frozen=True)
class PendingChat:
    """已登记的提醒、叮嘱或一次性回看，来源和目的地均为完整会话键。"""

    id: int
    kind: str
    source: ConversationKey
    message: str
    actor: str
    target: ConversationKey
    note: str
    due: float

    @property
    def unsolicited(self) -> bool:
        """Waiting for an unanswered original remains a reply opportunity."""
        return self.kind == "followup" or (self.kind == "wait" and self.note == "answered")

    @classmethod
    def from_row(cls, row: Row) -> "PendingChat":
        """将收件箱数据库中的登记还原成会话范围。"""
        return cls(
            row["id"],
            row["kind"],
            ConversationKey.from_scope_key(row["source"]),
            row["message"],
            row["actor"],
            ConversationKey.from_scope_key(row["target"]),
            row["note"],
            row["due"],
        )


class ChatPluginTools:
    """将请求锁定到实际入站原件；定时项到期只产生一次重看机会。"""

    def __init__(self, inbox: InboxStore, clock: Clock, config: HeartbeatConfig) -> None:
        self.inbox, self.clock, self.config = inbox, clock, config
        self.allows: Callable[[ConversationKey], bool] = lambda _: False
        self.is_owner: Callable[[str], bool] = lambda _: False
        self.groups: GroupReader | None = None
        self.assets: AssetNames | None = None
        self._timed_lock = asyncio.Lock()
        self._last_dropped_target: ConversationKey | None = None
        self._meme_wiki = MemeWiki(inbox.database_path)
        self._meme_catalog = MemeCatalog(inbox.database_path)
        with write_transaction(inbox.database_path, operation="chat_plugins.open") as database:
            for statement in _SCHEMA:
                database.execute(statement)
            self._next_due = self._earliest(
                database.execute(
                    "SELECT min(due) FROM chat_pending WHERE kind <> 'nudge'"
                ).fetchone()
            )

    @staticmethod
    def _earliest(row: Row) -> float:
        return float("inf") if row[0] is None else row[0]

    def remaining(self) -> float:
        """下一次提醒或回看离心跳时钟还有几秒。"""
        return max(0.0, self._next_due - self.clock.now().timestamp())

    def has_timed_items(self) -> bool:
        """是否有待定时项，或定时项正在写入。"""
        return self._next_due != float("inf") or self._timed_lock.locked()

    def has_pending_recheck(self, target: ConversationKey) -> bool:
        """Return whether a wait or followup row remains pending for this conversation."""
        with closing(open_connection(self.inbox.database_path, read_only=True)) as db:
            return (
                db.execute(
                    "SELECT 1 FROM chat_pending WHERE kind IN ('wait','followup') "
                    "AND target=? LIMIT 1",
                    (target.language_scope_key(),),
                ).fetchone()
                is not None
            )

    def consume_dropped_target(self) -> ConversationKey | None:
        """Return and clear the target whose due recheck was discarded as invalid."""
        target, self._last_dropped_target = self._last_dropped_target, None
        return target

    def permitted(self, source: Perception) -> bool:
        """核对渠道、权限、发送者与仍可读的入站原件。"""
        route = source.route
        if (
            route is None
            or source.channel != "qq"
            or route.kind not in ("group", "private")
            or route.temporary_group_id
            or source.trust is TrustLevel.UNVERIFIED
        ):
            return False
        key = ConversationKey.from_perception(source)
        if not self.allows(key):
            return False
        original = self.inbox.find_platform_message(key, route.message_id)
        return (
            original is not None
            and original.direction == "incoming"
            and original.perception.sender_id == source.sender_id
            and original.perception.trust is source.trust
            and original.perception.visibility is source.visibility
            and original.perception.has_shared_content == source.has_shared_content
            and (source.trust is not TrustLevel.VERIFIED_USER or self.owner(source))
        )

    def owner(self, source: Perception) -> bool:
        """只接受当前仍绑定维护员的本人普通私聊。"""
        route = source.route
        return (
            route is not None
            and route.kind == "private"
            and not route.temporary_group_id
            and route.recipient_id == source.sender_id
            and source.trust is TrustLevel.VERIFIED_USER
            and source.visibility is VisibilityScope.USER_ONLY
            and self.is_owner(source.sender_id)
        )

    def operations(self, source: Perception, *, writable: bool) -> tuple[str, ...]:
        """只声明这个发言者在这一轮可以使用的操作。"""
        if not self.permitted(source):
            return ()
        return self.available_operations(
            group=bool(source.route and source.route.kind == "group"),
            owner=self.owner(source),
            shared=source.has_shared_content,
            writable=writable,
        )

    def available_operations(
        self, *, group: bool, owner: bool, shared: bool, writable: bool
    ) -> tuple[str, ...]:
        """Resolve feature gates after authorization or for conditional inspection."""
        writable = writable and not shared
        names: list[str] = []
        if self.config.chat_meme_lookup_enabled:
            names.append("meme")
        if self.config.chat_group_lookup_enabled and (group or (self.groups is not None and owner)):
            names.append("groups")
        if self.config.chat_assets_enabled and self.assets is not None and not shared:
            names.append("assets")
        if self.config.chat_reminders_enabled:
            names.append("reminders")
            if writable:
                names.extend(("create_reminder", "cancel_reminder"))
        if writable and self.config.chat_nudges_enabled and owner:
            names.append("owner_nudge")
        return tuple(names)

    def meme_command_enabled(self) -> bool:
        """Keep the explicit dictionary command behind both plugin switches."""
        return self.config.chat_meme_lookup_enabled and self._meme_catalog.status().enabled

    async def lookup_meme_entry(self, query: str) -> MemeMatch | None:
        """Read the public glossary, local wiki and enabled mirror in that order."""
        local = tuple(
            MemeEntry(name.strip(), meaning.strip(), "维护员配置的可公开本地词典")
            for name, meaning in self.config.chat_meme_glossary.items()
            if name.strip() and meaning.strip()
        )
        result = lookup_meme(local, query)
        if result is not None:
            return MemeMatch(result, "glossary")
        result = await asyncio.to_thread(self._meme_wiki.lookup, query)
        if result is not None:
            return MemeMatch(result, "wiki")
        entry = await asyncio.to_thread(self._meme_catalog.lookup, query)
        return MemeMatch(MemeEntry(*entry), "catalog") if entry is not None else None

    async def meme_result(self, query: str) -> str:
        """Preserve the standalone command and composite tool response."""
        match = await self.lookup_meme_entry(query)
        return format_meme_result(match.entry if match else None)

    async def run(self, source: Perception, req: ChatRequest, *, writable: bool) -> str:
        """执行二次授权后的查询或登记，返回能实际证实的结果。"""
        if req.operation not in self.operations(source, writable=writable):
            return _UNAVAILABLE
        key = ConversationKey.from_perception(source)
        if req.operation == "meme":
            return await self.meme_result(req.text)
        if req.operation == "groups" and not self.owner(source):
            original = (
                self.inbox.find_platform_message(key, source.route.message_id)
                if source.route
                else None
            )
            if (
                original
                and key.kind == "group"
                and req.text
                and req.text in (key.recipient_id, original.conversation_name)
            ):
                return "是，我在当前这个群。"
            return "不能确认；不能在这里查看其他群的成员资格或群名单。"
        if req.operation == "groups" and self.groups is not None:
            groups = await self.groups(source)
            if not self.permitted(source) or not self.owner(source):
                return _UNAVAILABLE
            results = find_group_memberships(
                [GroupMembership(number, name) for number, name in groups if number and name],
                req.text,
                limit=20,
            )
            return json.dumps(
                {
                    "groups": [(item.group_id, item.name[:80]) for item in results.matches],
                    "total": results.total_matches,
                },
                ensure_ascii=False,
            )
        if req.operation == "assets" and self.assets is not None:
            return json.dumps(await asyncio.to_thread(self.assets, key), ensure_ascii=False)
        target = key
        if req.target_kind or req.target_id:
            if (
                not req.target_kind
                or not req.target_id
                or not self.owner(source)
                or req.operation not in ("create_reminder", "owner_nudge")
            ):
                return _UNAVAILABLE
            target = ConversationKey(key.platform, key.account_id, req.target_kind, req.target_id)
            if not self.allows(target) or self.inbox.last_incoming(target, read_only=True) is None:
                return _UNAVAILABLE
        if req.operation == "reminders":
            with closing(open_connection(self.inbox.database_path, read_only=True)) as db:
                rows = db.execute(
                    "SELECT id, note, due FROM chat_pending WHERE kind = 'reminder' "
                    "AND source = ? AND actor = ? ORDER BY due LIMIT ?",
                    (key.language_scope_key(), source.sender_id, _MAX_PENDING),
                )
                return json.dumps(
                    [
                        {
                            "id": row["id"],
                            "note": row["note"],
                            "due": datetime.fromtimestamp(
                                row["due"], self.clock.now().tzinfo
                            ).isoformat(),
                        }
                        for row in rows
                    ],
                    ensure_ascii=False,
                )
        if req.operation == "cancel_reminder":
            deleted = await asyncio.to_thread(
                self._cancel_reminder, req.identifier, key.language_scope_key(), source.sender_id
            )
            if deleted:
                return ToolReceipt("已取消。", "completed")
            return ToolReceipt("没有可取消的此项提醒。", "rejected")
        nudge = req.operation == "owner_nudge"
        if nudge and target == key:
            return _UNAVAILABLE
        if (
            req.operation not in ("owner_nudge", "create_reminder")
            or not req.text
            or not 1 <= req.seconds <= (3600 if nudge else 31_536_000)
        ):
            return _UNAVAILABLE
        result = await self._register(
            lambda: self._add(
                "nudge" if nudge else "reminder", source, target, req.text, req.seconds
            ),
            timed=not nudge,
        )
        if result is None:
            return ToolReceipt("没有新建；该来信已处理或已达待办上限。", "rejected")
        return ToolReceipt(f"已登记 #{result[0]}；仅供目标会话判断，不保证发言。", "completed")

    async def _register(
        self, insert: Callable[[], tuple[int, float] | None], *, timed: bool = True
    ) -> tuple[int, float] | None:
        async def commit_and_publish() -> tuple[int, float] | None:
            result = await asyncio.to_thread(insert)
            if result is not None and timed:
                self._next_due = min(self._next_due, result[1])
            return result

        async with self._timed_lock:
            # Cancelling a waiter cannot roll back a write already in the worker.
            # Publish its deadline before releasing the lock or propagating cancellation.
            return await wait_for_cleanup(asyncio.create_task(commit_and_publish()))

    def _cancel_reminder(self, identifier: int, source_key: str, actor: str) -> int:
        with write_transaction(
            self.inbox.database_path, operation="chat_plugins.cancel_reminder"
        ) as db:
            deleted = db.execute(
                "DELETE FROM chat_pending WHERE kind = 'reminder' AND id = ? "
                "AND source = ? AND actor = ?",
                (identifier, source_key, actor),
            ).rowcount
        return deleted

    def _add(
        self, kind: str, source: Perception, target: ConversationKey, note: str, seconds: int
    ) -> tuple[int, float] | None:
        if source.route is None or not self.permitted(source) or not self.allows(target):
            return None
        source_key = ConversationKey.from_perception(source).language_scope_key()
        now = self.clock.now().timestamp()
        due = now + seconds
        with write_transaction(self.inbox.database_path, operation="chat_plugins.add") as db:
            db.execute("DELETE FROM chat_pending WHERE kind='nudge' AND due <= ?", (now,))
            if (
                kind in ("wait", "followup")
                and db.execute(
                    "SELECT 1 FROM chat_pending WHERE kind IN ('wait','followup') "
                    "AND source=? AND message=? LIMIT 1",
                    (source_key, source.route.message_id),
                ).fetchone()
            ):
                return None
            count = db.execute(
                "SELECT count(*) FROM chat_pending WHERE source=? AND actor=?",
                (source_key, source.sender_id),
            ).fetchone()[0]
            if count >= _MAX_PENDING:
                return None
            cursor = db.execute(
                "INSERT OR IGNORE INTO chat_pending(kind,source,message,actor,target,note,due) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    kind,
                    source_key,
                    source.route.message_id,
                    source.sender_id,
                    target.language_scope_key(),
                    note,
                    due,
                ),
            )
            if not cursor.rowcount:
                return None
            return int(cast(int, cursor.lastrowid)), due

    async def recheck(
        self,
        kind: Literal["wait", "followup"],
        source: Perception,
        seconds: int,
        *,
        answered: bool = False,
    ) -> bool:
        """只给仍是最新来信的原件登记一次回看。"""
        result = await self._register(
            lambda: self._recheck(kind, source, seconds, answered=answered)
        )
        return result is not None

    def _recheck(
        self,
        kind: Literal["wait", "followup"],
        source: Perception,
        seconds: int,
        *,
        answered: bool = False,
    ) -> tuple[int, float] | None:
        if not self.config.chat_rechecks_enabled or not 1 <= seconds <= 300 or source.route is None:
            return None
        key = ConversationKey.from_perception(source)
        latest = self.inbox.last_incoming(key)
        if latest and latest.perception.route == source.route:
            return self._add(kind, source, key, "answered" if answered else "", seconds)
        return None

    async def new_message(self, message: InboxMessage) -> None:
        """新来信取消本会话之前的等待或续话，不影响显式提醒。"""
        async with self._timed_lock:
            if self._next_due != float("inf") and message.perception.route is not None:
                await asyncio.to_thread(self._new_message, message)

    def _new_message(self, message: InboxMessage) -> None:
        if not message.perception.route:
            return
        with write_transaction(
            self.inbox.database_path, operation="chat_plugins.new_message"
        ) as db:
            db.execute(
                "DELETE FROM chat_pending WHERE kind IN ('wait','followup') "
                "AND target=? AND message <> ?",
                (message.conversation.language_scope_key(), message.perception.route.message_id),
            )

    async def consume_nudge(self, target: ConversationKey, identifier: int) -> None:
        """成功回执只消费本次发言实际使用的目的会话叮嘱。"""
        await asyncio.to_thread(self._consume_nudge, target, identifier)

    def _consume_nudge(self, target: ConversationKey, identifier: int) -> None:
        with write_transaction(
            self.inbox.database_path, operation="chat_plugins.consume_nudge"
        ) as db:
            db.execute(
                "DELETE FROM chat_pending WHERE kind='nudge' AND target=? AND id=?",
                (target.language_scope_key(), identifier),
            )

    async def take_due(self) -> tuple[PendingChat, InboxMessage] | None:
        """原子取出一条到期登记与可读原件；交给心跳判断，不代发。"""
        async with self._timed_lock:
            if self.remaining() > 0:
                return None
            result, self._next_due = await asyncio.to_thread(self._take_due)
        return result

    def _take_due(self) -> tuple[tuple[PendingChat, InboxMessage] | None, float]:
        with write_transaction(self.inbox.database_path, operation="chat_plugins.take_due") as db:
            row = db.execute(
                "SELECT * FROM chat_pending WHERE kind <> 'nudge' AND due <= ? "
                "ORDER BY due,id LIMIT 1",
                (self.clock.now().timestamp(),),
            ).fetchone()
            if row:
                if row["kind"] in ("wait", "followup"):
                    # 旧版本可能为同一来信同时登记两种回看，取最早一条时一起消费。
                    db.execute(
                        "DELETE FROM chat_pending WHERE kind IN ('wait','followup') "
                        "AND source=? AND message=?",
                        (row["source"], row["message"]),
                    )
                else:
                    db.execute("DELETE FROM chat_pending WHERE id=?", (row["id"],))
            next_due = self._earliest(
                db.execute("SELECT min(due) FROM chat_pending WHERE kind <> 'nudge'").fetchone()
            )
        if not row:
            self._last_dropped_target = None
            return None, next_due
        item = PendingChat.from_row(row)
        dropped_target = item.target if item.kind in ("wait", "followup") else None
        if not self._still_valid(item):
            self._last_dropped_target = dropped_target
            return None, next_due
        if item.kind == "reminder" and not self.config.chat_reminders_enabled:
            self._last_dropped_target = None
            return None, next_due
        anchor = self.inbox.last_incoming(item.target, read_only=True)
        if item.kind != "reminder":
            latest = self.inbox.last_incoming(item.target)
            if (
                not self.config.chat_rechecks_enabled
                or not latest
                or not latest.perception.route
                or latest.perception.route.message_id != item.message
            ):
                self._last_dropped_target = dropped_target
                return None, next_due
            anchor = latest if latest.status == "read" else None
        result = (item, anchor) if anchor and self.permitted(anchor.perception) else None
        self._last_dropped_target = dropped_target if result is None else None
        return result, next_due

    def _still_valid(self, item: PendingChat) -> bool:
        if not self.allows(item.target) or not self.allows(item.source):
            return False
        source = self.inbox.find_platform_message(item.source, item.message)
        if not source or source.direction != "incoming" or not self.permitted(source.perception):
            return False
        if source.perception.sender_id != item.actor:
            return False
        return item.target == item.source or self.owner(source.perception)

    def nudge(self, target: ConversationKey) -> PendingChat | None:
        """返回仍在时限且来源与目标都获准的下一条维护员叮嘱。"""
        if not self.config.chat_nudges_enabled or not self.allows(target):
            return None
        with closing(open_connection(self.inbox.database_path, read_only=True)) as db:
            rows = db.execute(
                "SELECT * FROM chat_pending WHERE kind = 'nudge' AND target = ? "
                "AND due > ? ORDER BY id LIMIT ?",
                (target.language_scope_key(), self.clock.now().timestamp(), _MAX_PENDING),
            ).fetchall()
        return next(
            (item for row in rows if self._still_valid(item := PendingChat.from_row(row))), None
        )

    def nudge_authorized(self, item: PendingChat) -> bool:
        """回复送出前复核叮嘱的权限和时限。"""
        return (
            self.config.chat_nudges_enabled
            and item.due > self.clock.now().timestamp()
            and self._still_valid(item)
        )

    def current(self, item: PendingChat, anchor: Perception) -> bool:
        """到期后仍在原来的会话；非显式提醒还必须没有新来信。"""
        if (
            not anchor.route
            or ConversationKey.from_perception(anchor) != item.target
            or not self._still_valid(item)
        ):
            return False
        if item.kind == "reminder":
            return self.config.chat_reminders_enabled
        latest = self.inbox.last_incoming(item.target)
        return bool(
            self.config.chat_rechecks_enabled and latest and latest.perception.route == anchor.route
        )
