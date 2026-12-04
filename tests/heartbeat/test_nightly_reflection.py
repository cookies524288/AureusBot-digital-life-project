"""夜间沉淀的材料边界与工作记忆注入。"""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from aureus.agenda import AgendaStore
from aureus.attention.working_memory import WorkingMemory
from aureus.body import Body, EnergyTier
from aureus.body.energy import EnergyReading
from aureus.common import AgendaConfig, BodyConfig, BudgetCalendar, DiaryConfig, HeartbeatConfig
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.nightly_reflection import reflect_at_night
from aureus.memory import DiaryBook, parse_delta
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_main_loop import make_identity
from tests.heartbeat.test_memory_summary import _EMPTY, Rig, _answer
from tests.safety.test_gateway import Harness

pytest_plugins = ("tests.safety.test_gateway", "tests.heartbeat.test_memory_summary")


@pytest.mark.asyncio
async def test_nightly_reflection_contains_only_supplied_material() -> None:
    async def summarize(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "summarizer"
        assert json.loads(request.prompt) == {
            "日记": "把文章读了一半。",
            "翻到的旧事": ["此前答应继续读。"],
            "未竟日程": ["周五前读完。"],
        }
        assert "不要虚构梦境或线下活动" in request.system_context
        return OrganResponse("summarizer", "读到一半，周五前继续。")

    result = await reflect_at_night(
        date(2026, 12, 4), "把文章读了一半。", ["此前答应继续读。"], ["周五前读完。"], summarize
    )
    assert result.text == "读到一半，周五前继续。"


@pytest.mark.asyncio
async def test_nightly_reflection_appears_in_working_memory_without_new_messages(
    harness: Harness,
) -> None:
    memory = WorkingMemory(harness.timeline, HeartbeatConfig())
    memory.restore()
    memory.note_nightly_reflection("读到一半，周五前继续。")
    context = await memory.describe_context(focus=())
    assert "昨晚的整理所得" in context
    assert "读到一半，周五前继续。" in context
    memory.note_nightly_reflection("")
    assert "昨晚的整理所得" not in await memory.describe_context(focus=())


@pytest.mark.parametrize(("night_start", "overdraft"), [(1, False), (23, False), (23, True)])
@pytest.mark.asyncio
async def test_consolidation_feeds_one_reflection_per_night_and_first_morning_beat(
    rig: Rig, night_start: int, overdraft: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.add("m1", "我现在住在晴桂巷。")
    rig.add("m2", "合成上下文。")
    first = rig.window()
    assert rig.index.commit_summary(
        first, parse_delta(_answer("晴桂巷", "我现在住在晴桂巷"), first), rig.source.check_window
    )
    rig.add("m3", "这轮没有新事实。")
    rig.add("m4", "只聊了天气。")
    start = datetime(2026, 11, 24, night_start, tzinfo=UTC)
    rig.clock.advance(start - rig.clock.now())
    timeline = rig.timeline
    calendar = BudgetCalendar(UTC)
    diary_folder = rig.path.parent / "diary"
    diary_config = DiaryConfig(write_after_hour=(night_start + 1) % 24)
    book = DiaryBook(diary_folder)
    ledger = Ledger(rig.path, rig.clock, calendar=calendar)
    ledger.open()
    agenda = AgendaStore(rig.path, rig.clock, AgendaConfig())
    agenda.open()
    assert agenda.add(1, "周五前读完。", due_at=None, source_record_id=None, feedback_id=None)
    body = Body(
        BodyConfig(sleep_enabled=True, night_start_hour=night_start, night_end_hour=7),
        None,
        ledger,
        rig.clock,
        calendar,
    )
    requests: list[OrganRequest] = []

    class Summarizer:
        async def call(self, request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if request.context["task"] == "memory_consolidation":
                assert "晴桂巷" in request.prompt
                return OrganResponse("summarizer", _EMPTY)
            if request.context["task"] == "diary":
                return OrganResponse("summarizer", "读了一半。")
            assert request.context["task"] == "nightly_reflection"
            assert json.loads(request.prompt) == {
                "日记": "读了一半。",
                "翻到的旧事": ["这轮复查了 1 条旧摘要、1 项旧事实，确认了 0 项新增或更正的事实。"],
                "未竟日程": ["周五前读完。"],
            }
            return OrganResponse("summarizer", "读到一半，周五前继续。")

    def wake() -> tuple[Heartbeat, WorkingMemory]:
        config = HeartbeatConfig()
        memory = WorkingMemory(timeline, config)
        stop = EmergencyStop(rig.path.with_suffix(".halt"), rig.clock)
        heartbeat = Heartbeat(
            clock=rig.clock,
            timeline=timeline,
            organs=Summarizer(),
            identity=make_identity(),
            config=config,
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            memory=rig.index,
            memory_config=rig.runner.config,
            body=body,
            diary=DiaryTracker(timeline, calendar, book, diary_config, None, None, True),
            inbox_store=rig.inbox,
            timezone=UTC,
            calendar=calendar,
            agenda=agenda,
            working_memory=memory,
        )
        heartbeat.set_inbox_route_filter(lambda key: key == rig.key)
        heartbeat.update_available_organs(frozenset({"summarizer"}))
        heartbeat.wake_up()
        return heartbeat, memory

    async def finish(heartbeat: Heartbeat) -> None:
        await heartbeat.wait_for_thought()
        await heartbeat.beat()

    heartbeat, memory = wake()
    try:
        await heartbeat.beat()
        rig.clock.advance(timedelta(hours=1))
        await finish(heartbeat)
        if overdraft:
            monkeypatch.setattr(body, "read_energy", lambda: EnergyReading(EnergyTier.OVERDRAFT))
        await finish(heartbeat)
        if overdraft:
            assert [request.context["task"] for request in requests] == [
                "memory_consolidation",
                "diary",
            ]
            assert not timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION))
            return
        await finish(heartbeat)
        diary_day = calendar.day_of(rig.clock.now())
        assert (diary_folder / f"{diary_day}.md").read_text(encoding="utf-8") == "读了一半。"
        [record] = timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION))
        assert record.metadata == {"day": "2026-11-24"}
        assert record.visibility is VisibilityScope.PRIVATE
        assert record.content == "读到一半，周五前继续。"
        assert "昨晚的整理所得" not in await memory.describe_context(focus=())
        await heartbeat.shut_down()
        if night_start == 23:
            rig.clock.advance(timedelta(hours=2))
        heartbeat, memory = wake()
        rig.add("m5", "同夜又整理了一批。")
        rig.add("m6", "没有新事实。")
        await heartbeat.beat()
        await finish(heartbeat)
        await finish(heartbeat)
        assert [request.context["task"] for request in requests] == [
            "memory_consolidation",
            "diary",
            "nightly_reflection",
            "memory_consolidation",
        ]
        assert timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION)) == [record]
        morning = start.replace(hour=7) + timedelta(days=night_start == 23)
        rig.clock.advance(morning - rig.clock.now())
        await heartbeat.beat()
        assert "读到一半，周五前继续。" in await memory.describe_context(focus=())
    finally:
        await heartbeat.shut_down()
        agenda.close()
        ledger.close()
