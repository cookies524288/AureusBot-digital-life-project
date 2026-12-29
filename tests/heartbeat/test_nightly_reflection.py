"""夜间沉淀的材料边界与工作记忆注入。"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest

from aureus.agenda import AgendaStore
from aureus.attention.working_memory import WorkingMemory
from aureus.body import Body, EnergyTier
from aureus.body.energy import EnergyReading
from aureus.common import AgendaConfig, BodyConfig, BudgetCalendar, DiaryConfig, HeartbeatConfig
from aureus.heartbeat import Heartbeat, OutgoingMessage
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.idle_memory import EPISODE_TASK
from aureus.heartbeat.nightly_reflection import reflect_at_night
from aureus.memory import DiaryBook, MemorySource, parse_delta
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_main_loop import make_identity, said
from tests.heartbeat.test_memory_summary import _EMPTY, Rig, _answer
from tests.planner_fixtures import plan_response
from tests.prompt_assertions import dialogue_text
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
    assert "自主反思" in context
    assert "读到一半，周五前继续。" in context
    memory.note_nightly_reflection("")
    assert "自主反思" not in await memory.describe_context(focus=())


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("episodes", [False, True])
@pytest.mark.parametrize(
    ("night_start", "overdraft", "revoked"),
    [(1, False, ""), (23, False, ""), (23, True, ""), (23, False, "some"), (23, False, "all")],
)
@pytest.mark.asyncio
async def test_consolidation_and_diary_remain_sources_across_midnight_and_restart(
    rig: Rig,
    night_start: int,
    overdraft: bool,
    revoked: str,
    episodes: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig.add("m1", "我现在住在晴桂巷。")
    rig.add("m2", "合成上下文。")
    first = rig.window()
    assert rig.index.commit_summary(
        first, parse_delta(_answer("晴桂巷", "我现在住在晴桂巷"), first), rig.source.check_window
    )
    rig.add("legacy3", "我住在松园街。", sender="201")
    rig.add("legacy4", "另一段已核查的合成资料。")
    second = rig.window()
    second_delta = parse_delta(
        _answer("松园街", "我住在松园街", message="legacy3", sender="201"), second
    )
    assert rig.index.commit_summary(second, second_delta, rig.source.check_window)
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
        timeline=rig.timeline,
    )
    requests: list[OrganRequest] = []
    reflection_text = "读到一半，周五前继续。"
    reply_text = "早上好，我在"
    episode_count = 2 if episodes else 0

    class ReplayOrgans:
        async def call(self, request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if request.context["task"] == "memory_consolidation":
                assert "晴桂巷" in request.prompt
                return OrganResponse("summarizer", _EMPTY)
            if request.context["task"] == "diary":
                return OrganResponse("summarizer", "读了一半。")
            if request.context["task"] == "conversation_episodes":
                assert episodes
                return OrganResponse("summarizer", '{"episodes":[{"paragraph_indices":[1]}]}')
            if request.context["task"] == "plan":
                return plan_response(request, {"reply": True, "intent": "回应早间问候"})
            if request.context["task"] == "reply":
                return OrganResponse("replyer", reply_text)
            assert request.context["task"] == "nightly_reflection"
            material = json.loads(request.prompt)
            assert "读了一半。" in material["日记"] and material["未竟日程"] == ["周五前读完。"]
            assert "这轮复查了" not in request.prompt
            if night_start == 23:
                assert all(place in request.prompt for place in ("晴桂巷", "松园街"))
                assert "我现在住在晴桂巷" not in request.prompt
                assert "提炼高层次抽象收获" in request.system_context
            else:
                assert len(material["翻到的旧事"]) == 4 + episode_count
            return OrganResponse("summarizer", reflection_text)

    def wake() -> tuple[Heartbeat, WorkingMemory]:
        config = HeartbeatConfig(split_reply_enabled=False)
        memory = WorkingMemory(timeline, config)
        stop = EmergencyStop(rig.path.with_suffix(".halt"), rig.clock)
        heartbeat = Heartbeat(
            clock=rig.clock,
            timeline=timeline,
            organs=ReplayOrgans(),
            identity=make_identity(),
            config=config,
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            memory=rig.index,
            memory_config=rig.runner.config.model_copy(
                update={"conversation_episodes_enabled": episodes}
            ),
            body=body,
            diary=DiaryTracker(timeline, calendar, book, diary_config, None, None, True),
            inbox_store=rig.inbox,
            timezone=UTC,
            calendar=calendar,
            agenda=agenda,
            working_memory=memory,
        )
        if night_start == 23 and not revoked:
            # D446 mute and language opt-out still allow admitted derived evidence.
            monkeypatch.setattr(heartbeat, "_session_enabled", lambda key: key != rig.key)
            monkeypatch.setattr(heartbeat, "_session_learning_enabled", lambda _: False)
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
        originals = {item.source.encode() for item in rig.index.recent_reflection_material()}
        assert len(originals) == 4
        # 发言人不同的两组资料会分开整理。收取最后一组的这一拍仍不算完整空闲拍。
        for _ in range(episode_count):
            assert heartbeat._thought and heartbeat._thought.task.get_name() == EPISODE_TASK
            await finish(heartbeat)
        assert heartbeat._thought is None
        await heartbeat.beat()
        await finish(heartbeat)
        diary_day = calendar.day_of(rig.clock.now())
        assert (diary_folder / f"{diary_day}.md").read_text(encoding="utf-8") == "读了一半。"
        [record] = timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION))
        assert record.metadata["day"] == diary_day.isoformat()
        assert {MemorySource.decode(value).table for value in record.metadata["source_ids"]} == {
            "summary_deltas",
            "summary_facts",
        }
        sources = set(record.metadata["source_ids"])
        assert len(sources) == 4 + episode_count
        with rig.index.read_connection() as conn:
            episode_sources = {
                MemorySource("aureus", "memory", "summary_deltas", (row[0],)).encode()
                for row in conn.execute("SELECT delta_id FROM memory_conversation_episodes")
            }
        assert len(episode_sources) == episode_count
        assert sources == originals | episode_sources
        assert record.visibility is VisibilityScope.PRIVATE
        assert record.content == reflection_text
        assert "自主反思" in await memory.describe_context(focus=())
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
            *(["conversation_episodes"] * episode_count),
            "nightly_reflection",
            "memory_consolidation",
        ]
        assert timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION)) == [record]
        if revoked:
            with closing(sqlite3.connect(rig.path)) as conn, conn:
                conn.execute("DELETE FROM inbox_messages WHERE message_id='m1'")
            if revoked == "all":
                heartbeat.set_inbox_route_filter(lambda _: False)
        await heartbeat.wait_for_thought()  # 夜间整理的尾批已可收取，首个白天拍可以接来信。
        morning = start.replace(hour=7) + timedelta(days=night_start == 23)
        rig.clock.advance(morning - rig.clock.now())
        incoming = said("早上好，你在吗？")
        sent: list[OutgoingMessage] = []
        if night_start == 23:
            heartbeat.attach_channel(incoming.channel, sent.append)
            heartbeat.update_available_organs(frozenset({"summarizer", "planner", "replyer"}))
            assert heartbeat.submit(incoming)
        await heartbeat.beat()
        assert (reflection_text in await memory.describe_context(focus=())) is (not revoked)
        summary = (await heartbeat.working_memory_summaries()).get("all", "")
        assert (reflection_text in summary) is (not revoked)
        assert (await heartbeat.pseudo_cli_memory_snapshot())["summary"] == summary
        assert timeline.query(TimelineQuery(event_type=EVENT_NIGHTLY_REFLECTION)) == [record]
        if night_start == 23:
            assert heartbeat.is_thinking
            await finish(heartbeat)
            [planner] = [request for request in requests if request.context["task"] == "plan"]
            [replyer] = [request for request in requests if request.context["task"] == "reply"]
            for request in (planner, replyer):
                prompt = dialogue_text(request)
                assert incoming.content in prompt
                assert prompt.count(record.content) == int(not revoked)
                assert record.content not in request.system_context
                if not revoked:
                    stamp = record.timestamp.isoformat(timespec="minutes")
                    assert f"[自主反思] [{stamp}] {record.content}" in prompt
            [message] = sent
            assert message.content == reply_text
            assert record.content not in {
                entry.content for entry in timeline.query(TimelineQuery(event_type="message"))
            }
    finally:
        await heartbeat.shut_down()
        agenda.close()
        ledger.close()


@pytest.mark.parametrize("rig", [True], indirect=True)
def test_reflection_material_has_closed_24_hour_window(rig: Rig) -> None:
    for number, (value, advance) in enumerate(
        (
            ("旧街", timedelta()),
            ("界街", timedelta(microseconds=1)),
            ("新街", timedelta(hours=24)),
        )
    ):
        rig.clock.advance(advance)
        message = f"src{number}"
        sender = str(200 + number)
        rig.add(message, f"我住在{value}。", sender=sender)
        rig.add(f"context{number}", "合成上下文。")
        window = rig.window()
        delta = parse_delta(
            _answer(value, f"我住在{value}", message=message, sender=sender), window
        )
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
    rig.index.summary_scope_allowed = rig.source.allows_scope
    material = rig.index.recent_reflection_material()
    assert len(material) == 4
    assert all("旧街" not in item.text for item in material)
    assert sum("界街" in item.text for item in material) == 2
    assert sum("新街" in item.text for item in material) == 2
    rig.clock.advance(timedelta(microseconds=1))
    assert all("新街" in item.text for item in rig.index.recent_reflection_material())
    assert rig.index.reflection_sources_current(tuple(item.source.encode() for item in material))
