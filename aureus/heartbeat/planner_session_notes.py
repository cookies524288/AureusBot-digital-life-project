"""本轮会话便笺的来信证据和工具操作（D298）。"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from aureus.heartbeat.session_notes import NoteChange, NoteRejectedError, SessionSettingsStore
from aureus.heartbeat.tool_result_store import ToolReceipt
from aureus.timeline import ActorType, TimelineRecord

if TYPE_CHECKING:
    from aureus.heartbeat.conversation_deps import OrganCall


def note_evidence_ref(record: TimelineRecord) -> str | None:
    """提示和工具只认用户或联系人的原始来信编号。"""
    if record.actor_type in (ActorType.USER, ActorType.PERSON):
        return f"m{record.id}"
    return None


class PlannerSessionNotes:
    """前台和异步委托共用一轮原文，各自按执行时的权限操作。"""

    def __init__(
        self,
        store: SessionSettingsStore,
        scope: str,
        messages: Sequence[TimelineRecord],
        judge: OrganCall,
    ) -> None:
        self._store = store
        self._scope = scope
        self._evidence = {
            reference: record.content
            for record in messages
            if (reference := note_evidence_ref(record)) is not None
        }
        self._judge = judge

    def bind(self, current: Callable[[], bool]) -> Callable[[NoteChange], Awaitable[str]]:
        """绑定权限检查而不是检查结果，写入时仍由存储再次复核。"""

        async def change(note: NoteChange) -> str:
            if not current():
                return ToolReceipt("会话已失去本轮规划权限。", "rejected")
            try:
                result = await self._store.bot_change(
                    self._scope, note, self._evidence, self._judge, current=current
                )
            except NoteRejectedError as error:
                return ToolReceipt(str(error), "rejected")
            if isinstance(result, int):
                return ToolReceipt(str(result), "completed", detail=f"已变更注意事项 #{result}。")
            return json.dumps(result, ensure_ascii=False)

        return change
