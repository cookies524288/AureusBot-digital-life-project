"""四个心跳协作器的独立入口与门禁（D312）。"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.actions.web import WebReader
from aureus.body import Body, EnergyTier
from aureus.common import (
    AttentionDriftConfig,
    BodyConfig,
    BudgetCalendar,
    HeartbeatConfig,
    ManualClock,
)
from aureus.heartbeat import idle_coordinator, profile_memory_coordinator
from aureus.heartbeat.conversation_round import _InitiativeJob, _ReplyJob
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.exploration import ExplorationResult
from aureus.heartbeat.exploration_runner import ExplorationOutcome, ExplorationTracker
from aureus.heartbeat.idle_coordinator import IdleCoordinator
from aureus.heartbeat.nightly_coordinator import NightlyCoordinator
from aureus.heartbeat.nightly_reflection import REFLECTION_TASK
from aureus.heartbeat.proactive_coordinator import ProactiveCoordinator
from aureus.heartbeat.profile_memory_coordinator import ProfileMemoryCoordinator
from aureus.heartbeat.reply_strategy import choose_strategy
from aureus.memory import MemoryIndex
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(datetime(2026, 11, 24, 23, tzinfo=UTC))


def make_nightly_reflection(
    clock: ManualClock,
    tmp_path: Path,
    call: Callable[[OrganRequest], Awaitable[OrganResponse]],
) -> tuple[TimelineDatabase, NightlyCoordinator]:
    calendar = BudgetCalendar(UTC)
    path = tmp_path / "timeline.db"
    ledger = Ledger(path, clock, calendar=calendar)
    body = Body(
        BodyConfig(sleep_enabled=True, night_start_hour=22, night_end_hour=7),
        None,
        ledger,
        clock,
        calendar,
        timeline=TimelineDatabase(path, clock),
    )
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    nightly = NightlyCoordinator(
        clock=clock,
        timeline=timeline,
        body=body,
        calendar=calendar,
        memory_index=None,
        working_memory=None,
        agenda=None,
        diary=None,
        persona_growth=None,
        call=call,
        reflection_enabled=True,
    )
    return timeline, nightly


@pytest.mark.asyncio
async def test_nightly_reflection_uses_queued_material(clock: ManualClock, tmp_path: Path) -> None:
    call = AsyncMock(return_value=OrganResponse("summarizer", "明天继续阅读。"))
    timeline, nightly = make_nightly_reflection(clock, tmp_path, call)
    with closing(timeline):
        nightly.queue_reflection(recalled="读完了第一章")
        work = nightly.prepare_reflection(
            busy=False,
            strategy=choose_strategy(None, HeartbeatConfig()),
            halted=False,
            stopped=False,
            organs=frozenset({"summarizer"}),
        )
        assert work is not None
        await nightly.finish_reflection(await work)
        call_args = call.await_args
        assert call_args is not None
        request = call_args.args[0]
        assert request.context["task"] == REFLECTION_TASK
        assert "读完了第一章" in request.prompt
        records = await timeline.async_query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION))
        assert [(record.content, record.visibility) for record in records] == [
            ("明天继续阅读。", VisibilityScope.PRIVATE)
        ]


@pytest.mark.asyncio
async def test_cancelled_nightly_reflection_consumes_queued_work(
    clock: ManualClock, tmp_path: Path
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

    timeline, nightly = make_nightly_reflection(clock, tmp_path, call)
    with closing(timeline):
        prepare = partial(
            nightly.prepare_reflection,
            busy=False,
            strategy=choose_strategy(None, HeartbeatConfig()),
            halted=False,
            stopped=False,
            organs=frozenset({"summarizer"}),
        )
        query = TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION)
        nightly.queue_reflection(recalled="旧材料")
        work = prepare()
        assert work is not None
        task = asyncio.create_task(work)
        try:
            await asyncio.wait_for(first_entered.wait(), timeout=1)
            assert "旧材料" in requests[0].prompt
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=1)
        finally:
            if not task.done():
                task.cancel()
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=1)

        assert prepare() is None
        assert await timeline.async_query(query) == []

        nightly.queue_reflection(recalled="新材料")
        new_work = prepare()
        assert new_work is not None
        await nightly.finish_reflection(await asyncio.wait_for(new_work, timeout=1))
        assert len(requests) == 2
        assert "新材料" in requests[1].prompt
        assert "旧材料" not in requests[1].prompt
        records = await timeline.async_query(query)
        assert [(record.content, record.visibility) for record in records] == [
            ("新结果。", VisibilityScope.PRIVATE)
        ]


@pytest.mark.asyncio
async def test_proactive_decline_does_not_call_reply_organ() -> None:
    config = HeartbeatConfig()
    strategy = choose_strategy(None, config)
    job = _InitiativeJob(
        _ReplyJob(
            strategy=strategy,
            history=(),
            messages=(),
            user_name="用户",
            full_context="背景",
            replyer_context="",
            judge_context="",
            judge_history=(),
            base_strategy=strategy,
            person_id=None,
            viewer_is_user=True,
            build_contexts=lambda _a, _b, _c: ("", ""),
        ),
        reasons=("有到期的约定",),
        due_item_ids=(1,),
    )
    call = AsyncMock(return_value=OrganResponse("planner", '{"reach_out": false}'))
    finish_reply = AsyncMock()
    coordinator = ProactiveCoordinator(
        Mock(),
        config,
        UTC,
        AttentionDriftConfig(),
        call=call,
        finish_reply=finish_reply,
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
        started = idle.prepare_exploration(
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
            open_loop=None,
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

    async def refresh(call, preference, allowed) -> bool:
        assert preference is ModelPreference.PREFERRED
        assert allowed()
        await call(OrganRequest("summarizer", "合成事实", context={"task": "profile_refresh"}))
        return True

    monkeypatch.setattr(
        profile_memory_coordinator, "ProfileRefresh", Mock(return_value=Mock(run=refresh))
    )
    profiles = ProfileMemoryCoordinator(clock, Mock(spec=MemoryIndex), enabled=True)

    def prepare():
        return profiles.prepare(
            call, ModelPreference.PREFERRED, lambda: True, busy=False, has_organ=True
        )

    first = prepare()
    assert first is not None and await first
    clock.advance(timedelta(seconds=59))
    assert prepare() is None
    clock.advance(timedelta(seconds=1))
    next_work = prepare()
    assert next_work is not None and await next_work
    assert call.await_count == 2
