"""身体信号改变心跳行为的测试：1.4 的验收（docs/08-roadmap.md，04 号文档第 7 节）。

每个信号开着时有对应的行为，单独关掉后行为消失：
- 疲劳偏高：先等几秒，把同一个人的几条消息攒起来一起回；
- 压力偏高：自检一次，记进时间线并告诉用户，缓过来之后才会再发；
- 睡眠：夜里定时拍放慢；关掉后不再告诉它停机停了多久。
"""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import (
    EVENT_MESSAGE,
    EVENT_SELF_CHECK,
    Heartbeat,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.events import EVENT_REPLY_DELIVERED
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.organs import CallAttempt, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.safety import EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from tests.planner_fixtures import is_reply_review, plan_response
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio

DAYTIME = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
NIGHT = datetime(2026, 11, 17, 3, 0, tzinfo=UTC)
CALENDAR = BudgetCalendar(UTC)
CHANNEL = "terminal"
TICK = 60.0
NIGHT_TICK = 300.0
BATCH_SECONDS = 20.0


class RecordingOrgans:
    """记下每次收到的请求，每次都回「嗯。」；gate 不为 None 时先等它打开。"""

    def __init__(self) -> None:
        self.requests: list[OrganRequest] = []
        self.gate: asyncio.Event | None = None

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if self.gate is not None:
            await self.gate.wait()
        if request.context.get("task") == "plan":
            return plan_response(request, {"reply": True, "intent": "回应"})
        return OrganResponse(organ_id=request.organ_id, suggestion="嗯。")


@dataclass
class Rig:
    clock: ManualClock
    ledger: Ledger
    timeline: TimelineDatabase
    organs: RecordingOrgans
    heartbeat: Heartbeat
    sent: list[OutgoingMessage] = field(default_factory=list)

    def record_deliveries(self, count: int) -> None:
        for _ in range(count):
            self.timeline.append(EVENT_REPLY_DELIVERED, "合成送达", ActorType.ME)

    def record_calls(self, count: int, *, succeeded: bool = True) -> None:
        attempt = CallAttempt(
            model="m", provider="p", prompt_tokens=10, completion_tokens=5,
            succeeded=succeeded, failure_reason=None if succeeded else "模型服务 503",
        )  # fmt: skip
        for _ in range(count):
            self.ledger.record("replyer", [attempt])

    def say(self, content: str) -> None:
        assert self.heartbeat.submit(
            Perception(
                channel=CHANNEL,
                sender_id="local",
                content=content,
                visibility=VisibilityScope.USER_ONLY,
                trust=TrustLevel.VERIFIED_USER,
            )
        )

    async def beat(self) -> None:
        """跳一拍，并让出一下执行权，让刚开始的想法有机会去调用器官。"""
        await self.heartbeat.beat()
        await asyncio.sleep(0)

    async def settle(self) -> None:
        """等进行中的想法有结果，再跳一拍把它处理掉。"""
        await self.heartbeat.wait_for_thought()
        await self.heartbeat.beat()

    def records(self, event_type: str) -> list[TimelineRecord]:
        return list(self.timeline.query(TimelineQuery(event_type=event_type, limit=100)))

    def notices(self) -> list[OutgoingMessage]:
        return [message for message in self.sent if message.kind is MessageKind.NOTICE]


@pytest.fixture
def made() -> Iterator[list[Rig]]:
    rigs: list[Rig] = []
    yield rigs
    for rig in rigs:
        rig.ledger.close()
        rig.timeline.close()


def make_rig(
    made: list[Rig],
    tmp_path: Path,
    *,
    start: datetime = DAYTIME,
    monthly_token_limit: int | None = None,
    **body: Any,
) -> Rig:
    tmp_path.mkdir(parents=True, exist_ok=True)
    clock = ManualClock(start)
    db_path = tmp_path / "aureus.db"
    ledger = Ledger(db_path, clock, calendar=CALENDAR)
    timeline = TimelineDatabase(db_path, clock)
    ledger.open()
    timeline.open()
    settings = {"fatigue_batch_seconds": BATCH_SECONDS, "night_tick_interval_seconds": NIGHT_TICK}
    config = BodyConfig(**{**settings, **body})
    emergency_stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = RecordingOrgans()
    heartbeat = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小测", "birthday": "2008-01-01"},
                "user": {"name": "阿明"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(tick_interval_seconds=TICK, planning_enabled=False),
        permissions=PermissionChecker(emergency_stop),
        emergency_stop=emergency_stop,
        timezone=UTC,
        body=Body(config, monthly_token_limit, ledger, clock, CALENDAR, timeline=timeline),
    )
    rig = Rig(clock, ledger, timeline, organs, heartbeat)
    heartbeat.attach_channel(CHANNEL, rig.sent.append)
    heartbeat.wake_up()
    made.append(rig)
    return rig


# ---------- 疲劳：攒消息 ----------


async def test_high_fatigue_holds_the_reply_then_answers_all_messages_together(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.record_deliveries(6)
    rig.say("在吗")
    await rig.beat()
    assert rig.organs.requests == []  # 先等着
    assert await rig.heartbeat.seconds_until_next_beat() == pytest.approx(BATCH_SECONDS)

    rig.clock.advance(timedelta(seconds=8))
    rig.say("我想问个事")
    await rig.beat()
    assert rig.organs.requests == []
    assert await rig.heartbeat.seconds_until_next_beat() == pytest.approx(BATCH_SECONDS - 8)

    rig.clock.advance(timedelta(seconds=12))
    await rig.heartbeat.beat()
    await rig.settle()

    assert [request.organ_id for request in rig.organs.requests] == ["planner", "replyer"]
    for request in rig.organs.requests:
        text = dialogue_text(request)
        assert "在吗" in text
        assert "我想问个事" in text
    assert len(rig.records(EVENT_MESSAGE)) == 3  # 两条用户消息加一条回复


@pytest.mark.parametrize("override", [True, False])
async def test_high_fatigue_user_message_replies_immediately(
    made: list[Rig], tmp_path: Path, override: bool
) -> None:
    rig = make_rig(made, tmp_path, fatigue_batch_user_override=override)
    people = PeopleDirectory(tmp_path / "people.db", rig.clock)
    people.open()
    try:
        people.ensure_user("阿明", [(CHANNEL, "local")])
        rig.heartbeat._people = people
        rig.record_deliveries(6)
        rig.say("在吗")
        await rig.beat()
        assert rig.heartbeat.is_thinking is override
        if not override:
            assert not rig.organs.requests
            rig.clock.advance(timedelta(seconds=BATCH_SECONDS))
            await rig.beat()
        await rig.settle()
        assert [request.organ_id for request in rig.organs.requests] == ["planner", "replyer"]
    finally:
        people.close()


async def test_normal_fatigue_replies_at_once(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path)
    rig.record_deliveries(1)
    rig.say("在吗")
    await rig.beat()
    assert rig.heartbeat.is_thinking
    await rig.settle()
    assert [request.organ_id for request in rig.organs.requests] == ["planner", "replyer"]
    await rig.beat()
    await rig.settle()
    assert is_reply_review(rig.organs.requests[-1]) and not rig.heartbeat.is_thinking
    assert len(rig.sent) == 1


async def test_disabled_fatigue_replies_at_once_even_when_busy(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=False)
    rig.record_deliveries(6)
    rig.say("在吗")
    await rig.beat()
    assert rig.heartbeat.is_thinking
    await rig.settle()
    assert [request.organ_id for request in rig.organs.requests] == ["planner", "replyer"]


@pytest.mark.parametrize("enabled", [True, False])
async def test_busy_group_yields_and_resumes_after_rest(
    made: list[Rig],
    tmp_path: Path,
    enabled: bool,
) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=enabled, fatigue_batch_seconds=0)
    rig.record_deliveries(4)

    def group_message(text: str, *, mentioned: bool = False) -> None:
        assert rig.heartbeat.submit(
            Perception(
                CHANNEL,
                "member",
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                MessageRoute("bot", "group", "room", text),
                mentioned=mentioned,
            )
        )

    group_message("路过闲聊")
    await rig.beat()
    assert rig.heartbeat.is_thinking is not enabled
    assert not rig.heartbeat._unanswered
    await rig.settle()
    group_message("点名来信", mentioned=True)
    await rig.beat()
    assert rig.heartbeat.is_thinking
    await rig.settle()
    rig.clock.advance(timedelta(minutes=8))
    group_message("下一轮闲聊")
    await rig.beat()
    assert rig.heartbeat.is_thinking
    await rig.settle()


# ---------- 压力：自检 ----------


async def test_high_stress_triggers_one_self_check_that_names_the_facts(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.say("你好")
    await rig.heartbeat.beat()
    await rig.settle()  # 先有过一次对话，自检才知道告诉谁
    rig.sent.clear()
    rig.record_calls(12, succeeded=False)  # 12/20 = 60%，刚好偏高

    await rig.heartbeat.beat()
    await rig.heartbeat.beat()  # 第二拍不会再发

    [record] = rig.records(EVENT_SELF_CHECK)
    assert record.visibility is VisibilityScope.PRIVATE
    assert "压力偏高" in record.content
    assert "失败了 12 次" in record.content
    assert "模型服务 503" in record.content
    assert "排队" not in record.content
    assert "backlog" not in record.metadata
    [notice] = rig.notices()
    assert notice.content == record.content


async def test_self_check_fires_again_only_after_stress_has_eased(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.record_calls(12, succeeded=False)
    await rig.heartbeat.beat()
    assert len(rig.records(EVENT_SELF_CHECK)) == 1

    rig.record_calls(20)  # 最近 20 次全成功，压力回到 0
    await rig.heartbeat.beat()
    rig.record_calls(12, succeeded=False)
    await rig.heartbeat.beat()

    assert len(rig.records(EVENT_SELF_CHECK)) == 2


async def test_a_backlog_of_messages_alone_does_not_raise_stress(
    made: list[Rig], tmp_path: Path
) -> None:
    # D153：消息多只是队列和注意力的事，不进入压力。
    rig = make_rig(made, tmp_path)
    rig.organs.gate = asyncio.Event()  # 模型很慢：后面的消息只能排队
    rig.say("第 0 条")
    await rig.heartbeat.beat()
    for index in range(1, 6):
        rig.say(f"第 {index} 条")
    await rig.heartbeat.beat()

    assert rig.records(EVENT_SELF_CHECK) == []

    rig.organs.gate.set()
    await rig.settle()


async def test_disabled_stress_never_self_checks(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, stress_enabled=False)
    rig.record_calls(20, succeeded=False)
    await rig.heartbeat.beat()
    assert rig.records(EVENT_SELF_CHECK) == []


async def test_self_check_is_recorded_even_with_nobody_to_tell(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path)
    rig.record_calls(20, succeeded=False)
    await rig.heartbeat.beat()
    assert len(rig.records(EVENT_SELF_CHECK)) == 1
    assert rig.notices() == []


# ---------- 压力：回复做法降一档（D70） ----------


def last_strategy(rig: Rig) -> dict[str, Any]:
    replies = [r for r in rig.records(EVENT_MESSAGE) if r.actor_type.value == "me"]
    return replies[-1].metadata["strategy"]


async def test_high_stress_lowers_the_reply_approach_by_one_tier(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=False)
    rig.record_calls(12, succeeded=False)  # 压力 60%，偏高
    rig.say("你好")
    await rig.heartbeat.beat()
    await rig.settle()

    strategy = last_strategy(rig)
    assert strategy["energy_tier"] == "不限"  # 精力读数没变，不会让人以为钱不够
    assert strategy["stress_lowered"] is True
    assert strategy["model_preference"] == "便宜一档"  # 按节省档做
    assert "压力偏高" in dialogue_text(rig.organs.requests[-1])


async def test_lowered_tier_recovers_only_after_stress_eases_below_half(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=False)
    rig.record_calls(12, succeeded=False)
    await rig.heartbeat.beat()
    rig.record_calls(5)  # 最近 20 次里还有 7 次失败：35%，低于偏高线但高于一半（30%）
    rig.say("在吗")
    await rig.heartbeat.beat()
    await rig.settle()
    assert last_strategy(rig)["stress_lowered"] is True

    rig.record_calls(20)  # 全成功，压力 0
    rig.say("还在吗")
    await rig.heartbeat.beat()
    await rig.settle()
    assert last_strategy(rig)["stress_lowered"] is False


async def test_stress_lowering_can_be_switched_off(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=False, stress_lowers_tier=False)
    rig.record_calls(12, succeeded=False)
    rig.say("你好")
    await rig.heartbeat.beat()
    await rig.settle()

    assert last_strategy(rig)["stress_lowered"] is False
    assert len(rig.records(EVENT_SELF_CHECK)) == 1  # 自检照常


# ---------- 睡眠：夜里放慢、停机时长 ----------


async def test_beats_slow_down_at_night_and_not_by_day(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, start=NIGHT)
    await rig.heartbeat.beat()
    assert await rig.heartbeat.seconds_until_next_beat() == NIGHT_TICK

    rig.clock.advance(timedelta(hours=5))  # 08:00，不是夜里了
    await rig.heartbeat.beat()
    assert await rig.heartbeat.seconds_until_next_beat() == TICK


async def test_disabled_sleep_keeps_the_normal_rhythm_at_night(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, start=NIGHT, sleep_enabled=False)
    await rig.heartbeat.beat()
    assert await rig.heartbeat.seconds_until_next_beat() == TICK


async def test_night_never_makes_beats_faster_than_the_day_rhythm(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, start=NIGHT, night_tick_interval_seconds=1.0)
    await rig.heartbeat.beat()
    assert await rig.heartbeat.seconds_until_next_beat() == TICK


async def test_a_new_message_wakes_the_heartbeat_at_night(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, start=NIGHT)
    await rig.heartbeat.beat()
    rig.say("夜里好")
    # 夜里定时拍很慢（5 分钟），但 submit 会叫醒等待中的心跳，这里不会等到超时。
    await asyncio.wait_for(rig.heartbeat._wait_for_next_beat(), timeout=1.0)


async def test_downtime_reaches_the_reply_context_only_while_sleep_is_enabled(
    made: list[Rig], tmp_path: Path
) -> None:
    awake = make_rig(made, tmp_path / "on")
    awake.say("在吗")
    await awake.beat()
    assert "停机期间" in dialogue_text(awake.organs.requests[0])

    ignoring = make_rig(made, tmp_path / "off", sleep_enabled=False)
    ignoring.say("在吗")
    await ignoring.beat()
    assert "停机期间" not in dialogue_text(ignoring.organs.requests[0])


# ---------- 状态呈现：身体摘要进系统上下文（1.5） ----------


async def test_reply_context_carries_the_body_state_matching_the_ledger(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, monthly_token_limit=3_000_000)
    rig.record_deliveries(6)
    rig.record_calls(120)
    rig.record_calls(3, succeeded=False)
    rig.say("你现在怎么样？")
    await rig.beat()
    rig.clock.advance(timedelta(seconds=BATCH_SECONDS))  # 疲劳偏高，先攒了一会儿
    await rig.beat()

    context = dialogue_text(rig.organs.requests[0])
    assert "【身体状态】" in context
    assert "6 轮" in context
    assert "疲劳 100%（偏高）" in context
    assert "失败了 3 次" in context
    assert "模型服务 503" in context
    assert "已用 1,845" in context  # 123 次 × 15 个 token，和账本一致
    assert "不要夸大" in context


async def test_reply_context_has_no_body_state_when_the_switch_is_off(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, state_in_prompt_enabled=False)
    rig.say("你现在怎么样？")
    await rig.beat()
    assert "【身体状态】" not in dialogue_text(rig.organs.requests[0])


async def test_reply_context_omits_a_signal_that_is_switched_off(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, fatigue_enabled=False)
    rig.say("你现在怎么样？")
    await rig.beat()
    context = dialogue_text(rig.organs.requests[0])
    assert "疲劳" not in context
    assert "压力" in context


@pytest.mark.parametrize("enabled", [False, True])
async def test_status_summary_reports_current_activity_and_enabled_signals(
    made: list[Rig],
    tmp_path: Path,
    enabled: bool,
) -> None:
    rig = make_rig(
        made,
        tmp_path,
        fatigue_enabled=enabled,
        boredom_enabled=enabled,
        flow_enabled=enabled,
        emotion_expression_coupling_enabled=enabled,
    )
    await rig.heartbeat.beat()
    summary = await rig.heartbeat.async_describe_state()
    if enabled:
        assert "疲劳 0%" in summary and "全局无聊值 0%" in summary and "会话心流 0%" in summary
    else:
        assert "疲劳已关闭" in summary and "全局无聊值已关闭" in summary
        assert "会话心流已关闭" in summary and "表达节奏调节已关闭" in summary
    assert all(removed not in summary for removed in ("社交需求", "昼夜活力", "会话厌倦"))
