"""规划流程的测试（路线图 1.6，D59）。

各档位先规划，只有明确建议回复才调用回复器。
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import (
    EVENT_MESSAGE,
    EVENT_REPLY_DECLINED,
    EVENT_REPLY_REFERENCE,
    Heartbeat,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.heartbeat.planner_arguments import MISSING_TOOL_CALLS_FEEDBACK
from aureus.identity import Identity
from aureus.organs import (
    CallAttempt,
    CallPurpose,
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolCall,
    assemble_messages,
)
from aureus.safety import BudgetExceededError, EmergencyStop, Ledger, PermissionChecker
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
CALENDAR = BudgetCalendar(UTC)
CHANNEL = "terminal"
# 本月上限 140 万，本月还剩 14 天，所以今日额度正好 10 万 token。
MONTHLY_LIMIT = 1_400_000
PLAN = '{"reply": true, "intent": "安慰一下，问问细节", "length": "短", "reason": "对方难过"}'
DECLINE = '{"reply": false, "reason": "对方只是说了晚安"}'
REVISED_PLAN = '{"reply": true, "intent": "自然地问后来呢", "reason": "还有话想聊"}'
REVIEW_REASON = "原计划太像系统通知，改用简短口语"


class ScriptedOrgans:
    """按器官名分别给出预设的结果或异常，并记下每次收到的请求。"""

    def __init__(
        self,
        planner: list[str | BaseException],
        replyer: list[str | BaseException | Callable[[OrganRequest], str]],
    ) -> None:
        self.outcomes: dict[str, list[str | BaseException | Callable[[OrganRequest], str]]] = {
            "planner": list(planner),
            "replyer": replyer,
        }
        self.requests: list[OrganRequest] = []

    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        outcome = self.outcomes[request.organ_id].pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        if callable(outcome):
            outcome = outcome(request)
        from tests.planner_fixtures import plan_response

        if request.context.get("task") == "plan":
            return plan_response(request, outcome)
        return OrganResponse(organ_id=request.organ_id, suggestion=outcome)


@dataclass
class Rig:
    ledger: Ledger
    timeline: TimelineDatabase
    organs: ScriptedOrgans
    heartbeat: Heartbeat
    sent: list[OutgoingMessage] = field(default_factory=list)

    async def exchange(self, content: str) -> None:
        """用户说一句：跳一拍开始想，等想完，再跳一拍把结果处理掉。"""
        assert self.heartbeat.submit(
            Perception(
                channel=CHANNEL,
                sender_id="local",
                content=content,
                visibility=VisibilityScope.USER_ONLY,
                trust=TrustLevel.VERIFIED_USER,
            )
        )
        await self.heartbeat.beat()
        await self.heartbeat.wait_for_thought()
        await self.heartbeat.beat()

    def records(self, event_type: str) -> list[TimelineRecord]:
        return list(self.timeline.query(TimelineQuery(event_type=event_type, limit=100)))

    def organ_ids(self) -> list[str]:
        return [request.organ_id for request in self.organs.requests]

    def my_messages(self) -> list[TimelineRecord]:
        return [r for r in self.records(EVENT_MESSAGE) if r.actor_type is ActorType.ME]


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
    used_today: int = 0,
    planner: list[str | BaseException] | None = None,
    replyer: list[str | BaseException | Callable[[OrganRequest], str]] | None = None,
    sink: Callable[[OutgoingMessage], None] | None = None,
    **heartbeat: Any,
) -> Rig:
    clock = ManualClock(NOW)
    db_path = tmp_path / "aureus.db"
    ledger = Ledger(db_path, clock, calendar=CALENDAR)
    timeline = TimelineDatabase(db_path, clock)
    ledger.open()
    timeline.open()
    if used_today:
        attempt = CallAttempt("m", "p", prompt_tokens=used_today, completion_tokens=0)
        ledger.record("replyer", [attempt])
    emergency_stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = ScriptedOrgans(planner or [PLAN], replyer or ["好的。"])
    beating = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(
            {
                "facts": {"name": "小绿", "birthday": "2008-01-01"},
                "user": {"name": "阿明"},
                "persona": {
                    "immutable": "温和。",
                    "behavior_style": "少打断。",
                    "expression_style": "句子短。",
                },
            }
        ),
        config=HeartbeatConfig(**heartbeat),
        permissions=PermissionChecker(emergency_stop),
        emergency_stop=emergency_stop,
        timezone=UTC,
        body=Body(BodyConfig(), MONTHLY_LIMIT, ledger, clock, CALENDAR, timeline=timeline),
    )
    rig = Rig(ledger, timeline, organs, beating)
    beating.attach_channel(CHANNEL, sink or rig.sent.append)
    beating.wake_up()
    made.append(rig)
    return rig


@pytest.mark.parametrize(
    ("used_today", "expected"), [(0, 18), (70_000, 8), (90_000, 3), (100_000, 3)]
)
async def test_context_message_limit_follows_the_current_energy_tier(
    made: list[Rig], tmp_path: Path, used_today: int, expected: int
) -> None:
    rig = make_rig(
        made,
        tmp_path,
        used_today=used_today,
        recent_message_limit=18,
        saving_message_limit=8,
        low_message_limit=3,
    )
    assert rig.heartbeat.context_message_limit() == 18  # 第一拍之前还没有身体读数。
    await rig.heartbeat.beat()
    count = rig.timeline.count_records()
    assert rig.heartbeat.context_message_limit() == expected
    assert rig.timeline.count_records() == count


@pytest.mark.parametrize("history_enabled", [True, False])
async def test_normal_tier_replies_with_monologue_even_when_history_is_off(
    made: list[Rig], tmp_path: Path, history_enabled: bool
) -> None:
    def respond(request: OrganRequest) -> str:
        assert "我想安慰一下，问问细节" in dialogue_text(request)
        return "先别太难过，面试时发生了什么？"

    rig = make_rig(made, tmp_path, inner_monologue_enabled=history_enabled, replyer=[respond])
    await rig.exchange("今天面试被拒了")

    assert rig.organ_ids() == ["planner", "replyer"]
    planner, replyer = rig.organs.requests
    assert all(r.purpose is CallPurpose.USER_REPLY for r in rig.organs.requests)
    assert planner.model_preference is ModelPreference.PREFERRED
    assert "# Using your tools" in planner.system_context
    assert "先判断对方是否在对你说话，再考虑是否回复以及说话的方式。" in planner.system_context
    [reply_tool] = [tool for tool in planner.tools if tool.name == "reply"]
    assert "monologue" in reply_tool.parameters["required"]
    assert "reply_reference" not in reply_tool.parameters["properties"]
    assert "intent" not in reply_tool.parameters["properties"]
    assert "reply_reference" not in planner.prompt
    assert "【本次回复的内心独白】" in dialogue_text(replyer)
    assert "按这个意思自然说出来" in dialogue_text(replyer)
    assert dialogue_text(replyer).count("我想安慰一下，问问细节") == 1
    rendered = str(assemble_messages(replyer))
    assert "是否在对你说话" not in rendered
    assert "回复信息参考" not in rendered
    assert "规划器的回复理由" not in rendered
    [planning] = rig.records(EVENT_REPLY_REFERENCE)
    history = rig.records(EVENT_INNER_MONOLOGUE)
    if history_enabled:
        [entry] = history
        assert planning.metadata["reply_monologue_event_id"] == entry.id
        assert entry.visibility is VisibilityScope.PRIVATE
        assert entry.content not in str(planning.metadata) + planning.content
    else:
        assert history == []
        assert "reply_monologue_event_id" not in planning.metadata
    assert "长度：一两句话。" in replyer.prompt
    # 规划器看四层人设；回复器不看行为风格：什么时候开口、怎么回应已经由规划器定了。
    assert "【行为风格】" in planner.system_context
    assert "【行为风格】" not in replyer.system_context
    assert "【表达风格】" in replyer.system_context
    [reply] = rig.my_messages()
    assert reply.content == "先别太难过，面试时发生了什么？"
    assert [item.content for item in rig.sent] == [reply.content]
    assert reply.metadata["plan"]["intent"] == ""
    assert "addressed_to_me" not in reply.metadata["plan"]
    assert reply.metadata["strategy"]["plan_first"] is True
    assert [m.kind for m in rig.sent] == [MessageKind.REPLY]


def review_reply(form: str) -> Callable[[OrganRequest], str]:
    def respond(request: OrganRequest) -> str:
        match = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
        assert match is not None
        sentinel = match.group(1)
        assert "【本次回复的内心独白】" in dialogue_text(request)
        assert f"</{sentinel}>" in request.prompt
        return form.format(sentinel=sentinel, reason=REVIEW_REASON)

    return respond


@pytest.mark.parametrize("closing_prefix", ["", "\\"])
async def test_review_reason_returns_only_to_planner_then_sends_rewrite(
    made: list[Rig], tmp_path: Path, closing_prefix: str
) -> None:
    suggestions = []
    reject = review_reply("<{sentinel}>{reason}" + closing_prefix + "</{sentinel}>")

    def initial(request: OrganRequest) -> str:
        snapshot = rig.heartbeat.live_round_snapshot()
        assert snapshot is not None
        suggestions.append(snapshot["suggestion"])
        return reject(request)

    def revised(request: OrganRequest) -> str:
        snapshot = rig.heartbeat.live_round_snapshot()
        assert snapshot is not None
        suggestions.append(snapshot["suggestion"])
        return "后来呢"

    rig = make_rig(
        made,
        tmp_path,
        planner=[PLAN, REVISED_PLAN],
        replyer=[initial, revised],
    )
    await rig.exchange("今天面试被拒了")

    assert rig.organ_ids() == ["planner", "replyer", "planner", "replyer"]
    first_plan, first_reply, second_plan, second_reply = rig.organs.requests
    assert first_plan.context["in_reply_to"] == second_plan.context["in_reply_to"]
    assert REVIEW_REASON in second_plan.prompt
    assert "我想安慰一下，问问细节" in second_plan.prompt
    assert all(
        REVIEW_REASON not in message["content"]
        for request in (first_plan, first_reply, second_reply)
        for message in assemble_messages(request)
    )
    assert dialogue_text(second_reply).count("我想自然地问后来呢") == 1
    assert "我想安慰一下，问问细节" in dialogue_text(second_reply)
    [record] = rig.my_messages()
    assert record.content == "后来呢"
    assert record.metadata["plan"]["intent"] == ""
    assert [(item.kind, item.content) for item in rig.sent] == [(MessageKind.REPLY, "后来呢")]
    [planning] = rig.records(EVENT_REPLY_REFERENCE)
    assert [item["monologue"] for item in suggestions] == [
        "我想安慰一下，问问细节",
        "我想自然地问后来呢",
    ]
    first_entry, revised_entry = rig.records(EVENT_INNER_MONOLOGUE)
    assert planning.metadata["reply_monologue_event_id"] == revised_entry.id
    assert revised_entry.metadata["turn_id"] == first_entry.metadata["turn_id"]
    assert revised_entry.content not in str(planning.metadata) + planning.content
    assert suggestions[-1]["reason"] == "还有话想聊"
    assert REVIEW_REASON not in str(suggestions)
    [delivered] = rig.records(EVENT_REPLY_DELIVERED)
    assert planning.metadata["round_id"] == delivered.metadata["round_id"]
    assert delivered.metadata["segment"] == 1
    assert delivered.content == "后来呢"
    assert any(action["action"] == "review" for action in planning.metadata["actions"])
    assert REVIEW_REASON not in str(planning.metadata)


@pytest.mark.parametrize(("elapsed", "escalate"), [(29.999, 2), (30.0, 2), (30.0, 3), (30.001, 2)])
async def test_review_clock_and_escalation_at_final_veto(
    made: list[Rig], tmp_path: Path, elapsed: float, escalate: int
) -> None:
    reject = review_reply("<{sentinel}>{reason}</{sentinel}>")

    def delayed_veto(request: OrganRequest) -> str:
        clock = rig.heartbeat._clock
        assert isinstance(clock, ManualClock)
        clock.advance(timedelta(seconds=elapsed))
        return reject(request)

    rig = make_rig(
        made,
        tmp_path,
        planner=[PLAN, REVISED_PLAN, REVISED_PLAN],
        replyer=[reject, delayed_veto, "后来呢"],
        reply_review_window_seconds=30,
        reply_review_max_vetoes=2,
        reply_review_escalate_at=escalate,
    )
    await rig.exchange("今天面试被拒了")
    assert rig.organ_ids() == ["planner", "replyer"] * (3 if elapsed <= 30 else 2)
    if elapsed > 30:
        assert not rig.sent
        return
    final_plan, final_reply = rig.organs.requests[-2:]
    assert ("最简答复或选择结束" in final_plan.prompt) is (escalate == 2)
    assert not re.search(r"<reply_review_[0-9a-f]{32}>", final_reply.prompt)
    assert [item.content for item in rig.sent] == ["后来呢"]


async def test_round_keeps_reference_but_no_sent_text_when_channel_refuses(
    made: list[Rig],
    tmp_path: Path,
) -> None:
    def refuse(message: OutgoingMessage) -> None:
        assert message.kind is MessageKind.REPLY
        raise OSError("合成通道故障")

    rig = make_rig(made, tmp_path, sink=refuse)
    await rig.exchange("在吗")

    [planning] = rig.records(EVENT_REPLY_REFERENCE)
    [failure] = rig.records(EVENT_REPLY_DELIVERY_FAILED)
    assert failure.metadata["round_id"] == planning.metadata["round_id"]
    [entry] = rig.records(EVENT_INNER_MONOLOGUE)
    assert planning.metadata["reply_monologue_event_id"] == entry.id
    assert entry.content not in str(planning.metadata) + planning.content
    assert rig.records(EVENT_REPLY_DELIVERED) == []


@pytest.mark.parametrize("second_plan", [DECLINE, "坏格式", REVISED_PLAN])
async def test_low_energy_review_silence_or_repeat_rejection_does_not_send(
    made: list[Rig], tmp_path: Path, second_plan: str
) -> None:
    rejecting = review_reply("<{sentinel}>{reason}</{sentinel}>")
    rig = make_rig(
        made,
        tmp_path,
        used_today=90_000,
        planner=[PLAN, second_plan, DECLINE],
        replyer=[rejecting, rejecting],
    )
    await rig.exchange("今天面试被拒了")

    expected = ["planner", "replyer", "planner"]
    if second_plan == "坏格式":
        expected.append("planner")
        assert MISSING_TOOL_CALLS_FEEDBACK not in rig.organs.requests[2].prompt
        assert rig.organs.requests[3].prompt.count(MISSING_TOOL_CALLS_FEEDBACK) == 1
    if second_plan == REVISED_PLAN:
        expected.extend(("replyer", "planner"))
    assert rig.organ_ids() == expected
    assert all(call.model_preference is ModelPreference.CHEAPEST for call in rig.organs.requests)
    assert REVIEW_REASON in rig.organs.requests[2].prompt
    assert rig.sent == rig.my_messages() == []


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        ("任务已提交。<{sentinel}>{reason}</{sentinel}>", ["任务已提交。"]),
        ("<{sentinel}>普通正文", ["普通正文"]),
        ("<{sentinel}></{sentinel}>", []),
        ("普通{{sentinel}}正文", ["普通正文"]),
    ],
)
async def test_review_markers_only_remove_wrapped_reasons_and_loose_tags(
    made: list[Rig], tmp_path: Path, form: str, expected: list[str]
) -> None:
    rig = make_rig(made, tmp_path, replyer=[review_reply(form)])
    await rig.exchange("今天面试被拒了")

    assert rig.organ_ids() == ["planner", "replyer"]
    assert [message.content for message in rig.sent] == expected
    assert [record.content for record in rig.my_messages()] == expected


@pytest.mark.parametrize(
    ("incoming", "plan", "expected"),
    [
        (
            "小绿，雨还没停吗？",
            '{"reply": true, "intent": "告诉对方还在下雨，提醒带伞", '
            '"length": "短", "reason": "对方点名问天气"}',
            ["还下着呢，记得带伞"],
        ),
        ("晚安，大家散了吧。", DECLINE, []),
    ],
)
async def test_group_prompt_keeps_speaker_persona_and_silence(
    made: list[Rig], tmp_path: Path, incoming: str, plan: str, expected: list[str]
) -> None:
    rig = make_rig(made, tmp_path, planner=[plan], replyer=[*expected])
    rig.timeline.append(
        EVENT_MESSAGE, "门外还在下。", ActorType.PERSON, "小雨", VisibilityScope.GROUP
    )
    assert rig.heartbeat.submit(
        Perception(
            CHANNEL, "group-member", incoming, VisibilityScope.GROUP, TrustLevel.VERIFIED_CONTACT
        )
    )
    await rig.heartbeat.beat()
    await rig.heartbeat.wait_for_thought()
    await rig.heartbeat.beat()

    plan_messages = assemble_messages(rig.organs.requests[0])
    assert "小雨：门外还在下。" in plan_messages[1]["content"]
    assert "group-member：" + incoming in plan_messages[1]["content"]
    assert "我是小绿。" in plan_messages[0]["content"]
    assert "少打断。" in plan_messages[0]["content"]
    assert "不要向对方透露" in plan_messages[0]["content"]
    assert [item.content for item in rig.sent if item.kind is MessageKind.REPLY] == expected
    if expected:
        replyer_messages = assemble_messages(rig.organs.requests[1])
        assert "句子短。" in replyer_messages[0]["content"]
        assert "少打断。" not in replyer_messages[0]["content"]
        assert "不要加名字或时间前缀" in replyer_messages[0]["content"]
    else:
        assert rig.organ_ids() == ["planner"]


@pytest.mark.parametrize(
    "planner_outcome",
    [
        "随便聊聊",
        '{"reply": "no"}',
        OrganCallError("planner", ["小：超时"]),
        RuntimeError("bug"),
    ],
)
async def test_a_broken_planner_keeps_silent(
    made: list[Rig], tmp_path: Path, planner_outcome: str | BaseException
) -> None:
    attempts = 3 if isinstance(planner_outcome, str) else 1
    rig = make_rig(made, tmp_path, planner=[planner_outcome] * attempts)
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner"] * attempts
    assert MISSING_TOOL_CALLS_FEEDBACK not in rig.organs.requests[0].prompt
    for request in rig.organs.requests[1:]:
        assert request.prompt.count(MISSING_TOOL_CALLS_FEEDBACK) == 1
    assert rig.sent == []
    assert rig.my_messages() == []


@pytest.mark.parametrize(
    ("calls", "invalid"),
    [
        ((ToolCall("reply", "synthetic_reply", {"length": "invalid"}),), False),
        ((), True),
    ],
)
async def test_unparsable_reply_tool_call_never_reaches_the_replyer(
    made: list[Rig], tmp_path: Path, calls: tuple[ToolCall, ...], invalid: bool
) -> None:
    """参数不合格或器官已判定整批损坏，都不能放行到回复器（3.15a 自检第 2 条）。"""
    rig = make_rig(made, tmp_path)

    async def broken_planner(request: OrganRequest) -> OrganResponse:
        rig.organs.requests.append(request)
        return OrganResponse(
            request.organ_id,
            PLAN,
            metadata={"tool_calls_invalid": invalid},
            tool_calls=calls,
        )

    rig.organs.call = broken_planner  # type: ignore[method-assign]
    await rig.exchange("在吗")

    assert set(rig.organ_ids()) == {"planner"}
    assert 1 <= len(rig.organ_ids()) <= 3
    assert rig.sent == []
    assert rig.my_messages() == []


async def test_a_planner_that_declines_leaves_a_private_record_and_one_line_of_notice(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, planner=[DECLINE])
    await rig.exchange("晚安")

    assert rig.organ_ids() == ["planner"]
    assert rig.my_messages() == []
    [declined] = rig.records(EVENT_REPLY_DECLINED)
    assert declined.visibility is VisibilityScope.PRIVATE
    assert "决定不回复" in declined.content
    assert rig.sent == []


async def test_a_gateway_rejection_of_the_planner_stops_before_the_replyer(
    made: list[Rig], tmp_path: Path
) -> None:
    rejection = BudgetExceededError("planner", "本月已用 10 token，达到上限 10")
    rig = make_rig(made, tmp_path, planner=[rejection])
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner"]
    [notice] = rig.sent
    assert notice.kind is MessageKind.NOTICE
    assert "达到上限" in notice.content


async def test_saving_tier_plans_and_uses_a_cheaper_shorter_reply(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(
        made, tmp_path, used_today=70_000, planner=['{"reply":true,"intent":"问好","length":"长"}']
    )
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner", "replyer"]
    planner, request = rig.organs.requests
    assert planner.model_preference is ModelPreference.CHEAPER
    assert request.model_preference is ModelPreference.CHEAPER
    assert "长度：三五句话。" in request.prompt
    assert "【行为风格】" in planner.system_context
    assert "精力 30%（节省档）" in dialogue_text(request)
    [reply] = rig.my_messages()
    assert reply.metadata["strategy"]["plan_first"] is True
    assert reply.metadata["plan"]["reply"] is True


async def test_low_tier_uses_the_cheapest_model_and_the_shortest_reply(
    made: list[Rig], tmp_path: Path
) -> None:
    rig = make_rig(made, tmp_path, used_today=90_000)  # 今日剩 10%
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner", "replyer"]
    planner, request = rig.organs.requests
    assert planner.model_preference is ModelPreference.CHEAPEST
    assert request.model_preference is ModelPreference.CHEAPEST
    assert "长度：一两句话。" in request.prompt
    assert rig.my_messages()[0].metadata["strategy"]["message_limit"] == 5


async def test_legacy_switch_cannot_bypass_planning(made: list[Rig], tmp_path: Path) -> None:
    rig = make_rig(made, tmp_path, planning_enabled=False)
    await rig.exchange("在吗")

    assert rig.organ_ids() == ["planner", "replyer"]
    assert rig.organs.requests[0].model_preference is ModelPreference.PREFERRED
