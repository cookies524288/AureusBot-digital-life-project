"""日程接进心跳的测试（路线图 2.7 验收，D74）。

规划器答应了事 → 记下、留痕、写反馈预期；到期 → 提醒一次、下次上下文写明；
做完 → 成功；做不了且有原因 → 失败；过了宽限 → 过期失败；不回复就不记；开关关掉不记。
"""

import asyncio
import json
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from aureus.agenda import AgendaItem, AgendaStore, ItemStatus
from aureus.agenda.interests import InterestStore
from aureus.body import Body
from aureus.common import (
    AgendaConfig,
    BodyConfig,
    FeedbackConfig,
    HeartbeatConfig,
    InterestsConfig,
    ManualClock,
)
from aureus.common.sqlite import write_transaction
from aureus.feedback import COMMITMENT_KEPT, FeedbackRecord, FeedbackStore, Outcome
from aureus.heartbeat import Heartbeat, Perception, TrustLevel, thought_slot
from aureus.heartbeat.conversation import _Heard, _ThoughtOutcome
from aureus.heartbeat.events import (
    EVENT_AGENDA_ADDED,
    EVENT_AGENDA_CLOSED,
    EVENT_INTEREST_CHANGED,
    EVENT_RECALL_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.perception import MessageRoute, QQChatAction
from aureus.heartbeat.planning import Commitment, InterestAction, InterestChange, Plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.identity import Identity
from aureus.organs import OrganResponse
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from tests.heartbeat.test_hormones_behavior import PlanOrgans
from tests.heartbeat.test_judging_flow import CALENDAR, CHANNEL, MONTHLY_LIMIT, NOW, Rig

pytestmark = pytest.mark.asyncio

# NOW 是 UTC 12:00；时区用 UTC，所以「当地时间」就是 UTC。
DUE_TEXT = "2026-11-17 14:00"


def _plan(**extra: object) -> str:
    data: dict[str, object] = {"reply": True, "intent": "回应", "length": "短", "reason": "要回"}
    data.update(extra)
    return json.dumps(data, ensure_ascii=False)


COMMIT = _plan(commit={"what": "下午两点提醒他开会", "due": DUE_TEXT})
DECLINE_WITH_COMMIT = json.dumps(
    {"reply": False, "intent": "", "reason": "不用回", "commit": {"what": "不该记", "due": None}},
    ensure_ascii=False,
)


# 测试里打开、最后要关上的几种存储。
Store = Ledger | TimelineDatabase | PeopleDirectory | FeedbackStore | AgendaStore | InterestStore


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.clock = ManualClock(NOW)
        self.closers: list[Store] = []

    def build(
        self, plans: list[str], *, agenda_enabled: bool = True
    ) -> tuple[Rig, AgendaStore | None, FeedbackStore]:
        db_path = self.tmp_path / "aureus.db"
        ledger = Ledger(db_path, self.clock, calendar=CALENDAR)
        timeline = TimelineDatabase(db_path, self.clock)
        people = PeopleDirectory(db_path, self.clock)
        feedback = FeedbackStore(db_path, FeedbackConfig(), self.clock)
        opened: list[Store] = [ledger, timeline, people, feedback]
        agenda = None
        if agenda_enabled:
            agenda = AgendaStore(db_path, self.clock, AgendaConfig())
            opened.append(agenda)
        for item in opened:
            item.open()
            self.closers.append(item)
        people.ensure_user("阿明", [(CHANNEL, "local")])
        stop = EmergencyStop(self.tmp_path / "halt.json", self.clock)
        organs = PlanOrgans(None, plans)  # 没配判断器官：不判断
        self.organs = organs
        beating = Heartbeat(
            clock=self.clock,
            timeline=timeline,
            organs=organs,
            identity=Identity.model_validate(
                {
                    "facts": {"name": "小绿", "birthday": "2008-01-01"},
                    "user": {"name": "阿明"},
                    "persona": {"immutable": "温和。"},
                }
            ),
            config=HeartbeatConfig(),
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            timezone=UTC,
            body=Body(BodyConfig(), MONTHLY_LIMIT, ledger, self.clock, CALENDAR, timeline=timeline),
            people=people,
            feedback=feedback,
            agenda=agenda,
        )
        rig = Rig(ledger, timeline, organs, beating)
        beating.attach_channel(CHANNEL, rig.sent.append)
        beating.wake_up()
        return rig, agenda, feedback

    def close(self) -> None:
        for item in reversed(self.closers):
            item.close()


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    environment = Env(tmp_path)
    yield environment
    environment.close()


def _agenda_contexts(rig: Rig) -> tuple[str, str]:
    planner = next(r for r in reversed(rig.organs.requests) if r.organ_id == "planner")
    replyer = next(r for r in reversed(rig.organs.requests) if r.organ_id == "replyer")
    # D500 places ongoing activity before the Replyer's current task.
    assert "【日程】" not in replyer.prompt
    return planner.prompt, "\n".join(
        text for role, text in replyer.preceding_messages if role == "user"
    )


def _reply_tool_properties(rig: Rig) -> set[str]:
    """规划器 reply 工具声明的参数名；commit 只在日程开启时才出现。"""
    request = next(r for r in rig.organs.requests if r.organ_id == "planner")
    [reply] = [tool for tool in request.tools if tool.name == "reply"]
    return set(reply.parameters["properties"])


def assert_transition(rig: Rig, item: AgendaItem, state: str) -> None:
    [record] = rig.records(EVENT_AGENDA_ADDED if state == "added" else EVENT_AGENDA_CLOSED)
    projection = record.metadata["action_memory"]
    assert projection["action"] == f"agenda_{state}" and projection["target"] == str(item.id)
    assert projection["status"] == "confirmed" and item.content in projection["text"]
    assert "那时候我在关机维护" not in str(projection)
    assert (record.metadata.get("lived_episode") == 1) == (state == "done")
    selected = rig.heartbeat.focus_memory_store.items()
    assert (
        sum(row["source_kind"] == "timeline" and row["record_id"] == record.id for row in selected)
        == 1
    )


async def test_a_promise_is_recorded_with_feedback_expectation(env: Env) -> None:
    rig, agenda, feedback = env.build([COMMIT])
    assert agenda is not None
    await rig.exchange("下午两点有个会，到时候提醒我")

    assert "commit" in _reply_tool_properties(rig)  # 规划器知道可以提出答应的事
    [item] = agenda.open_items()
    assert item.content == "下午两点提醒他开会"
    assert item.due_at == NOW + timedelta(hours=2)
    [added] = rig.records("agenda_added")
    assert added.metadata["item_id"] == item.id
    assert_transition(rig, item, "added")
    assert item.feedback_id is not None
    expectation = feedback.get(item.feedback_id)
    assert expectation is not None and expectation.category == COMMITMENT_KEPT
    assert expectation.expected == 0.5  # 还没有历史，用先验
    assert item.source_record_id == rig.records("message")[-1].id  # 来源是它说出口的那句


@pytest.mark.parametrize("mode", ["full", "insert_error"])
async def test_rejected_agenda_does_not_leave_a_commitment_prediction(
    env: Env, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, agenda, feedback = env.build([COMMIT])
    assert agenda is not None
    if mode == "full":
        for index in range(agenda.config.max_open_per_person):
            assert agenda.add(
                1, f"item {index}", due_at=None, source_record_id=None, feedback_id=None
            )
    else:
        with write_transaction(env.tmp_path / "aureus.db", operation="test.failure") as db:
            db.execute("""
                CREATE TRIGGER reject_commitment BEFORE INSERT ON agenda_items
                WHEN EXISTS (SELECT 1 FROM feedback_records WHERE id=NEW.feedback_id)
                BEGIN SELECT RAISE(ABORT, 'synthetic agenda failure'); END
            """)
    inserted: list[int] = []
    record = feedback.record_expectation

    def observe(*args: Any, **kwargs: Any) -> int:
        identifier = record(*args, **kwargs)
        inserted.append(identifier)
        return identifier

    monkeypatch.setattr(feedback, "record_expectation", observe)
    await rig.exchange("please remind me")
    source = rig.records("message")[-1]
    assert not rig.records("agenda_added")
    assert feedback.find_by_source(COMMITMENT_KEPT, source.id) is None
    assert len(inserted) == int(mode == "insert_error")
    assert all(feedback.get(identifier) is None for identifier in inserted)
    assert len(agenda.open_items()) == (agenda.config.max_open_per_person if mode == "full" else 0)


async def test_agenda_resolution_preserves_close_audit_feedback_order(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, agenda, feedback = env.build([])
    assert agenda is not None
    feedback_id = feedback.record_expectation(COMMITMENT_KEPT, 0.5)
    item = agenda.add(1, "合成待办", due_at=None, source_record_id=None, feedback_id=feedback_id)
    assert item is not None
    writes: list[str] = []
    finish_item = agenda.finish
    async_append = rig.timeline.async_append
    record_outcome = feedback.record_outcome

    def finish_agenda(item_id: int, status: ItemStatus, reason: str = "") -> AgendaItem | None:
        writes.append("agenda")
        return finish_item(item_id, status, reason)

    async def append_event(*args: Any, **kwargs: Any) -> TimelineRecord:
        event_type = kwargs.get("event_type", args[0] if args else None)
        if event_type == EVENT_AGENDA_CLOSED:
            writes.append("agenda_closed")
        return await async_append(*args, **kwargs)

    def record_result(record_id: int, outcome: Outcome) -> FeedbackRecord:
        writes.append("feedback_result")
        return record_outcome(record_id, outcome)

    monkeypatch.setattr(agenda, "finish", finish_agenda)
    monkeypatch.setattr(rig.timeline, "async_append", append_event)
    monkeypatch.setattr(feedback, "record_outcome", record_result)
    plan = _plan(resolve=[{"id": item.id, "result": "done", "reason": "已完成"}])
    organs = env.organs
    organs.plans = [plan]
    await rig.exchange("已经处理好了")

    assert writes == ["agenda", "agenda_closed", "feedback_result"]
    finished = agenda.get(item.id)
    outcome = feedback.get(feedback_id)
    assert finished is not None and finished.status is ItemStatus.DONE
    assert outcome is not None and outcome.outcome is Outcome.SUCCESS


@pytest.mark.parametrize("kind", ["text", "sticker", "action"])
async def test_platform_receipt_serializes_reply_side_effects(
    env: Env, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, agenda, feedback = env.build([])
    assert agenda is not None
    interests = InterestStore(env.tmp_path / "aureus.db", env.clock, InterestsConfig(enabled=True))
    interests.open()
    env.closers.append(interests)
    heartbeat = rig.heartbeat
    heartbeat._interests = interests
    heartbeat.attach_channel("qq", rig.sent.append)
    target = Perception(
        "qq",
        "6101",
        "合成来信",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute("1000", "private", "6101", "7101"),
    )
    source = rig.timeline.append(
        "message",
        target.content,
        ActorType.USER,
        visibility=target.visibility,
        metadata={"person_id": 1},
    )
    plan = Plan(
        True,
        "回应",
        None,
        "测试",
        commit=Commitment("合成约定", None),
        interest=InterestChange(InterestAction.ADD, "天文", None, "聊天里谈到"),
    )
    writes: list[str] = []
    if kind == "text":
        record_expectation = feedback.record_expectation
        agenda_add = agenda.add
        interest_add = interests.add
        timeline_append = rig.timeline.append
        timeline_async_append = rig.timeline.async_append

        def record_expected(
            category: str,
            expected: float | None,
            source_id: int | None = None,
            *,
            connection: sqlite3.Connection | None = None,
        ) -> int:
            assert connection is not None and connection.in_transaction
            writes.append("expectation")
            return record_expectation(category, expected, source_id, connection=connection)

        def add_agenda(
            person_id: int,
            content: str,
            *,
            due_at: datetime | None,
            source_record_id: int | None,
            feedback_id: int | Callable[[sqlite3.Connection], int | None] | None,
        ) -> AgendaItem | None:
            added = agenda_add(
                person_id,
                content,
                due_at=due_at,
                source_record_id=source_record_id,
                feedback_id=feedback_id,
            )
            writes.append("agenda")
            return added

        def add_interest(text: str, origin: str, source_record_id: int | None = None) -> Any:
            writes.append("interest")
            return interest_add(text, origin, source_record_id)

        def append(*args: Any, **kwargs: Any) -> TimelineRecord:
            event_type = kwargs.get("event_type", args[0] if args else None)
            if event_type in {EVENT_AGENDA_ADDED, EVENT_INTEREST_CHANGED}:
                writes.append(str(event_type))
            return timeline_append(*args, **kwargs)

        async def async_append(*args: Any, **kwargs: Any) -> TimelineRecord:
            event_type = kwargs.get("event_type", args[0] if args else None)
            if event_type in {
                EVENT_REPLY_DELIVERED,
                EVENT_RECALL_REPLY_DELIVERED,
                EVENT_AGENDA_ADDED,
                EVENT_INTEREST_CHANGED,
            }:
                writes.append(str(event_type))
            return await timeline_async_append(*args, **kwargs)

        monkeypatch.setattr(feedback, "record_expectation", record_expected)
        monkeypatch.setattr(agenda, "add", add_agenda)
        monkeypatch.setattr(interests, "add", add_interest)
        monkeypatch.setattr(rig.timeline, "append", append)
        monkeypatch.setattr(rig.timeline, "async_append", async_append)

    async def make_outcome() -> _ThoughtOutcome:
        return _ThoughtOutcome(
            response=OrganResponse("replyer", "合成回复") if kind == "text" else None,
            plan=plan,
            reply_segments=("合成回复",) if kind == "text" else (),
            recall_feedback_refs=("memory:1",),
            emoji=EmojiReplyPart("synthetic") if kind == "sticker" else None,
            qq_action=QQChatAction("poke", target_id="6101") if kind == "action" else None,
        )

    thought_slot.start(
        heartbeat,
        make_outcome(),
        name="aureus-reply",
        strategy=heartbeat._current_strategy(),
        replying_to=[_Heard(target, source, True)],
    )
    await heartbeat.wait_for_thought()
    await heartbeat.beat()
    [sent] = rig.sent
    assert not agenda.open_items() and not interests.active()
    assert not rig.records(EVENT_REPLY_DELIVERED)

    env.clock.advance(timedelta(seconds=1))
    assert sent.confirm_platform_delivery is not None
    sent.confirm_platform_delivery("8101")
    sent.confirm_platform_delivery("8101")
    await heartbeat.flush_channel_records()
    events = [
        record.event_type
        for record in rig.timeline.query(TimelineQuery(limit=100))
        if record.event_type
        in {
            EVENT_REPLY_DELIVERED,
            EVENT_AGENDA_ADDED,
            EVENT_INTEREST_CHANGED,
            EVENT_RECALL_REPLY_DELIVERED,
        }
    ]
    if kind != "text":
        assert events == [EVENT_REPLY_DELIVERED]
        assert not agenda.open_items() and not interests.active()
        return
    assert events == [
        EVENT_REPLY_DELIVERED,
        EVENT_AGENDA_ADDED,
        EVENT_INTEREST_CHANGED,
        EVENT_RECALL_REPLY_DELIVERED,
    ]
    assert writes == [
        EVENT_REPLY_DELIVERED,
        "expectation",
        "agenda",
        EVENT_AGENDA_ADDED,
        "interest",
        EVENT_INTEREST_CHANGED,
        EVENT_RECALL_REPLY_DELIVERED,
    ]
    [item] = agenda.open_items()
    [interest] = interests.active()
    assert interest.text == "天文"
    assert item.feedback_id is not None
    expectation = feedback.get(item.feedback_id)
    assert expectation is not None and expectation.source_id == sent.timeline_id
    assert item.source_record_id == sent.timeline_id


@pytest.mark.parametrize("stop_before_receipt", [False, True])
async def test_receipt_tail_respects_shutdown_boundary(
    env: Env, monkeypatch: pytest.MonkeyPatch, stop_before_receipt: bool
) -> None:
    rig, agenda, _ = env.build([])
    assert agenda is not None
    heartbeat = rig.heartbeat
    interests = InterestStore(env.tmp_path / "aureus.db", env.clock, InterestsConfig(enabled=True))
    interests.open()
    env.closers.append(interests)
    heartbeat._interests = interests
    target = Perception(
        "qq",
        "synthetic",
        "合成来信",
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute("1000", "private", "synthetic", "synthetic"),
    )
    source = rig.timeline.append(
        "message",
        target.content,
        ActorType.USER,
        visibility=target.visibility,
        metadata={"person_id": 1},
    )
    plan = Plan(
        True,
        "回应",
        None,
        "测试",
        commit=Commitment("合成约定", None),
        interest=InterestChange(InterestAction.ADD, "天文", None, "合成原因"),
    )

    async def make_outcome() -> _ThoughtOutcome:
        return _ThoughtOutcome(
            response=OrganResponse("replyer", "合成回复"),
            plan=plan,
            reply_segments=("合成回复",),
            recall_feedback_refs=("memory:synthetic",),
        )

    thought_slot.start(
        heartbeat,
        make_outcome(),
        name="aureus-reply",
        strategy=heartbeat._current_strategy(),
        replying_to=[_Heard(target, source, True)],
    )
    await heartbeat.wait_for_thought()
    heartbeat.attach_channel("qq", rig.sent.append)
    original_add = agenda.add
    started = Event()
    release = Event()

    def blocked_add(*args: Any, **kwargs: Any) -> AgendaItem | None:
        started.set()
        assert release.wait(timeout=5), "回执收尾屏障未释放"
        return original_add(*args, **kwargs)

    monkeypatch.setattr(agenda, "add", blocked_add)
    await heartbeat.beat()
    [sent] = rig.sent
    assert sent.confirm_platform_delivery is not None
    if stop_before_receipt:
        heartbeat.request_stop()
    sent.confirm_platform_delivery("synthetic-ack")
    if stop_before_receipt:
        await heartbeat.shut_down()
        [delivered] = rig.records(EVENT_REPLY_DELIVERED)
        assert delivered.metadata["message_id"] == "synthetic-ack"
        assert not started.is_set() and not agenda.open_items() and not interests.active()
        return

    flushing = asyncio.create_task(heartbeat.flush_channel_records())
    try:
        assert await asyncio.to_thread(started.wait, 5), "未进入日程写入"
        heartbeat.request_stop()
        flushing.cancel()
        await asyncio.sleep(0)
        flushing.cancel()
        assert not flushing.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await flushing

    assert [item.content for item in agenda.open_items()] == ["合成约定"]
    assert [item.text for item in interests.active()] == ["天文"]
    events = [record.event_type for record in rig.timeline.query(TimelineQuery(limit=100))]
    assert events.index(EVENT_AGENDA_ADDED) < events.index(EVENT_INTEREST_CHANGED)
    assert events.index(EVENT_INTEREST_CHANGED) < events.index(EVENT_RECALL_REPLY_DELIVERED)


async def test_due_item_is_noticed_once_and_shows_up_next_time(env: Env) -> None:
    rig, agenda, _ = env.build([COMMIT])
    assert agenda is not None
    await rig.exchange("到时候提醒我")
    env.clock.advance(timedelta(hours=3))
    await rig.heartbeat.beat()
    await rig.heartbeat.beat()
    [due] = rig.records("agenda_due")
    assert "到期" in due.content
    assert "已到期 1 条" in rig.heartbeat.describe_state()

    await rig.exchange("在吗")
    for context in _agenda_contexts(rig):
        assert context.count("【日程】") == 1
        assert "下午两点提醒他开会" in context.split("【日程】")[1] and "已经到期" in context


async def test_due_check_keeps_event_loop_responsive_during_slow_write(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, agenda, _ = env.build([])
    assert agenda is not None
    item = agenda.add(
        1,
        "提醒开会",
        due_at=env.clock.now() + timedelta(hours=1),
        source_record_id=None,
        feedback_id=None,
    )
    assert item is not None
    env.clock.advance(timedelta(hours=2))

    loop = asyncio.get_running_loop()
    acquired = asyncio.Event()
    checking = asyncio.Event()
    holding = Event()
    release = Event()
    mark_due = agenda.mark_due_noticed

    def hold_write_gate() -> None:
        with write_transaction(env.tmp_path / "aureus.db", operation="test.agenda_gate"):
            holding.set()
            loop.call_soon_threadsafe(acquired.set)
            release.wait(timeout=5)
            holding.clear()

    def mark_due_noticed(item_id: int) -> None:
        loop.call_soon_threadsafe(checking.set)
        mark_due(item_id)

    monkeypatch.setattr(agenda, "mark_due_noticed", mark_due_noticed)
    holder = asyncio.create_task(asyncio.to_thread(hold_write_gate))
    try:
        await asyncio.wait_for(acquired.wait(), timeout=5)
        beat = asyncio.create_task(rig.heartbeat.beat())
        try:
            await asyncio.wait_for(checking.wait(), timeout=5)
            assert holding.is_set()
            assert not beat.done()
        finally:
            release.set()
            await beat
    finally:
        release.set()
        await holder

    await rig.heartbeat.beat()
    [due] = rig.records("agenda_due")
    assert due.metadata["item_id"] == item.id


async def test_done_counts_as_success(env: Env) -> None:
    rig, agenda, feedback = env.build([COMMIT])
    assert agenda is not None
    await rig.exchange("到时候提醒我")
    [item] = agenda.open_items()
    env.organs.plans.append(_plan(resolve=[{"id": item.id, "result": "done"}]))
    await rig.exchange("好的我去开会了")

    finished = agenda.get(item.id)
    assert finished is not None and finished.status is ItemStatus.DONE
    assert item.feedback_id is not None
    record = feedback.get(item.feedback_id)
    assert record is not None and record.outcome is Outcome.SUCCESS
    assert_transition(rig, item, "done")


async def test_dropped_with_reason_counts_as_failure(env: Env) -> None:
    rig, agenda, feedback = env.build([COMMIT])
    assert agenda is not None
    await rig.exchange("到时候提醒我")
    [item] = agenda.open_items()
    resolve = [{"id": item.id, "result": "dropped", "reason": "那时候我在关机维护"}]
    env.organs.plans.append(_plan(resolve=resolve))
    await rig.exchange("你提醒了吗")

    finished = agenda.get(item.id)
    assert finished is not None and finished.status is ItemStatus.DROPPED
    assert finished.reason == "那时候我在关机维护"
    assert_transition(rig, item, "dropped")
    assert item.feedback_id is not None
    record = feedback.get(item.feedback_id)
    assert record is not None and record.outcome is Outcome.FAILURE


async def test_unanswered_promise_expires_as_a_failure(env: Env) -> None:
    rig, agenda, feedback = env.build([COMMIT])
    assert agenda is not None
    await rig.exchange("到时候提醒我")
    [item] = agenda.open_items()
    env.clock.advance(timedelta(days=4))
    await rig.heartbeat.beat()

    finished = agenda.get(item.id)
    assert finished is not None and finished.status is ItemStatus.EXPIRED
    assert_transition(rig, item, "expired")
    assert item.feedback_id is not None
    record = feedback.get(item.feedback_id)
    assert record is not None and record.outcome is Outcome.FAILURE


async def test_resolutions_for_someone_else_are_ignored(env: Env) -> None:
    rig, agenda, _ = env.build([COMMIT])
    assert agenda is not None
    other = agenda.add(99, "别人的事", due_at=None, source_record_id=None, feedback_id=None)
    assert other is not None
    env.organs.plans.append(_plan(resolve=[{"id": other.id, "result": "done"}]))
    await rig.exchange("到时候提醒我")
    await rig.exchange("别人那件也做完了吧")
    still = agenda.get(other.id)
    assert still is not None and still.status is ItemStatus.OPEN


async def test_declined_reply_records_nothing(env: Env) -> None:
    rig, agenda, _ = env.build([DECLINE_WITH_COMMIT])
    assert agenda is not None
    await rig.exchange("嗯嗯")
    assert agenda.open_items() == []
    assert rig.records("agenda_added") == []


async def test_bad_due_time_keeps_the_item_without_a_time(env: Env) -> None:
    rig, agenda, _ = env.build([_plan(commit={"what": "过几天问问他面试结果", "due": "过几天"})])
    assert agenda is not None
    await rig.exchange("下周面试")
    [item] = agenda.open_items()
    assert item.due_at is None


async def test_agenda_switched_off_records_and_shows_nothing(env: Env) -> None:
    # 关掉日程后工具参数里没有 commit，参数模型禁止多余字段，所以这里用不带 commit 的计划。
    rig, agenda, _ = env.build([_plan()], agenda_enabled=False)
    assert agenda is None
    await rig.exchange("到时候提醒我")
    assert "commit" not in _reply_tool_properties(rig)
    assert rig.records("agenda_added") == []
    for context in _agenda_contexts(rig):
        assert "【日程】" not in context and "已经到期" not in context
