"""后台子代理的作用域和心跳收尾。"""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.social_observer import social_scope
from aureus.heartbeat.subagent_callbacks import maybe_start_subagent_callback
from aureus.heartbeat.subagent_manager import SubagentManager
from aureus.heartbeat.subagent_tools import SubagentToolResult
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_judging_flow import CHANNEL, NOW, Rig, ScriptedOrgans, make_rig
from tests.heartbeat.test_judging_flow import made as rigs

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


@pytest.mark.parametrize("shutdown", [False, True])
async def test_halt_and_shutdown_clear_callbacks_and_cancel_work(
    rigs: list[Rig],
    tmp_path: Path,
    shutdown: bool,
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
    if shutdown:
        await heartbeat.shut_down("测试关闭")
    else:
        assert heartbeat.halt("测试急停")
        await heartbeat.beat()
    assert not heartbeat._subagent_callbacks
    assert released.is_set()
    assert manager.status(SCOPE, task.task_id)[0].status == "cancelled"
