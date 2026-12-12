"""四个心跳协作器的独立入口与门禁（D312）。"""

from contextlib import closing
from datetime import UTC, datetime, timedelta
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


@pytest.mark.asyncio
async def test_nightly_reflection_uses_queued_material(clock: ManualClock, tmp_path: Path) -> None:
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
    call = AsyncMock(return_value=OrganResponse("summarizer", "明天继续阅读。"))
    with closing(timeline):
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
