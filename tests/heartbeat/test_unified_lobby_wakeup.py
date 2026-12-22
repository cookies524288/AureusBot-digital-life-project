"""D345 白日空闲自然巡检经过实际心跳调度。"""

import asyncio
import json
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from alembic import command

from aureus.common import HeartbeatConfig, ManualClock
from aureus.core.migrations import _alembic_config
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.chat_plugins import ChatRequest
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig
from tests.heartbeat.test_lobby_release_h05 import OTHER, OWNER_KEY, _add_dm, _make_qq_env
from tests.heartbeat.test_subagent_manager import SECRET, _finished
from tests.heartbeat.test_tired_reminder import _raise_fatigue
from tests.heartbeat.test_wait_accounting import _WaitOrgans


class LobbyOrgans(ScriptedOrgans):
    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        assert request.context["task"] == "lobby"
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "rest", {}),))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["finish", "plain", "disabled"])
async def test_lobby_subagent_finishes_without_conversation_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    summary = "s" * 200
    delegate = ToolCall("subagent", "delegate", {"task": "Review the options"})

    class DelegateOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            if request.context["task"] == "subagent":
                if mode == "plain":
                    return OrganResponse("planner", summary + "overflow")
                action = ToolCall("finish_subagent", "finish", {"summary": summary + "overflow"})
            elif mode != "disabled" and len(self.requests) == 1:
                action = delegate
            else:
                action = ToolCall("stop", "rest", {})
            return OrganResponse("planner", "", tool_calls=(action,))

    config = HeartbeatConfig(
        lobby_idle_wakeup_minutes=1,
        unified_lobby_wakeup_enabled=True,
        planner_subagent_enabled=mode != "disabled",
        planner_subagent_result_max_chars=len(summary),
        open_loops_enabled=False,
    )
    organs = DelegateOrgans(None)
    rig = make_rig([], tmp_path, None, enabled=False, organs=organs, config=config)
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    lookup, share = AsyncMock(), Mock()
    monkeypatch.setattr(heart._conversation.planning._recall, "_retrieve", lookup)
    monkeypatch.setattr("aureus.heartbeat.heartbeat_delivery.note_motive_delivery", share)
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    try:
        await heart.beat()
        clock.advance(timedelta(minutes=1))
        await heart.beat()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert not rig.sent and not heart._subagent_callbacks
        lookup.assert_not_called()
        share.assert_not_called()
        first = organs.requests[0]
        assert first.context["task"] == "lobby" and not first.tool_history
        assert ("subagent" in {t.name for t in first.tools}) == (mode != "disabled")
        if mode == "disabled":
            assert len(organs.requests) == 1
            return
        _, child, resumed = organs.requests
        assert child.context["task"] == "subagent" and not child.tool_history
        assert {t.name for t in child.tools} == {"finish_subagent"}
        assert resumed.context["task"] == "lobby" and resumed.prompt == first.prompt
        [exchange] = resumed.tool_history
        assert exchange.calls == (delegate,)
        [result] = exchange.results
        assert result.call_id == delegate.call_id
        assert json.loads(result.content) == {"status": "completed", "summary": summary}
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_idle_heartbeat_waits_for_lobby_interval_and_stop_restarts_it(tmp_path: Path) -> None:
    organs = LobbyOrgans(None)
    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=organs,
        config=HeartbeatConfig(lobby_idle_wakeup_minutes=3, unified_lobby_wakeup_enabled=True),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    try:
        await heart.beat()
        clock.advance(timedelta(minutes=2, seconds=59))
        await heart.beat()
        assert not organs.requests
        clock.advance(timedelta(seconds=1))
        await heart.beat()
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert len(organs.requests) == 1
        assert "空闲自然醒来" in organs.requests[0].prompt
        clock.advance(timedelta(minutes=2, seconds=59))
        await heart.beat()
        assert len(organs.requests) == 1
        assert not rig.sent
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_zero_interval_only_opens_lobby_when_unread_exists(tmp_path: Path) -> None:
    organs = LobbyOrgans(None)
    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=organs,
        config=HeartbeatConfig(lobby_idle_wakeup_minutes=0, unified_lobby_wakeup_enabled=True),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        await heart.beat()
        assert not organs.requests
        assert heart.submit(
            Perception(
                "web",
                "local",
                "有未读来信",
                VisibilityScope.USER_ONLY,
                TrustLevel.VERIFIED_USER,
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.requests) == 1
        await heart.beat()
        await heart.beat()
        assert len(organs.requests) == 1
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_lobby_view_keeps_zero_unread_platform_entry(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None, enabled=False, config=HeartbeatConfig())
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        await heart.beat()
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot is not None
        assert "【收件箱】" in snapshot.body_text
        assert "web 未读 0 条" in snapshot.body_text
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_session_prompt_lists_cross_session_open_loops(tmp_path: Path) -> None:
    from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
    from aureus.heartbeat.open_loop_runtime import OpenLoopRuntime

    organs = ScriptedOrgans(None)
    rig = make_rig([], tmp_path, None, enabled=False, organs=organs, config=HeartbeatConfig())
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    database_path = tmp_path / "open-loops.db"
    os.environ["AUREUS_DB_PATH"] = str(database_path)
    command.upgrade(_alembic_config(), "head")
    store = OpenLoopStore(database_path, clock)
    store.add(
        OpenLoopDraft(
            title="跨会话惦记",
            kind="personal",
            target_scope="qq:account:group:other",
            source="subagent",
        )
    )
    heart._open_loop_runtime = OpenLoopRuntime(store)
    try:
        assert heart.submit(
            Perception(
                "web", "local", "新消息", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        request = next(request for request in organs.requests if request.context["task"] == "plan")
        assert "跨会话惦记" in request.prompt
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("fatigued", [False, True])
async def test_reminder_callback_and_routine_lobby(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fatigued: bool
) -> None:
    """R70/R71/R77. A due reminder keeps the foreground with routine work waiting."""
    organs = _WaitOrgans(wait=False)
    heart, store, chat, _, clock, sent, closables = _make_qq_env(
        tmp_path, organs, fatigue_enabled=True
    )
    try:
        original = _add_dm(store, "original")
        store.mark_read([original.id])
        monkeypatch.delattr(chat, "permitted")
        result = await chat.run(
            original.perception,
            ChatRequest("create_reminder", text="R77_REMINDER", seconds=60),
            writable=True,
        )
        assert "已登记" in result
        assert heart._platform_inbox
        heart._platform_inbox._idle_before_reading = timedelta(seconds=60)
        await heart.beat()
        other = _add_dm(store, "ordinary", sender_id=OTHER, is_owner=False)
        manager = heart._subagent_manager
        assert manager is not None
        manager.spawn(OWNER_KEY.parameters(), OWNER_KEY, original.perception, "查询", _finished)
        await asyncio.sleep(0)
        assert heart._subagent_callbacks
        if fatigued:
            _raise_fatigue(heart)
        clock.advance(timedelta(seconds=60))
        await heart.beat()
        await heart.wait_for_thought()
        [first] = organs.plans
        assert "R77_REMINDER" in first.prompt and SECRET not in first.prompt
        assert not organs.lobby_calls and heart._subagent_callbacks
        await heart.beat()
        await heart.wait_for_thought()
        assert len(organs.plans) == 2 and SECRET in organs.plans[1].prompt
        assert not chat.has_timed_items() and not sent
        assert store.latest_unread(other.conversation, 1) == [other]
        assert not heart._subagent_callbacks and not organs.lobby_calls
    finally:
        await heart.shut_down()
        for resource in closables:
            resource.close()
