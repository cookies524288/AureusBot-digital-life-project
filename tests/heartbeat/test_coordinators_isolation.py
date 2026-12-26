"""四个心跳协作器的独立入口与门禁（D312）。"""

import asyncio
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.actions.web import WebReader
from aureus.body import EnergyTier
from aureus.common import (
    AttentionDriftConfig,
    HeartbeatConfig,
    ManualClock,
)
from aureus.heartbeat import idle_coordinator, profile_memory_coordinator
from aureus.heartbeat.conversation_round import _InitiativeJob, _ReplyJob
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.exploration import ExplorationResult
from aureus.heartbeat.exploration_runner import ExplorationOutcome, ExplorationTracker
from aureus.heartbeat.idle_coordinator import IdleCoordinator
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.proactive_coordinator import InitiativeReplyDeps, ProactiveCoordinator
from aureus.heartbeat.profile_memory_coordinator import ProfileMemoryCoordinator
from aureus.heartbeat.reply_strategy import choose_strategy
from aureus.memory import MemoryIndex
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.organs.context_window import ContextAllowance
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(datetime(2026, 11, 24, 23, tzinfo=UTC))


@pytest.mark.asyncio
async def test_reflection_reads_verified_material(env: MemoryEnv) -> None:
    heart = env.build()
    heart.update_available_organs(frozenset({"summarizer"}))
    env.clock.advance(timedelta(minutes=1))
    env.timeline.append("diary_written", "读完了第一章", ActorType.ME)
    await heart._reflection.maybe_start()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    [request] = env.organs.requests
    assert request.context["task"] == REFLECTION_TASK
    assert "读完了第一章" in request.prompt
    [record] = env.records(EVENT_NIGHTLY_REFLECTION)
    assert record.visibility is VisibilityScope.PRIVATE and record.content == "记得。"


@pytest.mark.asyncio
async def test_cancelled_reflection_consumes_only_used_material(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_entered = asyncio.Event()
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if len(requests) == 1:
            first_entered.set()
            await asyncio.Event().wait()
            raise AssertionError("首次反思应被取消")
        return OrganResponse("summarizer", "新结果。")

    monkeypatch.setattr(env.organs, "call", call)
    heart = env.build()
    heart.update_available_organs(frozenset({"summarizer"}))
    env.clock.advance(timedelta(minutes=1))
    env.timeline.append("diary_written", "旧材料", ActorType.ME)
    await heart._reflection.maybe_start()
    await asyncio.wait_for(first_entered.wait(), timeout=2)
    assert "旧材料" in requests[0].prompt
    assert heart._thought is not None
    heart._thought.task.cancel()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    assert not env.records(EVENT_NIGHTLY_REFLECTION)
    assert len(env.records("reflection_attempt")) == 1
    env.timeline.append("diary_written", "新材料", ActorType.ME)
    await heart._reflection.maybe_start()
    assert not heart.is_thinking
    env.clock.advance(timedelta(hours=4))
    await heart._reflection.maybe_start()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    assert len(requests) == 2
    assert "新材料" in requests[1].prompt and "旧材料" not in requests[1].prompt
    [record] = env.records(EVENT_NIGHTLY_REFLECTION)
    assert record.content == "新结果。"


def _initiative_job(config: HeartbeatConfig, working_context: str = "") -> _InitiativeJob:
    strategy = choose_strategy(None, config)
    return _InitiativeJob(
        _ReplyJob(
            strategy=strategy,
            history=(),
            messages=(),
            user_name="用户",
            full_context="背景",
            working_context=working_context,
            replyer_context="",
            base_strategy=strategy,
            person_id=None,
            viewer_is_user=True,
            build_contexts=lambda _a, _b, _c: ("", ""),
        ),
        reasons=("有到期的约定",),
        due_item_ids=(1,),
    )


@pytest.mark.asyncio
async def test_proactive_plan_uses_refreshed_route_limits(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = AsyncMock(return_value=OrganResponse("planner", '{"reach_out": false}'))
    monkeypatch.setattr(env.organs, "call", call)
    config = HeartbeatConfig(planner_context_max_tokens=0)
    heart = env.build(heartbeat=config)
    job = _initiative_job(config, "星图" * 1500)
    for limits, visible in [
        ({}, True),
        ({"planner": ContextAllowance(1000, 1000)}, False),
        ({"planner": ContextAllowance(12000, 12000)}, True),
    ]:
        heart.update_available_organs(frozenset({"planner"}), context_allowances=limits)
        result = await heart._proactive.run(job)
        assert result.declined
        call.assert_awaited_once()
        assert call.await_args is not None
        request = call.await_args.args[0]
        assert "有到期的约定" in request.prompt
        assert ("星图" in request.prompt) == visible
        call.reset_mock()


@pytest.mark.asyncio
async def test_proactive_decline_does_not_call_reply_organ() -> None:
    config = HeartbeatConfig()
    job = _initiative_job(config)
    call = AsyncMock(return_value=OrganResponse("planner", '{"reach_out": false}'))
    finish_reply = AsyncMock()
    coordinator = ProactiveCoordinator(
        Mock(),
        config,
        UTC,
        AttentionDriftConfig(),
        reply=InitiativeReplyDeps(
            call=call,
            reply_instructions=Mock(),
            finish_reply=finish_reply,
            memory_current=AsyncMock(return_value=True),
        ),
        people=None,
        agenda=None,
        ledger=None,
        affinity=None,
        cortisol=None,
    )
    outcome = await coordinator.run(job)
    assert outcome.declined
    call.assert_awaited_once()
    call_args = call.await_args
    assert call_args is not None
    request = call_args.args[0]
    assert request.context["task"] == "initiative_plan"
    assert "有到期的约定" in request.prompt
    finish_reply.assert_not_awaited()


@pytest.mark.asyncio
async def test_idle_uses_the_injected_time_and_readonly_explorer(
    clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeline = TimelineDatabase(tmp_path / "timeline.db", clock)
    timeline.open()
    call = AsyncMock()
    permissions = PermissionChecker(EmergencyStop(tmp_path / "stop.json", clock))
    explore = AsyncMock(return_value=ExplorationOutcome(ExplorationResult.NO_RESULTS))
    monkeypatch.setattr(idle_coordinator.exploration_runner, "explore", explore)
    tracker = Mock(spec=ExplorationTracker)
    tracker.config = Mock()
    tracker.search = Mock()
    tracker.reader = Mock(spec=WebReader)
    with closing(timeline):
        tracker.prepare.return_value = timeline.append(
            "exploration_started", "探索", ActorType.ME, metadata={"query": "合成兴趣"}
        )
        idle = IdleCoordinator(clock, call, permissions)
        started = await idle.prepare_exploration(
            tracker,
            tier=EnergyTier.NORMAL,
            night=False,
            halted=False,
            busy=False,
            cautious=False,
        )
        assert started is not None
        record, work = started
        assert record.metadata["query"] == "合成兴趣"
        assert (await work).outcome is ExplorationResult.NO_RESULTS
        tracker.prepare.assert_called_once_with(
            clock.now(),
            tier=EnergyTier.NORMAL,
            night=False,
            halted=False,
            busy=False,
            cautious=False,
            thought=None,
            admit_curiosity=None,
            topic=None,
        )
        explore.assert_awaited_once_with(
            tracker.config, tracker.search, tracker.reader, call, permissions, "合成兴趣"
        )


@pytest.mark.asyncio
async def test_profile_refresh_uses_manual_clock_interval(
    clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    call = AsyncMock(return_value=OrganResponse("summarizer", '{"summary":"合成画像"}'))

    async def refresh(call, preference, allowed, *, prepared) -> bool:
        assert preference is ModelPreference.PREFERRED
        assert prepared == "verified"
        assert allowed()
        await call(OrganRequest("summarizer", "合成事实", context={"task": "profile_refresh"}))
        return True

    monkeypatch.setattr(
        profile_memory_coordinator,
        "ProfileRefresh",
        Mock(return_value=Mock(run=refresh, prepare=AsyncMock(return_value="verified"))),
    )
    profiles = ProfileMemoryCoordinator(clock, Mock(spec=MemoryIndex), enabled=True)

    def prepare():
        return profiles.prepare(
            call, ModelPreference.PREFERRED, lambda: True, busy=False, has_organ=True
        )

    first = await prepare()
    assert first is not None and await first
    clock.advance(timedelta(seconds=59))
    assert await prepare() is None
    clock.advance(timedelta(seconds=1))
    next_work = await prepare()
    assert next_work is not None and await next_work
    assert call.await_count == 2
