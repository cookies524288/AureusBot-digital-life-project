"""后台子代理的作用域和心跳收尾。"""

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import navigation_enter
from aureus.heartbeat.conversation_round import _DelegatedRecall, _PlannerRun
from aureus.heartbeat.events import EVENT_ORGAN_CALL_ABANDONED, EVENT_TOOL_CALLED
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import maybe_start_subagent_callback
from aureus.heartbeat.subagent_manager import SubagentManager, current_task_results
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.organs import CallPurpose, OrganRequest, OrganResponse, ToolCall
from aureus.safety import EnergyDepletedError
from aureus.safety.permissions import ACTION_CALL_ORGAN, PermissionDecision
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_judging_flow import CHANNEL, NOW, Rig, ScriptedOrgans, make_rig
from tests.heartbeat.test_judging_flow import made as rigs
from tests.heartbeat.test_proactive_entry_identity import _enter_entry
from tests.heartbeat.test_recall_continuation import _STOP, _history
from tests.planner_fixtures import is_reply_review
from tests.prompt_assertions import dialogue_text

__all__ = ["rigs"]

pytestmark = pytest.mark.asyncio

SECRET = "这是仅给规划器的后台结果"
TARGET = Perception(
    CHANNEL, "local", "用户原话", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
)
SCOPE = social_scope(TARGET).parameters()


async def _finished() -> SubagentToolResult[None]:
    return SubagentToolResult("completed", SECRET, 2, 1, 100)


async def test_manager_scope_limit_and_cancel() -> None:
    completed = []
    clock = ManualClock(NOW)
    manager = SubagentManager(clock, 1, lambda _: True, completed.append)
    other = ConversationKey(CHANNEL, "", "local", "other").parameters()
    running, released = asyncio.Event(), asyncio.Event()

    async def waiting() -> SubagentToolResult[None]:
        running.set()
        try:
            await asyncio.Future()
        finally:
            released.set()
        return await _finished()

    first = manager.spawn(SCOPE, None, TARGET, "私密任务", waiting)
    await running.wait()
    with pytest.raises(ValueError, match="并发上限"):
        manager.spawn(SCOPE, None, TARGET, "超限", _finished)
    assert manager.status(other, first.task_id) == ()
    assert not manager.cancel(other, first.task_id)
    second = manager.spawn(other, None, replace(TARGET, sender_id="other"), "其他会话", _finished)
    await asyncio.sleep(0)
    assert [record.task_id for record in completed] == [second.task_id]
    assert manager.cancel(SCOPE, first.task_id)
    await manager.cancel_all("关闭")
    assert released.is_set()
    assert manager.snapshot()["active_count"] == 0
    assert manager.status(SCOPE, first.task_id)[0].status == "cancelled"
    assert SECRET not in str(manager.snapshot())
    assert "私密任务" not in str(manager.snapshot())


async def test_manager_keeps_twenty_latest_finished_records_by_completion() -> None:
    manager = SubagentManager(ManualClock(NOW), 2, lambda _: True, lambda _: None)
    last = asyncio.Event()

    async def waiting() -> SubagentToolResult[None]:
        await last.wait()
        return await _finished()

    oldest_dispatch = manager.spawn(SCOPE, None, TARGET, "稍后完成", waiting)
    for _ in range(21):
        manager.spawn(SCOPE, None, TARGET, "先完成", _finished)
        await asyncio.sleep(0)
    last.set()
    await asyncio.sleep(0)
    recent = manager.status(SCOPE)
    assert len(recent) == 20
    assert recent[0].task_id == oldest_dispatch.task_id
    assert not manager.status(SCOPE, "sa-2")


def _make_async_rig(
    made: list[Rig], tmp_path: Path, *, organs: ScriptedOrgans | None = None
) -> Rig:
    return make_rig(
        made,
        tmp_path,
        None,
        organs=organs,
        config=HeartbeatConfig(
            planner_subagent_enabled=True,
            planner_subagent_async_enabled=True,
            planner_subagent_organ="summarizer",
        ),
    )


async def test_terminal_planner_dispatches_background_work_on_normal_reply(
    rigs: list[Rig],
    tmp_path: Path,
) -> None:
    release = asyncio.Event()
    finished = asyncio.Event()

    class DelegateOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "summarizer" and request.context.get("task") == "subagent":
                await release.wait()
                finished.set()
                return OrganResponse("summarizer", suggestion=SECRET)
            if (
                request.organ_id == "planner"
                and not request.tool_history
                and SECRET not in request.prompt
            ):
                response = await super().call(request)
                return replace(
                    response,
                    tool_calls=(
                        *response.tool_calls,
                        ToolCall("subagent", "delegate", {"task": "调查问题"}),
                    ),
                )
            return await super().call(request)

    rig = _make_async_rig(rigs, tmp_path, organs=DelegateOrgans(None))
    manager = rig.heartbeat._subagent_manager
    assert manager is not None
    await rig.exchange("请调查这个问题")
    assert rig.sent and manager.snapshot()["active_count"] == 1
    release.set()
    await asyncio.wait_for(finished.wait(), timeout=2)
    async with asyncio.timeout(2):
        while not rig.heartbeat._subagent_callbacks:
            await asyncio.sleep(0)
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()
    assert any(SECRET in request.prompt for request in rig.organs.requests)
    assert manager.snapshot()["active_count"] == 0


async def test_callbacks_merge_after_normal_reply_in_same_session(
    rigs: list[Rig],
    tmp_path: Path,
) -> None:
    rig = _make_async_rig(rigs, tmp_path)
    heartbeat = rig.heartbeat
    manager = heartbeat._subagent_manager
    assert manager is not None
    enabled = asyncio.Event()

    async def waiting() -> SubagentToolResult[None]:
        await enabled.wait()
        return await _finished()

    manager.spawn(SCOPE, None, TARGET, "查询 A", waiting)
    manager.spawn(SCOPE, None, TARGET, "查询 B", waiting)
    assert heartbeat._thought is None
    await rig.exchange("仍可普通聊天")
    assert rig.sent
    enabled.set()
    await asyncio.sleep(0)
    assert len(heartbeat._subagent_callbacks) == 2
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    callback_requests = [request for request in rig.organs.requests if SECRET in request.prompt]
    assert len(callback_requests) == 1
    assert callback_requests[0].organ_id == "planner"
    assert "[后台子代理任务 sa-1 已完成" in callback_requests[0].prompt
    assert "[后台子代理任务 sa-2 已完成" in callback_requests[0].prompt
    assert not heartbeat._subagent_callbacks
    assert heartbeat._navigation.pending_entry and len(rig.sent) == 2
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    assert is_reply_review(rig.organs.requests[-1])
    assert not heartbeat._navigation.pending_entry and len(rig.sent) == 2
    assert all(SECRET not in str(record) for record in rig.timeline.query(TimelineQuery(limit=100)))


async def test_callback_rechecks_session_after_assembling_job(
    rigs: list[Rig],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heartbeat = _make_async_rig(rigs, tmp_path).heartbeat
    manager = heartbeat._subagent_manager
    assert manager is not None
    manager.spawn(SCOPE, None, TARGET, "查询", _finished)
    await asyncio.sleep(0)
    build_job = heartbeat._reply_job

    async def build_then_disable(batch):
        job = await build_job(batch)
        monkeypatch.setattr(heartbeat, "_session_enabled", lambda _: False)
        return job

    monkeypatch.setattr(heartbeat, "_reply_job", build_then_disable)
    await maybe_start_subagent_callback(heartbeat)
    assert heartbeat._thought is None
    assert not heartbeat._subagent_callbacks


async def test_callback_waits_for_web_reply_queue_and_delivery_receipt(
    rigs: list[Rig],
    tmp_path: Path,
) -> None:
    class SplitReplyOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "replyer":
                return OrganResponse("replyer", "这是第一段。///这是还在打字的第二段。")
            return await super().call(request)

    rig = make_rig(
        rigs,
        tmp_path,
        None,
        organs=SplitReplyOrgans(None),
        config=HeartbeatConfig(planner_subagent_async_enabled=True),
    )
    heartbeat = rig.heartbeat
    target = replace(TARGET, channel="web")
    heartbeat.attach_channel("web", rig.sent.append, confirms_delivery=True)
    clock = heartbeat._clock
    assert isinstance(clock, ManualClock)
    manager = heartbeat._subagent_manager
    assert manager is not None
    assert heartbeat.submit(target)
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    assert len(rig.sent) == 1 and rig.sent[0].confirm_delivery is not None
    rig.sent[0].confirm_delivery()
    manager.spawn(social_scope(target).parameters(), None, target, "查询", _finished)
    await asyncio.sleep(0)
    assert len(heartbeat._subagent_callbacks) == 1
    await heartbeat.beat()
    assert heartbeat._thought is None and len(rig.sent) == 1

    clock.advance(timedelta(seconds=60))
    await heartbeat.beat()
    assert heartbeat._thought is None
    assert len(rig.sent) == 2 and rig.sent[1].confirm_delivery is not None
    rig.sent[1].confirm_delivery()
    await heartbeat.beat()
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    assert not heartbeat._subagent_callbacks
    await heartbeat.wait_for_thought()
    assert any(SECRET in request.prompt for request in rig.organs.requests)


@pytest.mark.parametrize("mode", ["halt", "shutdown", "maintenance"])
async def test_pausing_heartbeat_clears_callbacks_and_cancels_work(
    rigs: list[Rig],
    tmp_path: Path,
    mode: str,
) -> None:
    heartbeat = _make_async_rig(rigs, tmp_path).heartbeat
    manager = heartbeat._subagent_manager
    assert manager is not None
    running, released = asyncio.Event(), asyncio.Event()

    async def waiting() -> SubagentToolResult[None]:
        running.set()
        try:
            await asyncio.Future()
        finally:
            released.set()
        return await _finished()

    manager.spawn(SCOPE, None, TARGET, "待收取", _finished)
    task = manager.spawn(SCOPE, None, TARGET, "还在查", waiting)
    await running.wait()
    assert len(heartbeat._subagent_callbacks) == 1
    if mode == "shutdown":
        await heartbeat.shut_down("测试关闭")
    elif mode == "maintenance":
        heartbeat.set_maintenance_paused(True)
        assert not manager.allows(TARGET)
        with pytest.raises(ValueError, match="不允许派发"):
            manager.spawn(SCOPE, None, TARGET, "暂停后的任务", _finished)
        await released.wait()
    else:
        assert heartbeat.halt("测试急停")
        await heartbeat.beat()
    assert not heartbeat._subagent_callbacks
    assert released.is_set()
    assert manager.status(SCOPE, task.task_id)[0].status == "cancelled"


async def test_shutdown_cancels_callback_thought_without_user_notice(
    rigs: list[Rig],
    tmp_path: Path,
) -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    class BlockingCallback(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.organ_id == "planner" and SECRET in request.prompt
            started.set()
            try:
                await asyncio.Future()
            finally:
                cancelled.set()
            return await super().call(request)

    rig = make_rig(
        rigs,
        tmp_path,
        None,
        organs=BlockingCallback(None),
        config=HeartbeatConfig(shutdown_grace_seconds=0),
    )
    heartbeat = rig.heartbeat
    manager = heartbeat._subagent_manager
    assert manager is not None
    manager.spawn(SCOPE, None, TARGET, "关闭前完成", _finished)
    await asyncio.sleep(0)
    await maybe_start_subagent_callback(heartbeat)
    await asyncio.wait_for(started.wait(), timeout=2)
    sent = list(rig.sent)
    await heartbeat.shut_down("测试关闭")
    assert cancelled.is_set()
    assert not rig.records(EVENT_ORGAN_CALL_ABANDONED)
    assert all("这条消息来不及回复" not in message.content for message in rig.sent[len(sent) :])


@pytest.mark.parametrize("revoked", [False, True])
async def test_background_note_rechecks_live_permission_after_foreground_restart(
    rigs: list[Rig],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    revoked: bool,
) -> None:
    entered, release = asyncio.Event(), asyncio.Event()
    note_checks: list[bool] = []
    foreground = _PlannerRun()

    class Notes:
        def enabled(self, scope):
            return True

        async def bot_change(self, scope, note, evidence, call, *, current):
            note_checks.append(current())
            assert evidence and note.action == "list"
            return "笔记已读取"

    class NoteOrgans(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "subagent":
                if not request.tool_history:
                    assert "manage_session_notes" in {tool.name for tool in request.tools}
                    entered.set()
                    await release.wait()
                    call = ToolCall(
                        "manage_session_notes",
                        "notes",
                        {
                            "action": "list",
                            "reason": "检查当前笔记",
                            "evidence_ref": "m1",
                        },
                    )
                    return OrganResponse(request.organ_id, "", tool_calls=(call,))
                assert "笔记已读取" in request.tool_history[-1].results[0].content
                return OrganResponse(request.organ_id, "已检查会话笔记。")
            response = await super().call(request)
            if request.organ_id == "planner" and not request.tool_history:
                return replace(
                    response,
                    tool_calls=(
                        ToolCall("subagent", "delegate", {"task": "检查会话笔记"}),
                        *response.tool_calls,
                    ),
                )
            return response

    rig = _make_async_rig(rigs, tmp_path, organs=NoteOrgans(None))
    heartbeat = rig.heartbeat
    manager = heartbeat._subagent_manager
    assert manager is not None
    monkeypatch.setattr(heartbeat._conversation.planning, "_session_settings", Notes())
    build_job = heartbeat._reply_job

    async def build_with_run(batch, **kwargs):
        job = await build_job(batch, **kwargs)
        return replace(job, planner_run=foreground) if job.has_inbound_source else job

    monkeypatch.setattr(heartbeat, "_reply_job", build_with_run)
    await rig.exchange("请检查会话笔记")
    await asyncio.wait_for(entered.wait(), timeout=2)
    [task] = manager.status(SCOPE)
    assert task.status == "running"
    foreground.restart_requested = True
    if revoked:
        original_check = heartbeat._permissions.check

        def check(action: str) -> PermissionDecision:
            if action == ACTION_CALL_ORGAN:
                return PermissionDecision(False)
            return original_check(action)

        monkeypatch.setattr(heartbeat._permissions, "check", check)
    release.set()
    async with asyncio.timeout(2):
        while manager.status(SCOPE)[0].status == "running":
            await asyncio.sleep(0)
    assert note_checks == ([] if revoked else [True])
    assert manager.status(SCOPE)[0].status == ("cancelled" if revoked else "completed")


@pytest.mark.parametrize("hard", [False, True])
@pytest.mark.parametrize("queued", [False, True])
async def test_local_delegation_uses_direct_input_before_status_and_callback(
    rigs: list[Rig], tmp_path: Path, hard: bool, queued: bool
) -> None:
    started, release = asyncio.Event(), asyncio.Event()
    status = False

    class Direct(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            if request.context["task"] == "subagent":
                assert not request.tool_history and SECRET in request.prompt
                started.set()
                await release.wait()
                return OrganResponse(request.organ_id, SECRET)
            delegate = ToolCall("subagent", "direct", {"task": SECRET})
            check = ToolCall("subagent_status", "check", {"task_id": "sa-1"})
            calls = (check, delegate) if status else (delegate, _STOP)
            return OrganResponse(
                request.organ_id, "", tool_calls=calls if not request.tool_history else (_STOP,)
            )

    rig = _make_async_rig(rigs, tmp_path, organs=Direct(None))
    heart = rig.heartbeat
    manager = heart._subagent_manager
    assert manager is not None
    await rig.exchange(SECRET)
    await asyncio.wait_for(started.wait(), timeout=2)
    [pending] = manager._tasks.values()
    if queued:
        release.set()
        await asyncio.wait_for(pending, timeout=2)
        assert len(heart._subagent_callbacks) == 1
    rig.organs.requests.clear()
    ids = await clear_working_memory(heart, TARGET, before_id=None, hard=hard)
    assert ids and any(r.content == SECRET for r in rig.timeline.get_many(list(ids)))
    release.set()
    await asyncio.wait_for(pending, timeout=2)
    await maybe_start_subagent_callback(heart)
    await heart.wait_for_thought()
    await heart.beat()
    assert not heart._subagent_callbacks and not rig.organs.requests
    status = True
    await rig.exchange("check")
    [request] = rig.organs.requests
    assert SECRET not in dialogue_text(request) + _history(request)
    assert len(manager.snapshot()["recent"]) == 1 and SECRET not in str(manager.snapshot())


async def test_mixed_callback_batch_checks_shared_chat_sources_once(
    rigs: list[Rig], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = _make_async_rig(rigs, tmp_path)
    heart = rig.heartbeat
    manager = heart._subagent_manager
    assert manager is not None
    await rig.exchange("discard")
    ids = await clear_working_memory(heart, TARGET, before_id=None, hard=False)
    assert ids
    await rig.exchange("preserve")
    valid = max(row.id for row in rig.records("message"))
    calls = AsyncMock(wraps=heart._conversation.recall.invalid_chat_sources)
    monkeypatch.setattr(heart._conversation.recall, "invalid_chat_sources", calls)
    cursor = AsyncMock(return_value=17)
    monkeypatch.setattr(heart._conversation.recall._context, "working_revision", cursor)
    for sources in ({valid, *ids}, {valid}, {valid}):
        evidence = _DelegatedRecall(
            "local", None, [], (), (), working_revision=17, local_ids=sources
        )
        manager.spawn(SCOPE, None, TARGET, "task", _finished, sources=evidence)
        await asyncio.sleep(0)
    assert not calls.called and not cursor.called
    current = await current_task_results(
        tuple(heart._subagent_callbacks), heart._conversation.recall
    )
    assert [row.task_id for row in current] == ["sa-2", "sa-3"]
    calls.assert_awaited_once_with(set(), {valid, *ids})
    cursor.assert_awaited_once()
    await maybe_start_subagent_callback(heart)
    await heart.wait_for_thought()
    await heart.beat()
    [request] = [r for r in rig.organs.requests if SECRET in r.prompt]
    assert "sa-1" not in request.prompt and "sa-2" in request.prompt and "sa-3" in request.prompt


@pytest.mark.parametrize("autonomous,exhausted", [(True, True), (True, False), (False, True)])
async def test_callback_energy_purpose_reaches_planner_reply_and_further_delegation(
    rigs: list[Rig], tmp_path: Path, autonomous: bool, exhausted: bool
) -> None:
    first, second = asyncio.Event(), asyncio.Event()
    denied: list[OrganRequest] = []
    resumed = False

    class Entry(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if resumed and exhausted and request.purpose == CallPurpose.OPTIONAL:
                denied.append(request)
                raise EnergyDepletedError(request.organ_id, "synthetic")
            response = await super().call(request)
            if request.context["task"] == "subagent":
                await (second if resumed else first).wait()
                return OrganResponse(request.organ_id, SECRET)
            if request.context["task"] == "plan" and not request.tool_history:
                action = ToolCall("subagent", "delegate", {"task": "check"})
                return replace(
                    response, tool_calls=(action, *(response.tool_calls if resumed else (_STOP,)))
                )
            return response

    rig = _make_async_rig(rigs, tmp_path, organs=Entry(None))
    heart = rig.heartbeat
    manager = heart._subagent_manager
    assert manager is not None
    if autonomous:
        heart.attach_channel("web", rig.sent.append)
        await navigation_enter.enter(heart._navigation, _enter_entry(WEB_KEY))
        await heart.wait_for_thought()
        await heart.beat()
    else:
        await rig.exchange("user request")
    expected = CallPurpose.OPTIONAL if autonomous else CallPurpose.USER_REPLY
    [pending] = manager._tasks.values()
    first.set()
    await asyncio.wait_for(pending, timeout=2)
    assert {r.purpose for r in rig.organs.requests} == {expected}
    assert heart._subagent_callbacks[0].purpose == expected
    rig.organs.requests.clear()
    resumed = True
    await maybe_start_subagent_callback(heart)
    await heart.wait_for_thought()
    await heart.beat()
    if autonomous and exhausted:
        assert [r.organ_id for r in denied] == ["planner"]
        assert not rig.organs.requests and not manager._tasks and not rig.sent
        return
    assert not denied
    [pending] = manager._tasks.values()
    second.set()
    await asyncio.wait_for(pending, timeout=2)
    assert {r.purpose for r in rig.organs.requests} == {expected}
    assert {r.context["task"] for r in rig.organs.requests} == {"plan", "reply", "subagent"}
    assert heart._subagent_callbacks[0].purpose == expected


async def test_callback_group_separates_purposes_for_same_destination(
    rigs: list[Rig], tmp_path: Path
) -> None:
    rig = _make_async_rig(rigs, tmp_path)
    heart = rig.heartbeat
    manager = heart._subagent_manager
    assert manager is not None
    purposes = [CallPurpose.OPTIONAL, CallPurpose.USER_REPLY]
    first = manager.spawn(SCOPE, None, TARGET, "task", _finished)
    assert first.purpose == CallPurpose.OPTIONAL
    await asyncio.sleep(0)
    manager.spawn(SCOPE, None, TARGET, "task", _finished, purpose=CallPurpose.USER_REPLY)
    await asyncio.sleep(0)
    await maybe_start_subagent_callback(heart)
    assert len(heart._subagent_callbacks) == 1
    for remaining in (1, 0):
        await heart.wait_for_thought()
        await heart.beat()
        assert len(heart._subagent_callbacks) == remaining
        assert heart._navigation.pending_entry
        await heart.beat()
        await heart.wait_for_thought()
        assert is_reply_review(rig.organs.requests[-1])
        await heart.beat()
    plans = [r for r in rig.organs.requests if SECRET in r.prompt]
    assert [r.purpose for r in plans] == purposes
    assert not heart._subagent_callbacks
    assert "sa-2" not in plans[0].prompt and "sa-1" not in plans[1].prompt


async def test_async_capacity_rejection_matches_receipt_timing_and_activity(
    rigs: list[Rig], tmp_path: Path
) -> None:
    release = asyncio.Event()
    retry = False
    launched = 0
    receipts: list[str] = []

    class Capacity(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            nonlocal launched
            if request.context["task"] == "subagent":
                launched += 1
                await release.wait()
                return OrganResponse(request.organ_id, "done")
            if request.tool_history:
                receipts.extend(
                    json.loads(row.content)["status"] for row in request.tool_history[-1].results
                )
                calls = (_STOP,)
            else:
                first = ToolCall("subagent", "first", {"task": "check"})
                extra = ToolCall("subagent", "other", {"task": SECRET})
                calls = (extra,) if retry else (first, extra)
            return OrganResponse(request.organ_id, "", tool_calls=calls)

    rig = make_rig(
        rigs,
        tmp_path,
        None,
        organs=Capacity(None),
        config=HeartbeatConfig(
            planner_subagent_enabled=True,
            planner_subagent_async_enabled=True,
            planner_subagent_max_concurrent_per_session=1,
        ),
    )
    heart = rig.heartbeat
    manager = heart._subagent_manager
    assert manager is not None
    assert heart.submit(TARGET)
    await heart.beat()
    thought = heart._thought
    assert thought and thought.round_trace and thought.round_trace.timing
    trace = thought.round_trace
    await heart.wait_for_thought()
    await heart.beat()
    assert launched == 1 and manager.snapshot()["active_count"] == 1
    assert receipts == ["running", "rejected"]
    expected = ["completed", "rejected"]
    assert [
        a.status for a in trace.actions if a.action == "subagent" and a.status != "requested"
    ] == expected
    assert trace.timing
    assert [
        row["status"] for row in trace.timing.tools_snapshot() if row["action"] == "subagent"
    ] == expected

    def statuses() -> list[str]:
        return [
            r.metadata["status"]
            for r in sorted(rig.records(EVENT_TOOL_CALLED), key=lambda row: row.id)
            if r.metadata["tool"] == "subagent"
        ]

    assert statuses() == expected
    activity = [
        row["summary"]
        for row in heart.focus_memory_store.activities(50)
        if "subagent" in row["summary"]
    ]
    assert len(activity) == 2 and sum("已拒绝" in row for row in activity) == 1
    assert SECRET not in str(activity) + str(manager.snapshot())
    [pending] = manager._tasks.values()
    release.set()
    await asyncio.wait_for(pending, timeout=2)
    [callback] = heart._subagent_callbacks
    assert callback.task_id == "sa-1"
    heart._subagent_callbacks.clear()
    release.clear()
    retry = True
    await rig.exchange("retry")
    [pending] = manager._tasks.values()
    release.set()
    await asyncio.wait_for(pending, timeout=2)
    assert launched == 2 and receipts == ["running", "rejected", "running"]
    assert statuses() == [*expected, "completed"]
    [callback] = heart._subagent_callbacks
    assert callback.task_id == "sa-2"
