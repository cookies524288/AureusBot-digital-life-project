"""Conversation, exploration, and delivery-receipt access for short-term thoughts (D343, D501)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from aureus.agenda.thoughts import Thought, ThoughtDraft, ThoughtStore
from aureus.heartbeat.boredom_stimulation import EffectiveActivity
from aureus.heartbeat.impulse_arbiter import thought_priority
from aureus.heartbeat.inbox_store import ConversationKey

if TYPE_CHECKING:
    from aureus.heartbeat.main_loop import Heartbeat

_PROMPT_LIMIT = 3


class ThoughtRuntime:
    """Route active short-term thoughts into lobby arbitration and conversation prompts."""

    def __init__(self, store: ThoughtStore | None) -> None:
        self.store = store
        self.selected: Thought | None = None
        self.current_reflections: Callable[[set[int]], set[int]] | None = None

    async def _visible(self, rows: tuple[Thought, ...]) -> tuple[Thought, ...]:
        """D442 links reflection follow-ups to their private note; associative thoughts omit IDs."""

        def link(row: Thought) -> int | None:
            return row.thought_record_id if row.source == "reflection" else None

        ids = {identifier for row in rows if (identifier := link(row)) is not None}
        if not ids or self.current_reflections is None:
            return rows
        current = await asyncio.to_thread(self.current_reflections, ids)
        return tuple(row for row in rows if link(row) is None or link(row) in current)

    @property
    def enabled(self) -> bool:
        """Return False when thought storage is missing or disabled."""
        return self.store is not None and self.store.enabled

    async def scoped_thoughts(
        self,
        scope: str | None,
        *,
        lobby: bool = False,
        all_scopes: bool = False,
        allows: Callable[[ConversationKey], bool] | None = None,
    ) -> tuple[Thought, ...]:
        """Return up to three visible thoughts, prioritizing the currently selected one."""
        if self.store is None:
            return ()
        rows = await asyncio.to_thread(
            self.store.list_active, scope=scope, all_scopes=lobby or all_scopes
        )
        rows = await self._visible(rows)
        if lobby:
            rows = tuple(row for row in rows if row.kind != "curiosity" or row.explorable)
        if allows is not None:
            rows = tuple(row for row in rows if _in_scope(row, allows))
        if not lobby and not all_scopes:
            rows = tuple(
                row
                for row in rows
                if row.target_scope is not None or row.kind in ("personal", "share", "curiosity")
            )
        selected = self.selected
        if selected is not None:
            rows = tuple(sorted(rows, key=lambda item: item.id != selected.id))
        return rows[:_PROMPT_LIMIT]

    async def overview_thoughts(
        self, allows: Callable[[ConversationKey], bool]
    ) -> list[dict[str, object]]:
        """Project currently authorized thoughts for the overview and monitor cards."""
        if self.store is None:
            return []
        rows = await self._visible(await asyncio.to_thread(self.store.list_active, all_scopes=True))
        return [
            {
                "id": row.id,
                "title": row.title,
                "kind": row.kind,
                "passion": row.passion,
                "due_at": row.due_at,
            }
            for row in rows
            if _in_scope(row, allows)
        ]

    async def select_impulse_candidate(self, heartbeat: Heartbeat) -> Thought | None:
        """Select the highest-priority eligible active thought for idle impulse arbitration."""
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
                if (
                    row.explorable and curiosity_ready
                    if row.kind == "curiosity"
                    else can_open_lobby and _in_scope(row, heartbeat._navigation.allows)
                )
            ),
            key=lambda row: thought_priority(now, row.passion, row.due_at),
            default=None,
        )

    async def start_thought(self, heartbeat: Heartbeat, item: Thought) -> None:
        """Launch exploration for curiosity thoughts or open the planning lobby otherwise."""
        if item.kind == "curiosity":
            if item.explorable:
                await heartbeat._maybe_start_exploration(thought=item)
            return
        self.selected = item
        heartbeat._navigation.open_lobby("有一个念头想继续推进。")
        await heartbeat._navigation.start()
        if heartbeat._thought is None:
            self.selected = None

    async def settle_exploration(
        self, heartbeat: Heartbeat, item_id: int | None, share: ThoughtDraft | None
    ) -> None:
        """Close a completed curiosity thought strictly before adding its share thought."""
        store = self.store
        if store is None:
            return
        if item_id is not None:
            if not await asyncio.to_thread(
                store.close_thought, item_id, "done", scope=None, curiosity_only=True
            ):
                return
            await self.record_completed(heartbeat, item_id)
        if share is not None:
            await asyncio.to_thread(store.add_thought, share)

    async def record_delivered(self, heartbeat: Heartbeat, item_id: int, scope: str | None) -> None:
        """Mark a thought complete only after its associated reply delivery is confirmed."""
        if self.store is None or not await asyncio.to_thread(
            self.store.close_thought,
            item_id,
            "done",
            scope=scope,
        ):
            return
        await self.record_completed(heartbeat, item_id)

    async def record_completed(self, heartbeat: Heartbeat, item_id: int) -> None:
        """Relieve boredom when a real completion receipt arrives for a thought."""
        heartbeat._impulses.record_thought_completion(item_id)
        reading = heartbeat._reading
        await heartbeat._boredom_stimulation.relieve(
            EffectiveActivity.THOUGHT,
            reading.boredom.level if reading else 0.0,
            "完成了一个念头。",
        )

    async def record_shared_finding(self, heartbeat: Heartbeat, finding_id: int) -> None:
        """Close the share thought linked to a confirmed exploration finding."""
        if self.store is None:
            return
        rows = await asyncio.to_thread(self.store.list_active)
        for item in rows:
            if item.source == "exploration" and item.detail == f"finding:{finding_id}":
                await self.record_delivered(heartbeat, item.id, None)


def _in_scope(item: Thought, allows: Callable[[ConversationKey], bool]) -> bool:
    return item.target_scope is None or allows(ConversationKey.from_scope_key(item.target_scope))


def format_thoughts_prompt(
    items: tuple[Thought, ...],
    *,
    lobby: bool = False,
    selected: Thought | None = None,
    has_eligible: bool = False,
) -> str:
    """Render a compact prompt block for active short-term thoughts."""
    if not items:
        return ""
    lines = [f"#{item.id} {item.title}" for item in items]
    if selected is not None and selected.id in {item.id for item in items}:
        hint = f"这轮想尝试推进 #{selected.id}。"
        if lobby and selected.target_scope:
            target = ConversationKey.from_scope_key(selected.target_scope)
            hint += f" 对应窗口为 {target.platform} {target.kind} {target.recipient_id}。"
        lines.append(hint)
    elif not lobby and has_eligible:
        lines.append("只在实际推进对应念头时在回复参数里带上 thought_id。")
    return "【最近的念头】\n" + "\n".join(lines)
