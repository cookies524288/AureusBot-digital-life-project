"""会话、子代理及投递回执对未完之事的访问。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Literal

from pydantic import Field

from aureus.agenda.open_loops import MAX_OPEN_LOOP_TITLE, OpenLoop, OpenLoopDraft, OpenLoopStore
from aureus.heartbeat.boredom_stimulation import EffectiveActivity
from aureus.heartbeat.impulse_arbiter import open_loop_priority
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.subagent_tools import _Arguments

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

_PROMPT_LIMIT = 3


class OpenLoopOperation(_Arguments):
    """子代理只管理经当前会话授权的短线索。"""

    action: Literal["list", "add", "complete", "drop"]
    item_id: int | None = Field(default=None, ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=MAX_OPEN_LOOP_TITLE)
    kind: Literal["follow_up", "curiosity", "share", "personal"] = "personal"


class OpenLoopRuntime:
    """把未完之事送入既有大厅与会话。"""

    def __init__(self, store: OpenLoopStore | None) -> None:
        self.store = store
        self.selected: OpenLoop | None = None
        self.current_reflections: Callable[[set[int]], set[int]] | None = None

    async def _visible(self, rows: tuple[OpenLoop, ...]) -> tuple[OpenLoop, ...]:
        """D442 links ordinary follow-ups to their private note, unlike D343 thought intents."""

        def link(row: OpenLoop) -> int | None:
            return row.thought_record_id if row.source == "reflection" and not row.intent else None

        ids = {identifier for row in rows if (identifier := link(row)) is not None}
        if not ids or self.current_reflections is None:
            return rows
        current = await asyncio.to_thread(self.current_reflections, ids)
        return tuple(row for row in rows if link(row) is None or link(row) in current)

    @property
    def enabled(self) -> bool:
        """未装配时没有存储，也不向模型提供功能。"""
        return self.store is not None and self.store.enabled

    async def scoped(
        self,
        scope: str | None,
        *,
        lobby: bool = False,
        all_scopes: bool = False,
        allows: Callable[[ConversationKey], bool] | None = None,
    ) -> tuple[OpenLoop, ...]:
        """读取短列表，会话只读自己和个人条目。"""
        if self.store is None:
            return ()
        rows = await asyncio.to_thread(
            self.store.list_active, scope=scope, all_scopes=lobby or all_scopes
        )
        rows = tuple(row for row in await self._visible(rows) if not row.internal_only)
        if lobby:
            rows = tuple(row for row in rows if row.kind != "curiosity" or row.explorable)
        if allows is not None:
            rows = tuple(row for row in rows if _in_scope(row, allows))
        if all_scopes and not lobby:
            rows = tuple(row for row in rows if not row.intent or row.target_scope in (None, scope))
        if not lobby and not all_scopes:
            rows = tuple(
                row
                for row in rows
                if row.target_scope is not None
                or row.kind in ("personal", "share", "curiosity")
                or row.intent
            )
        selected = self.selected
        if selected is not None:
            rows = tuple(sorted(rows, key=lambda item: item.id != selected.id))
        return rows[:_PROMPT_LIMIT]

    async def overview(self, allows: Callable[[ConversationKey], bool]) -> list[dict[str, object]]:
        """总览列出当前可见的未完之事。"""
        if self.store is None:
            return []
        rows = await self._visible(await asyncio.to_thread(self.store.list_active, all_scopes=True))
        summaries: list[dict[str, object]] = []
        for row in rows:
            if not _in_scope(row, allows):
                continue
            summary: dict[str, object] = {
                "id": row.id,
                "title": label(row, cross_scope=True),
                "kind": row.kind,
                "passion": row.passion,
                "due_at": row.due_at,
            }
            if row.intent is not None:
                target = (
                    ConversationKey.from_scope_key(row.target_scope) if row.target_scope else None
                )
                summary.update(
                    intent=row.intent,
                    importance=row.importance,
                    thought_excerpt=row.detail,
                    thought_record_id=row.thought_record_id,
                    created_at=row.created_at,
                    target=(
                        f"{'群聊' if target.kind == 'group' else '私聊'} {target.recipient_id}"
                        if target
                        else None
                    ),
                )
                if row.internal_only:
                    summary["target"] = "仅供自己回想"
            summaries.append(summary)
        return summaries

    async def candidate(self, heartbeat: Heartbeat) -> OpenLoop | None:
        """已连接且已获准的有效条目才会进入仲裁。"""
        if not self.enabled or self.store is None:
            return None
        rows = await self._visible(await asyncio.to_thread(self.store.list_active, all_scopes=True))
        now = heartbeat._clock.now()
        reading = heartbeat._reading
        curiosity_ready = any(row.explorable for row in rows) and await asyncio.to_thread(
            heartbeat._exploration.ready,
            now,
            curiosity=True,
            tier=heartbeat._current_strategy().effective_tier,
            night=bool(reading and reading.sleep.night),
        )
        can_open_lobby = bool(heartbeat._navigation.platforms()) and (
            heartbeat._config.plan_organ in heartbeat._available_organs
        )
        return max(
            (
                row
                for row in rows
                if not row.intent
                and (
                    row.explorable and curiosity_ready
                    if row.kind == "curiosity"
                    else can_open_lobby and _in_scope(row, heartbeat._navigation.allows)
                )
            ),
            key=lambda row: open_loop_priority(now, row.passion, row.due_at),
            default=None,
        )

    async def start(self, heartbeat: Heartbeat, item: OpenLoop) -> None:
        """按已选条目打开已有的规划大厅。"""
        if item.kind == "curiosity":
            if item.explorable:
                await heartbeat._maybe_start_exploration(open_loop=item)
            return
        self.selected = item
        heartbeat._navigation.open_lobby("有一件尚未完成的事想继续推进。")
        await heartbeat._navigation.start()
        if heartbeat._thought is None:
            self.selected = None

    async def operate(
        self,
        operation: OpenLoopOperation,
        scope: str | None,
        allowed: Callable[[], bool],
        *,
        completed: Callable[[int], Awaitable[None]] | None = None,
    ) -> str:
        """子代理只能看到和更改当前许可范围内的条目。"""
        store = self.store
        if store is None or not self.enabled or not allowed():
            return "未完之事未开启或当前会话已失去权限。"
        if operation.action == "list":
            rows = await self.scoped(scope)
            if not allowed():
                return "当前会话已失去权限。"
            return json.dumps(
                [{"id": item.id, "title": item.title, "kind": item.kind} for item in rows],
                ensure_ascii=False,
            )
        if operation.action == "add":
            if operation.title is None or not operation.title.strip():
                return "请填写一条简短的自拟标题。"
            if scope is None and operation.kind not in ("personal", "curiosity"):
                return "请先进入相关会话再登记此类念头。"
            item = await asyncio.to_thread(
                store.add,
                OpenLoopDraft(
                    operation.title,
                    operation.kind,
                    "subagent",
                    target_scope=scope,
                ),
                authorized=allowed,
            )
            return f"已登记未完之事 {item.id}。" if item else "当前会话已失去权限。"
        if operation.item_id is None:
            return "请使用列表中的条目编号。"
        rows = await self.scoped(scope)
        item = next((row for row in rows if row.id == operation.item_id), None)
        if item is None:
            return "未找到当前范围内的有效条目。"
        if item.intent and operation.action == "complete":
            return "这条待办会在对应发言送达后完成。"
        closed = await asyncio.to_thread(
            store.close,
            operation.item_id,
            "done" if operation.action == "complete" else "dropped",
            scope=scope,
            authorized=allowed,
        )
        if closed and operation.action == "complete" and completed is not None:
            await completed(operation.item_id)
        return "已更新未完之事。" if closed else "未找到当前范围内的有效条目。"

    async def settle_exploration(
        self, heartbeat: Heartbeat, item_id: int | None, share: OpenLoopDraft | None
    ) -> None:
        """A lost curiosity must not evict another owner's item to make room for a share."""
        store = self.store
        if store is None:
            return
        if item_id is not None:
            if not await asyncio.to_thread(
                store.close, item_id, "done", scope=None, curiosity_only=True
            ):
                return
            await self.completed(heartbeat, item_id)
        if share is not None:
            await asyncio.to_thread(store.add, share)

    async def delivered(self, heartbeat: Heartbeat, item_id: int, scope: str | None) -> None:
        """只有被选中且明确获确认投递的条目才能完成。"""
        if self.store is None or not await asyncio.to_thread(
            self.store.close,
            item_id,
            "done",
            scope=scope,
        ):
            return
        await self.completed(heartbeat, item_id)

    async def completed(self, heartbeat: Heartbeat, item_id: int) -> None:
        """已确认推进的实际回执解除无聊。"""
        heartbeat._impulses.record_open_loop_completion(item_id)
        reading = heartbeat._reading
        await heartbeat._boredom_stimulation.relieve(
            EffectiveActivity.OPEN_LOOP,
            reading.boredom.level if reading else 0.0,
            "完成了一项惦记的事。",
        )

    async def shared_finding(self, heartbeat: Heartbeat, finding_id: int) -> None:
        """已确认分享的发现只会完成对应的探索条目。"""
        if self.store is None:
            return
        rows = await asyncio.to_thread(self.store.list_active)
        for item in rows:
            if item.source == "exploration" and item.detail == f"finding:{finding_id}":
                await self.delivered(heartbeat, item.id, None)


def label(item: OpenLoop, *, cross_scope: bool) -> str:
    """返回未完之事的标题。"""
    del cross_scope
    return item.title


def _in_scope(item: OpenLoop, allows: Callable[[ConversationKey], bool]) -> bool:
    return item.target_scope is None or allows(ConversationKey.from_scope_key(item.target_scope))


def prompt_text(
    items: tuple[OpenLoop, ...],
    *,
    lobby: bool = False,
    selected: OpenLoop | None = None,
) -> str:
    """渲染有限条目的简短提示，个人与会话范围区分。"""
    if not items:
        return ""
    lines = []
    for item in items:
        title = item.title
        if item.intent:
            if lobby and item.target_scope:
                target = ConversationKey.from_scope_key(item.target_scope)
                title = f"相关窗口 {target.platform} {target.kind} {target.recipient_id}"
            kind = "想问" if item.intent == "ask" else "想说"
            title = f"{item.importance} 级 · {kind} · {title}"
        lines.append(f"#{item.id} {title}")
    if selected is not None and selected.id in {item.id for item in items}:
        hint = f"这轮想尝试推进 #{selected.id}。"
        if lobby and selected.target_scope:
            target = ConversationKey.from_scope_key(selected.target_scope)
            hint += f" 对应窗口为 {target.platform} {target.kind} {target.recipient_id}。"
        lines.append(hint)
    if not lobby and any(item.intent for item in items):
        lines.append(
            "若是主动翻聊天，看当地时间、当前话题、相关的人是否在场，以及自己最近说过什么、"
            "有没有人接话，再决定开口会不会打扰。可以先离开、等一等，或顺着气氛吐槽、"
            "抽象整活、挑起话题。只在实际提到对应待办时带上其编号。"
        )
    return "【你最近惦记着的事】\n" + "\n".join(lines)
