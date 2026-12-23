"""主动联系的完整流程：真实原因、可选调用、退避、反馈和重启恢复（D76）。"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Callable
from datetime import UTC, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from aureus.agenda import AgendaStore, ItemStatus
from aureus.body import Body, EnergyTier
from aureus.common import (
    AgendaConfig,
    BodyConfig,
    FeedbackConfig,
    HeartbeatConfig,
    InitiativeConfig,
    ManualClock,
    MoodConfig,
)
from aureus.feedback import PROACTIVE_CONTACT, FeedbackStore, Outcome
from aureus.heartbeat import (
    EVENT_INITIATIVE_CONSIDERED,
    EVENT_INITIATIVE_RESULT,
    Heartbeat,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.context_templates import CONTEXT_TEMPLATES
from aureus.heartbeat.diary_runner import DiaryTracker
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.initiative_history import read_initiative_history
from aureus.identity import Identity
from aureus.mood import Mood
from aureus.organs import (
    CallAttempt,
    CallPurpose,
    OrganRequest,
    OrganResponse,
    PromptStore,
    assemble_messages,
)
from aureus.people import PeopleDirectory
from aureus.safety import CallRejectedError, EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from tests.heartbeat.test_agenda_flow import Store
from tests.heartbeat.test_judging_flow import (
    CALENDAR,
    CHANNEL,
    MONTHLY_LIMIT,
    NOW,
    PLAN,
    Rig,
    ScriptedOrgans,
)

pytestmark = pytest.mark.asyncio
REACH = '{"reach_out":true,"intent":"问问近况","reason":"看到了流星"}'
SKIP = '{"reach_out":false,"reason":"没有想说的"}'
DECLINE = '{"reply":false,"reason":"不用回"}'


def assert_settlement(result: TimelineRecord, message_id: int, answered: bool) -> None:
    receipt = result.metadata["action_memory"]
    assert result.metadata == {
        "answered": answered,
        "message_id": message_id,
        "action_memory": receipt,
    }
    assert receipt["action"] == "initiative" and receipt["target"] == str(message_id)
    assert receipt["status"] == ("answered" if answered else "expired")
    assert "观察期内" in receipt["text"]


class InitiativeOrgans(ScriptedOrgans):
    """按用途分别给出预设建议；可阻塞主动调用来测消息竞争和取消。"""

    def __init__(self) -> None:
        super().__init__(None)
        self.plans: list[str | BaseException] = []
        self.replies: list[str | BaseException] = []
        self.normal_plans: list[str] = []
        self.block: asyncio.Event | None = None
        self.started = asyncio.Event()

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        task = request.context.get("task")
        if task in ("initiative_plan", "initiative_reply"):
            self.started.set()
            if self.block is not None:
                await self.block.wait()
            queue = self.plans if task == "initiative_plan" else self.replies
            result = (
                queue.pop(0) if queue else REACH if task == "initiative_plan" else "最近怎么样？"
            )
            if isinstance(result, BaseException):
                raise result
        elif task == "reply_segments":
            result = "[]"
        elif request.organ_id == "planner":
            result = self.normal_plans.pop(0) if self.normal_plans else PLAN
        else:
            result = "好的。"
        from tests.planner_fixtures import plan_response

        if task == "plan":
            return plan_response(request, result)
        return OrganResponse(organ_id=request.organ_id, suggestion=result)


class Env:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.clock = ManualClock(NOW)
        self.closers: list[Store] = []
        self.rigs: list[Rig] = []

    def build(
        self,
        *,
        policy: InitiativeConfig | None = None,
        body: BodyConfig | None = None,
        mood: Mood | None = None,
        heartbeat: HeartbeatConfig | None = None,
        monthly_limit: int | None = MONTHLY_LIMIT,
        wake: bool = True,
        due_reminder: bool = False,
        make_diary: Callable[[TimelineDatabase, PeopleDirectory], DiaryTracker] | None = None,
    ) -> Rig:
        path = self.path / "aureus.db"
        ledger = Ledger(path, self.clock, calendar=CALENDAR)
        timeline = TimelineDatabase(path, self.clock)
        self.people = PeopleDirectory(path, self.clock)
        self.feedback = FeedbackStore(path, FeedbackConfig(), self.clock)
        self.agenda = AgendaStore(path, self.clock, AgendaConfig())
        for opened in (ledger, timeline, self.people, self.feedback, self.agenda):
            opened.open()
            self.closers.append(opened)
        owner = self.people.ensure_user("阿明", [(CHANNEL, "local"), ("web", "web-user")])
        if due_reminder and not self.agenda.open_items(owner.id):
            self.agenda.add(
                owner.id,
                "提醒看星星",
                due_at=NOW + timedelta(hours=1),
                source_record_id=None,
                feedback_id=None,
            )
        stop = EmergencyStop(self.path / "halt.json", self.clock)
        self.organs = InitiativeOrgans()
        beating = Heartbeat(
            clock=self.clock,
            timeline=timeline,
            organs=self.organs,
            identity=Identity.model_validate(
                {
                    "facts": {"name": "小绿", "birthday": "2008-01-01"},
                    "user": {"name": "阿明"},
                    "persona": {"immutable": "温和。"},
                }
            ),
            config=(
                heartbeat
                or HeartbeatConfig(
                    shutdown_grace_seconds=0,
                    split_reply_enabled=False,
                )
            ).model_copy(
                update={
                    "impulse_arbiter_enabled": False,
                    "unified_lobby_wakeup_enabled": False,
                }
            ),
            permissions=PermissionChecker(stop),
            emergency_stop=stop,
            timezone=UTC,
            body=Body(
                body or BodyConfig(sleep_enabled=False),
                monthly_limit,
                ledger,
                self.clock,
                CALENDAR,
                timeline=timeline,
            ),
            people=self.people,
            feedback=self.feedback,
            agenda=self.agenda,
            mood=mood,
            initiative=policy or InitiativeConfig(enabled=True),
            calendar=CALENDAR,
            diary=make_diary(timeline, self.people) if make_diary is not None else None,
        )
        rig = Rig(ledger, timeline, self.organs, beating)
        beating.attach_channel(CHANNEL, rig.sent.append)
        if wake:
            beating.wake_up()
        self.rigs.append(rig)
        return rig


@pytest_asyncio.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    opened = Env(tmp_path)
    yield opened
    for rig in opened.rigs:
        await rig.heartbeat.shut_down()
    for store in reversed(opened.closers):
        store.close()


async def finish(rig: Rig) -> None:
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()


async def consider(env: Env, rig: Rig, hours: float = 20) -> None:
    env.clock.advance(timedelta(hours=hours))
    await rig.heartbeat.beat()
    assert rig.heartbeat.is_thinking
    await finish(rig)


def submit(
    rig: Rig, *, channel: str = CHANNEL, trust: TrustLevel = TrustLevel.VERIFIED_USER
) -> None:
    rig.heartbeat.submit(
        Perception(
            channel=channel,
            sender_id="web-user"
            if channel == "web"
            else "local"
            if trust is TrustLevel.VERIFIED_USER
            else "friend",
            content="在吗",
            visibility=VisibilityScope.USER_ONLY,
            trust=trust,
        )
    )


async def test_disabled_initiative_makes_no_calls_after_a_day(env: Env) -> None:
    rig = env.build(due_reminder=True, policy=InitiativeConfig())
    await rig.exchange("你好")
    env.organs.requests.clear()
    env.clock.advance(timedelta(hours=24))
    await rig.heartbeat.beat()
    assert not env.organs.requests and not rig.heartbeat.is_thinking
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)


async def test_initiative_has_honest_reasons_optional_calls_and_expectation(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    await rig.heartbeat._focus_memory.record_activity(
        "action", "刚查过星图", scope_label="另一会话", now=env.clock.now()
    )
    env.organs.requests.clear()
    rig.sent.clear()
    await consider(env, rig)
    assert [request.organ_id for request in env.organs.requests] == ["planner", "replyer"]
    assert all(request.purpose is CallPurpose.OPTIONAL for request in env.organs.requests)
    prompts = PromptStore(env.path / "prompts.toml", CONTEXT_TEMPLATES)
    prompts.write("identity_name", "你的名字叫$name。")
    for request in env.organs.requests:
        system, prompt = assemble_messages(request, prompts)
        assert "你的名字叫小绿。" in system["content"]
        assert "刚查过星图" in prompt["content"]
        assert system["content"].count("请勿将私聊或其他会话中的隐私内容泄露到当前会话") == 1
        assert prompt["content"].count("答应的事到期了：#1 提醒看星星") == 1
        assert request.system_suffix == ""
        assert "称呼对方" not in request.system_context
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    metadata = considered.metadata
    assert metadata["sent"] is True and metadata["decided"] == "reach_out"
    assert metadata["reasons"] == ["答应的事到期了：#1 提醒看星星"]
    assert metadata["due_item_ids"] == [1]
    assert "看到了流星" not in "；".join(metadata["reasons"])
    assert metadata["plan"]["reason"] == "看到了流星"
    assert considered.visibility is VisibilityScope.PRIVATE
    [message] = [record for record in rig.records("message") if record.metadata.get("initiative")]
    assert message.metadata["to_user"] is True and message.visibility is VisibilityScope.USER_ONLY
    [sent] = rig.sent
    assert sent.content == message.content and sent.kind is MessageKind.REPLY
    expectation = env.feedback.get(metadata["feedback_id"])
    assert expectation is not None and expectation.category == PROACTIVE_CONTACT
    assert expectation.expected == 0.5 and expectation.source_id == message.id
    context = env.organs.requests[-1].prompt
    assert "这是你主动找阿明" in context and metadata["reasons"][0] in context
    assert "不是在回复" in context and "【身体状态】" in context


async def test_initiative_reply_preserves_period_and_splits_inline(env: Env) -> None:
    rig = env.build(due_reminder=True, heartbeat=HeartbeatConfig(typing_delay_enabled=False))
    await rig.exchange("你好")
    rig.sent.clear()
    env.organs.replies = ["想到你了。。///给你说一声。"]
    await consider(env, rig)

    parts = ["想到你了。。", "给你说一声。"]
    [message] = [record for record in rig.records("message") if record.metadata.get("initiative")]
    assert [sent.content for sent in rig.sent if sent.kind is MessageKind.REPLY] == parts
    assert message.metadata["reply_segments"] == parts
    assert message.content == "\n".join(parts)
    receipts = [
        row.content
        for row in rig.records(EVENT_REPLY_DELIVERED)
        if row.metadata.get("reply_id") == message.id
    ]
    assert receipts == parts


async def test_initiative_uses_inline_segmentation_and_records_pending_parts(env: Env) -> None:
    rig = env.build(
        due_reminder=True,
        body=BodyConfig(sleep_enabled=False),
        heartbeat=HeartbeatConfig(
            typing_han_seconds=0.5,
            typing_other_seconds=0.5,
            typing_jitter_min_seconds=0,
            typing_jitter_max_seconds=0,
            typing_speed_multiplier=1.0,
        ),
    )
    rig.heartbeat.update_available_organs(frozenset({"planner", "replyer", "fast_model"}))
    await rig.exchange("你好")
    rig.sent.clear()
    env.organs.requests.clear()
    env.organs.replies = ["想问问近况///明天\n  有空吗？"]
    await consider(env, rig)

    plan, reply = env.organs.requests
    assert [request.context["task"] for request in (plan, reply)] == [
        "initiative_plan",
        "initiative_reply",
    ]
    assert all(request.purpose is CallPurpose.OPTIONAL for request in (plan, reply))
    assert "///" in reply.prompt and "<n>" not in reply.prompt and "<!>" not in reply.prompt
    [message] = [record for record in rig.records("message") if record.metadata.get("initiative")]
    assert message.metadata["reply_segments"] == ["想问问近况", "明天\n  有空吗？"]
    assert [sent.content for sent in rig.sent] == ["想问问近况"]
    assert not rig.heartbeat.is_thinking
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is True
    assert env.feedback.get(considered.metadata["feedback_id"]) is not None

    env.clock.advance(timedelta(seconds=3.9))
    await rig.heartbeat.beat()
    assert [sent.content for sent in rig.sent] == ["想问问近况"]
    env.clock.advance(timedelta(seconds=0.6))
    await rig.heartbeat.beat()
    assert [sent.content for sent in rig.sent] == ["想问问近况", "明天\n  有空吗？"]
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 1


async def test_skip_counts_as_consideration_and_waits_thirty_minutes(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    env.organs.plans = [SKIP, SKIP]
    await consider(env, rig)
    [record] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert record.metadata["decided"] == "skip" and record.metadata["sent"] is False
    assert rig.heartbeat._initiative.state.contacts_today == 0
    assert len(rig.replies()) == 1
    env.clock.advance(timedelta(minutes=30) - timedelta(seconds=1))
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking
    await consider(env, rig, 1 / 3600)
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 2


@pytest.mark.parametrize(
    "failure",
    ["bad_plan", "plan_error", "plan_refused", "reply_error", "reply_refused", "empty_reply"],
)
async def test_organ_failures_are_silent_and_recorded(env: Env, failure: str) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    if failure == "bad_plan":
        env.organs.plans = ["乱码"]
    elif failure == "plan_error":
        env.organs.plans = [OSError("失败")]
    elif failure == "plan_refused":
        env.organs.plans = [CallRejectedError("planner", "可选额度不足")]
    elif failure == "reply_error":
        env.organs.replies = [OSError("失败")]
    elif failure == "reply_refused":
        env.organs.replies = [CallRejectedError("replyer", "可选额度不足")]
    else:
        env.organs.replies = ["   "]
    await consider(env, rig)
    [record] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert record.metadata["decided"] == "failed" and record.metadata["sent"] is False
    assert record.metadata["failure"] and not rig.sent
    requests = len(env.organs.requests)
    env.clock.advance(timedelta(minutes=29, seconds=59))
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking and len(env.organs.requests) == requests
    await consider(env, rig, 1 / 3600)
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 2


async def test_backoff_doubles_then_gives_up_until_user_speaks(env: Env) -> None:
    rig = env.build(
        due_reminder=True,
        policy=InitiativeConfig(enabled=True, max_per_day=10, min_interval_hours=3.0),
        body=BodyConfig(
            sleep_enabled=False,
        ),
    )
    await rig.exchange("你好")
    await consider(env, rig)
    env.clock.advance(timedelta(hours=6) - timedelta(seconds=1))
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking
    await consider(env, rig, 1 / 3600)
    considered = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered[1].timestamp - considered[0].timestamp == timedelta(hours=6)
    first = env.feedback.get(considered[0].metadata["feedback_id"])
    assert first is not None and first.outcome is Outcome.FAILURE
    env.clock.advance(timedelta(hours=6))
    await rig.heartbeat.beat()
    assert rig.heartbeat._initiative.state.unanswered_streak == 2
    assert not rig.heartbeat.is_thinking
    await consider(env, rig, 6)
    considered = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered[2].timestamp - considered[1].timestamp == timedelta(hours=12)
    env.clock.advance(timedelta(hours=6))
    await rig.heartbeat.beat()
    assert rig.heartbeat._initiative.state.unanswered_streak == 3
    env.clock.advance(timedelta(days=100))
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 3
    assert [record.metadata["answered"] for record in rig.records(EVENT_INITIATIVE_RESULT)] == [
        False
    ] * 3
    await rig.exchange("我回来了")
    owner = env.people.find(CHANNEL, "local")
    assert owner is not None
    env.agenda.add(
        owner.id,
        "提醒新约定",
        due_at=env.clock.now() + timedelta(hours=3),
        source_record_id=None,
        feedback_id=None,
    )
    assert rig.heartbeat._initiative.state.unanswered_streak == 0
    await consider(env, rig, 3)
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 4


async def test_user_answer_records_success_and_resets_waiting(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    await consider(env, rig)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    env.clock.advance(timedelta(hours=1))
    env.agenda.finish(considered.metadata["due_item_ids"][0], ItemStatus.DONE)
    await rig.exchange("最近还好")
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert_settlement(result, considered.metadata["message_id"], True)
    feedback = env.feedback.get(considered.metadata["feedback_id"])
    assert feedback is not None and feedback.outcome is Outcome.SUCCESS
    state = rig.heartbeat._initiative.state
    assert state.unanswered_streak == 0 and state.pending_since is None


async def test_initiative_result_finishes_after_repeated_beat_cancellation(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    await consider(env, rig)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    started = asyncio.Event()
    release = asyncio.Event()
    original = rig.timeline.async_append

    async def blocked(*args: Any, **kwargs: Any) -> TimelineRecord:
        event_type = args[0] if args else kwargs.get("event_type")
        if event_type == EVENT_INITIATIVE_RESULT:
            started.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(rig.timeline, "async_append", blocked)
    submit(rig)
    beat = asyncio.create_task(rig.heartbeat.beat())
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        beat.cancel()
        await asyncio.sleep(0)
        beat.cancel()
        await asyncio.sleep(0)
        assert not beat.done()
        assert rig.heartbeat._initiative.state.pending_since is not None
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await beat

    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert_settlement(result, considered.metadata["message_id"], True)
    [user_message] = [
        record
        for record in rig.records("message")
        if record.actor_type is ActorType.USER and record.content == "在吗"
    ]
    assert user_message.id < result.id
    feedback = env.feedback.find_by_source(PROACTIVE_CONTACT, considered.metadata["message_id"])
    assert feedback is not None and feedback.outcome is Outcome.SUCCESS
    state = rig.heartbeat._initiative.state
    assert state.pending_since is None and state.unanswered_streak == 0


async def test_web_response_window_starts_at_confirmation(env: Env) -> None:
    rig = env.build(due_reminder=True)
    rig.heartbeat.attach_channel("web", rig.sent.append)
    env.organs.normal_plans = [PLAN, DECLINE]
    submit(rig, channel="web")
    await rig.heartbeat.beat()
    await finish(rig)
    [initial_reply] = rig.sent
    assert initial_reply.channel == "web" and initial_reply.confirm_platform_delivery is not None
    initial_reply.confirm_platform_delivery("8100")
    await rig.heartbeat.flush_channel_records()
    rig.sent.clear()

    await consider(env, rig)
    [sent] = rig.sent
    assert sent.channel == "web" and sent.confirm_platform_delivery is not None
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert rig.heartbeat._initiative.state.contacts_today == 0
    submit(rig, channel="web")
    await rig.heartbeat.beat()
    await finish(rig)
    assert rig.sent == [sent]
    assert not rig.records(EVENT_INITIATIVE_RESULT)

    sent.confirm_platform_delivery("8101")
    await rig.heartbeat.flush_channel_records()
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is True
    feedback_id = considered.metadata["feedback_id"]
    expectation = env.feedback.get(feedback_id)
    assert expectation is not None and expectation.outcome is Outcome.UNKNOWN
    message_id = considered.metadata["message_id"]
    assert message_id == sent.timeline_id
    [receipt] = [
        row
        for row in rig.records(EVENT_REPLY_DELIVERED)
        if row.metadata.get("reply_id") == message_id
    ]
    assert receipt.id < considered.id
    assert not rig.records(EVENT_INITIATIVE_RESULT)
    restored = read_initiative_history(
        rig.timeline, CALENDAR, env.clock.now(), rig.heartbeat._initiative.config
    )
    assert restored.message and restored.message.id == message_id
    assert restored.answer_at is None
    submit(rig, channel="web")
    await rig.heartbeat.beat()
    await finish(rig)
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert_settlement(result, message_id, True)
    settled = env.feedback.get(feedback_id)
    assert settled is not None and settled.outcome is Outcome.SUCCESS


async def test_queued_initiative_rechecks_handoff_generation(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    await consider(env, rig)
    [message] = rig.sent
    assert message.can_deliver is not None and message.can_deliver()
    rig.heartbeat.set_maintenance_paused(True)
    rig.heartbeat.set_maintenance_paused(False)
    assert not message.can_deliver()


async def test_stop_while_recording_initiative_does_not_start_delivery(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    started = asyncio.Event()
    release = asyncio.Event()
    original = rig.timeline.async_append

    async def blocked(*args: Any, **kwargs: Any) -> TimelineRecord:
        if (kwargs.get("metadata") or {}).get("initiative") is True:
            started.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(rig.timeline, "async_append", blocked)
    collecting = asyncio.create_task(consider(env, rig))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert rig.heartbeat._initiative.state.contacts_today == 0
        rig.heartbeat.request_stop()
    finally:
        release.set()
        await collecting

    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert not rig.sent and considered.metadata["sent"] is False
    assert rig.heartbeat._initiative.state.contacts_today == 0
    assert env.feedback.find_by_source(PROACTIVE_CONTACT, considered.metadata["message_id"]) is None


@pytest.mark.parametrize("interruption", ["maintenance", "halt"])
async def test_resumed_lifecycle_does_not_handoff_old_initiative(
    env: Env, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    started = asyncio.Event()
    release = asyncio.Event()
    original = rig.timeline.async_append

    async def blocked(*args: Any, **kwargs: Any) -> TimelineRecord:
        record = await original(*args, **kwargs)
        if record.metadata.get("initiative") is True:
            started.set()
            await release.wait()
        return record

    monkeypatch.setattr(rig.timeline, "async_append", blocked)
    collecting = asyncio.create_task(consider(env, rig))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        [message] = [
            record for record in rig.records("message") if record.metadata.get("initiative")
        ]
        if interruption == "maintenance":
            rig.heartbeat.set_maintenance_paused(True)
            rig.heartbeat.set_maintenance_paused(False)
        else:
            assert rig.heartbeat.halt("合成测试急停")
            assert rig.heartbeat.resume()
    finally:
        release.set()
        await collecting

    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is False
    assert considered.metadata["message_id"] == message.id
    assert not rig.sent
    assert env.feedback.find_by_source(PROACTIVE_CONTACT, message.id) is None

    monkeypatch.setattr(rig.timeline, "async_append", original)
    await rig.exchange("解除后新一轮")
    assert all(outgoing.timeline_id != message.id for outgoing in rig.sent)
    rig.sent.clear()
    await consider(env, rig)
    assert len(rig.sent) == 1
    assert rig.sent[0].timeline_id != message.id
    assert env.feedback.find_by_source(PROACTIVE_CONTACT, message.id) is None


async def test_initiative_handoff_finishes_after_repeated_beat_cancellation(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    started = asyncio.Event()
    release = asyncio.Event()
    original = rig.timeline.async_append

    async def blocked(*args: Any, **kwargs: Any) -> TimelineRecord:
        if (args[0] if args else kwargs.get("event_type")) == EVENT_INITIATIVE_CONSIDERED:
            started.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(rig.timeline, "async_append", blocked)
    collecting = asyncio.create_task(consider(env, rig))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        [sent] = rig.sent
        assert sent.timeline_id is not None
        assert rig.timeline.get(sent.timeline_id) is not None
        assert env.feedback.find_by_source(PROACTIVE_CONTACT, sent.timeline_id) is not None
        assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
        collecting.cancel()
        await asyncio.sleep(0)
        collecting.cancel()
        await asyncio.sleep(0)
        assert not collecting.done()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await collecting

    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert considered.metadata["sent"] is True
    assert considered.metadata["message_id"] == sent.timeline_id
    assert sent.timeline_id < considered.id
    assert rig.sent == [sent]


async def test_answer_at_the_window_boundary_is_failure_but_resets_backoff(env: Env) -> None:
    # 每日只联系一次，让本用例只观察第一笔反馈的超时和退避。
    rig = env.build(due_reminder=True, policy=InitiativeConfig(enabled=True, max_per_day=1))
    await rig.exchange("你好")
    await consider(env, rig)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    env.clock.advance(timedelta(hours=6))
    env.organs.normal_plans = [DECLINE]
    await rig.exchange("回来了")
    [result] = rig.records(EVENT_INITIATIVE_RESULT)
    assert_settlement(result, considered.metadata["message_id"], False)
    feedback = env.feedback.get(considered.metadata["feedback_id"])
    assert feedback is not None and feedback.outcome is Outcome.FAILURE
    assert rig.heartbeat._initiative.state.unanswered_streak == 0
    assert rig.heartbeat._initiative.state.pending_since is None


async def test_contact_messages_do_not_settle_the_users_pending_contact(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    await consider(env, rig)
    pending = rig.heartbeat._initiative.state.pending_since
    env.clock.advance(timedelta(hours=1))
    submit(rig, trust=TrustLevel.VERIFIED_CONTACT)
    await rig.heartbeat.beat()
    await finish(rig)
    assert rig.heartbeat._initiative.state.pending_since == pending
    assert not rig.records(EVENT_INITIATIVE_RESULT)


@pytest.mark.parametrize("gate", ["night", "energy", "stress", "halt"])
async def test_night_energy_stress_and_halt_block_initiative(env: Env, gate: str) -> None:
    body = BodyConfig(sleep_enabled=gate == "night", stress_window_calls=2, stress_high_at=0.5)
    rig = env.build(due_reminder=True, body=body)
    await rig.exchange("你好")
    env.organs.requests.clear()
    env.clock.advance(timedelta(hours=37 if gate == "night" else 20))
    if gate == "energy":
        rig.ledger.record(
            "replyer", [CallAttempt("m", "p", prompt_tokens=200_000, completion_tokens=0)]
        )
    elif gate == "stress":
        rig.ledger.record(
            "replyer",
            [
                CallAttempt(
                    "m",
                    "p",
                    prompt_tokens=1,
                    completion_tokens=0,
                    succeeded=False,
                    failure_reason="失败",
                )
            ],
        )
    elif gate == "halt":
        rig.heartbeat.halt("测试")
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking and not env.organs.requests
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
    if gate == "stress":
        assert rig.heartbeat._current_strategy().effective_tier is EnergyTier.SAVING


async def test_cautious_mood_allows_only_one_contact_per_day(env: Env) -> None:
    mood = Mood(MoodConfig(half_life_seconds=86400.0))
    rig = env.build(
        due_reminder=True,
        mood=mood,
        body=BodyConfig(sleep_enabled=False),
        policy=InitiativeConfig(enabled=True, max_per_day=2),
    )
    await rig.exchange("你好")
    for _ in range(5):
        env.feedback.record_outcome(
            env.feedback.record_expectation("sim_task:hard", 0.5), Outcome.FAILURE
        )
    await consider(env, rig, 1)
    assert mood.cautious
    env.clock.advance(timedelta(minutes=1))
    await rig.exchange("在")
    env.clock.advance(timedelta(hours=3))
    await rig.heartbeat.beat()
    assert mood.cautious and not rig.heartbeat.is_thinking
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 1


async def test_due_commitment_alone_can_prompt_initiative(env: Env) -> None:
    rig = env.build(body=BodyConfig(sleep_enabled=False))
    await rig.exchange("你好")
    person = env.people.find(CHANNEL, "local")
    assert person is not None
    item = env.agenda.add(
        person.id,
        "提醒他开会",
        due_at=NOW + timedelta(hours=1),
        source_record_id=None,
        feedback_id=None,
    )
    assert item is not None
    await consider(env, rig, 1)
    [record] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert record.metadata["reasons"] == [f"答应的事到期了：#{item.id} 提醒他开会"]
    assert record.metadata["due_item_ids"] == [item.id]
    context = env.organs.requests[-1].prompt
    assert "【日程】" in context and f"#{item.id} 提醒他开会" in context
    assert env.agenda.open_items(person.id)  # 主动提醒不擅自结束约定。


async def test_user_messages_take_priority_over_initiative(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    env.organs.requests.clear()
    env.clock.advance(timedelta(hours=20))
    submit(rig)
    await rig.heartbeat.beat()
    await finish(rig)
    assert env.organs.requests[0].purpose is CallPurpose.USER_REPLY
    assert rig.sent[-1].content == "好的。"
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)


async def test_a_user_arriving_during_initiative_waits_for_the_same_slot(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    env.organs.block = asyncio.Event()
    env.clock.advance(timedelta(hours=20))
    await rig.heartbeat.beat()
    await env.organs.started.wait()
    submit(rig)
    await rig.heartbeat.beat()
    assert len(rig.heartbeat._unanswered) == 1
    env.organs.block.set()
    await finish(rig)
    assert rig.heartbeat.is_thinking  # 主动结束后才开始回复刚到的用户消息。
    await finish(rig)
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 1


async def test_restart_restores_pending_count_and_settles_timeout(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    await consider(env, rig)
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    await rig.heartbeat.shut_down()
    env.clock.advance(timedelta(hours=7))
    restored = env.build()
    state = restored.heartbeat._initiative.state
    assert state.contacts_today == 1 and state.pending_since == considered.timestamp
    assert restored.heartbeat._last_user_contact is not None
    await restored.heartbeat.beat()
    state = restored.heartbeat._initiative.state
    assert state.unanswered_streak == 1 and state.pending_since is None
    assert restored.heartbeat.is_thinking
    [result] = restored.records(EVENT_INITIATIVE_RESULT)
    assert_settlement(result, considered.metadata["message_id"], False)
    feedback = env.feedback.get(considered.metadata["feedback_id"])
    assert feedback is not None and feedback.outcome is Outcome.FAILURE


async def test_restart_keeps_the_daily_limit_even_after_user_returns(env: Env) -> None:
    policy = InitiativeConfig(enabled=True, max_per_day=1)
    body = BodyConfig(sleep_enabled=False)
    rig = env.build(due_reminder=True, policy=policy, body=body)
    await rig.exchange("你好")
    await consider(env, rig, 1)
    await rig.heartbeat.shut_down()
    restored = env.build(policy=policy, body=body)
    assert restored.heartbeat._initiative.state.contacts_today == 1
    await restored.exchange("我在")
    env.clock.advance(timedelta(hours=4))
    await restored.heartbeat.beat()
    assert not restored.heartbeat.is_thinking
    assert len(restored.records(EVENT_INITIATIVE_CONSIDERED)) == 1


async def test_restart_restores_consecutive_failures_and_latest_consideration(env: Env) -> None:
    policy = InitiativeConfig(enabled=True, max_per_day=10, min_interval_hours=3.0)
    rig = env.build(due_reminder=True, policy=policy)
    await rig.exchange("你好")
    await consider(env, rig)
    await consider(env, rig, 6)
    env.clock.advance(timedelta(hours=6))
    await rig.heartbeat.beat()
    await rig.heartbeat.shut_down()
    restored = env.build(policy=policy)
    state = restored.heartbeat._initiative.state
    assert state.unanswered_streak == 2 and state.pending_since is None
    assert state.last_considered_at == restored.records(EVENT_INITIATIVE_CONSIDERED)[-1].timestamp
    await restored.exchange("回来了")
    assert restored.heartbeat._initiative.state.unanswered_streak == 0


async def test_latest_user_channel_is_used(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.heartbeat.attach_channel("web", rig.sent.append)
    submit(rig, channel="web")
    await rig.heartbeat.beat()
    await finish(rig)
    rig.sent.clear()
    await consider(env, rig)
    [message] = rig.sent
    assert message.channel == "web" and message.recipient_id == "web-user"


@pytest.mark.parametrize("failure", ["disconnected", "sink", "halt"])
async def test_send_failure_never_uses_the_contact_allowance(env: Env, failure: str) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    env.clock.advance(timedelta(hours=20))
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    if failure == "disconnected":
        rig.heartbeat._sinks.clear()
    elif failure == "sink":

        def broken(message: OutgoingMessage) -> None:
            raise OSError("通道失败")

        rig.heartbeat._sinks[CHANNEL] = broken
    else:
        rig.heartbeat.halt("不许发")
    await rig.heartbeat.beat()
    [record] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert record.metadata["sent"] is False and record.metadata["decided"] == "failed"
    if failure == "disconnected":
        assert record.metadata["failure"] == "通道不在了"
    assert rig.heartbeat._initiative.state.contacts_today == 0
    assert rig.heartbeat._initiative.state.pending_since is None
    assert not rig.sent


async def test_shutdown_cancels_initiative_without_a_notice(env: Env) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    rig.sent.clear()
    env.organs.block = asyncio.Event()
    env.clock.advance(timedelta(hours=20))
    await rig.heartbeat.beat()
    await env.organs.started.wait()
    await rig.heartbeat.shut_down()
    [record] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert record.metadata["decided"] == "failed"
    assert record.metadata["failure"] == "关闭时取消"
    assert not record.metadata["sent"] and not rig.sent


async def test_legacy_planning_switch_keeps_initiative_available(env: Env) -> None:
    rig = env.build(due_reminder=True, heartbeat=HeartbeatConfig(planning_enabled=False))
    await rig.exchange("你好")
    await consider(env, rig)
    assert len(rig.records(EVENT_INITIATIVE_CONSIDERED)) == 1


async def test_agenda_read_failure_does_not_stop_the_heartbeat(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")

    def broken(person_id: int | None = None) -> list:
        raise sqlite3.OperationalError("测试故障")

    monkeypatch.setattr(env.agenda, "open_items", broken)
    env.clock.advance(timedelta(hours=20))
    await rig.heartbeat.beat()
    assert not rig.heartbeat.is_thinking and not rig.records(EVENT_INITIATIVE_CONSIDERED)


@pytest.mark.parametrize("source", ["body", "feedback", "history"])
async def test_unavailable_state_blocks_initiative_for_this_beat(
    env: Env, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    rig = env.build(due_reminder=True, mood=Mood(MoodConfig()) if source == "feedback" else None)
    await rig.exchange("你好")
    env.organs.requests.clear()

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("测试故障")

    with monkeypatch.context() as patch:
        if source == "body":
            patch.setattr(rig.heartbeat._body, "read", broken)
        elif source == "feedback":
            patch.setattr(env.feedback, "outcomes_since", broken)
        else:
            patch.setattr(rig.timeline, "query", broken)
        env.clock.advance(timedelta(hours=20))
        await rig.heartbeat.beat()
        assert not rig.heartbeat.is_thinking and not env.organs.requests
    assert not rig.records(EVENT_INITIATIVE_CONSIDERED)
    await rig.heartbeat.beat()
    assert rig.heartbeat.is_thinking
    await finish(rig)
    assert rig.records(EVENT_INITIATIVE_CONSIDERED)[-1].metadata["sent"] is True


@pytest.mark.parametrize("after", ["plan", "reply"])
@pytest.mark.parametrize("evidence", ["focus", "reflection"])
async def test_initiative_revalidates_acquired_evidence(
    env: Env, monkeypatch: pytest.MonkeyPatch, after: str, evidence: str
) -> None:
    rig = env.build(due_reminder=True)
    await rig.exchange("你好")
    heart = rig.heartbeat
    rig.sent.clear()
    env.organs.requests.clear()
    current = True

    async def snapshot() -> tuple[int, str]:
        return 73, "我可能太着急了。"

    async def valid(identifier: int) -> bool:
        assert identifier == 73
        return current

    if evidence == "reflection":
        monkeypatch.setattr(heart._reflection, "snapshot", snapshot)
        monkeypatch.setattr(heart._reflection, "snapshot_current", valid)
    await heart._focus_memory.record_activity(
        "action", "刚才看过星图", scope_label="另一会话", now=env.clock.now()
    )
    original = env.organs.call

    async def dispatch(request: OrganRequest) -> OrganResponse:
        nonlocal current
        result = await original(request)
        if request.context.get("task") == f"initiative_{after}":
            if evidence == "focus":
                heart._focus_memory.invalidate_observations()
            else:
                current = False
        return result

    monkeypatch.setattr(env.organs, "call", dispatch)
    await consider(env, rig)
    assert len(env.organs.requests) == (1 if after == "plan" else 2)
    assert not rig.sent
    [considered] = rig.records(EVENT_INITIATIVE_CONSIDERED)
    assert not considered.metadata["sent"]
