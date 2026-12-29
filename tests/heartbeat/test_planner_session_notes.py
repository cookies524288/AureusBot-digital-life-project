"""会话便笺的提示编号、证据快照与调用时权限。"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, create_autospec

import pytest

from aureus.heartbeat.context import build_plan_prompt
from aureus.heartbeat.planner_session_notes import PlannerSessionNotes
from aureus.heartbeat.planner_tools import PlannerToolOptions
from aureus.heartbeat.session_notes import NoteChange, NoteRejectedError, SessionSettingsStore
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


def _record(identifier: int, actor: ActorType) -> TimelineRecord:
    return TimelineRecord(
        id=identifier,
        timestamp=datetime(2026, 12, 12, tzinfo=UTC),
        actor_type=actor,
        event_type="message",
        content=f"原文{identifier}",
        visibility=VisibilityScope.USER_ONLY,
    )


@pytest.mark.asyncio
async def test_prompt_and_action_share_only_frozen_incoming_references() -> None:
    records = [
        _record(11, ActorType.USER),
        _record(-23, ActorType.PERSON),
        _record(34, ActorType.ME),
        _record(45, ActorType.SYSTEM),
    ]
    prompt = build_plan_prompt(
        (), records, "用户", UTC, options=PlannerToolOptions(session_notes=True)
    )
    assert prompt.count("[来信编号 ") == 2
    assert "[来信编号 m11]" in prompt and "[来信编号 m-23]" in prompt
    assert "[来信编号 " not in build_plan_prompt((), records, "用户", UTC)
    store = create_autospec(SessionSettingsStore, instance=True)
    store.bot_change.return_value = [{"content": "原文"}]
    judge = AsyncMock()
    notes = PlannerSessionNotes(store, "group:a", records, judge)
    records[0].content = "后来替换的内容"
    records.clear()

    def current() -> bool:
        return True

    note = NoteChange("list", reason="核对", evidence_ref="m11")
    assert await notes.bind(current)(note) == '[{"content": "原文"}]'
    store.bot_change.assert_awaited_once_with(
        "group:a", note, {"m11": "原文11", "m-23": "原文-23"}, judge, current=current
    )


@pytest.mark.asyncio
async def test_each_binding_rechecks_authorization_and_exposes_storage_errors() -> None:
    store = create_autospec(SessionSettingsStore, instance=True)
    notes = PlannerSessionNotes(store, "group:a", [_record(11, ActorType.USER)], AsyncMock())
    note = NoteChange("add", "先问候", reason="相处分寸", evidence_ref="m11")
    active = {"foreground", "delegate"}
    foreground = notes.bind(lambda: "foreground" in active)
    delegate = notes.bind(lambda: "delegate" in active)
    active.remove("foreground")
    assert await foreground(note) == "会话已失去本轮规划权限。"
    store.bot_change.assert_not_awaited()
    store.bot_change.return_value = 17
    assert await delegate(note) == "17"
    active.remove("delegate")
    assert await delegate(note) == "会话已失去本轮规划权限。"
    store.bot_change.assert_awaited_once()
    active.add("foreground")
    store.bot_change.side_effect = NoteRejectedError("便笺已锁定")
    assert await foreground(note) == "便笺已锁定"
    store.bot_change.side_effect = RuntimeError("存储异常")
    with pytest.raises(RuntimeError, match="存储异常"):
        await foreground(note)
