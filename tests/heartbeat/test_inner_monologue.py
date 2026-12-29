"""D297 独白只在显式工具参数和私有参考中流转。"""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common.clock import ManualClock
from aureus.heartbeat.events import EVENT_INNER_MONOLOGUE
from aureus.heartbeat.language_runner import trimmed_learning_sample
from aureus.heartbeat.monologue import GlobalMonologueBuffer, InnerMonologueEntry
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_judging_flow import NOW
from tests.prompt_assertions import dialogue_text


def test_global_monologue_buffer_keeps_latest_three_across_conversations() -> None:
    buffer = GlobalMonologueBuffer()
    for number, label in enumerate(("群·甲", "私聊", "群·乙", "网页")):
        buffer.push(InnerMonologueEntry(str(number), NOW, label, "tool", "我先看看。"))
    assert [entry.conversation_label for entry in buffer.recent(NOW, max_age_seconds=7200)] == [
        "私聊",
        "群·乙",
        "网页",
    ]


@pytest.mark.parametrize("reply_event_id", [1, 4])
def test_recent_monologue_reserves_one_slot_for_current_reply(reply_event_id: int) -> None:
    buffer = GlobalMonologueBuffer()
    for number in range(1, 5):
        buffer.push(InnerMonologueEntry(str(number), NOW, "网页", "tool", "我先看看。", number))
    recent = buffer.recent(NOW, max_age_seconds=7200, reply_event_id=reply_event_id)
    assert [entry.event_id for entry in recent] == ([3, 4] if reply_event_id == 1 else [2, 3])


def test_monologue_expires_by_fake_clock_and_recovers_from_timeline(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(tmp_path / "timeline.db", clock)
    timeline.open()
    try:
        for number in range(4):
            timeline.append(
                EVENT_INNER_MONOLOGUE,
                "我先看看。",
                ActorType.ME,
                metadata={
                    "turn_id": str(number),
                    "conversation_label": "网页",
                    "action_kind": "tool",
                },
            )
            clock.advance(timedelta(minutes=1))
        buffer = GlobalMonologueBuffer()
        buffer.restore(timeline, clock.now(), max_age_seconds=180)
        assert [entry.turn_id for entry in buffer.recent(clock.now(), max_age_seconds=180)] == [
            "1",
            "2",
            "3",
        ]
        clock.advance(timedelta(minutes=3))
        assert buffer.format_for_replyer(clock.now(), max_age_seconds=180) == ""
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_planner_tool_reply_stop_all_emit_monologue_and_enter_replyer(tmp_path, monkeypatch):
    env = Env(tmp_path)
    rig, _, _ = env.build([], agenda_enabled=False)
    original = env.organs.call
    next_action = iter(
        (
            ToolCall(
                "reply",
                "1",
                {"monologue": "我想简单问候。", "length": "短"},
            ),
            ToolCall("stop", "2", {"monologue": "我先安静听着。"}),
            ToolCall("reply", "3", {"monologue": "我想再说一句。"}),
        )
    )

    async def call(request):
        if request.organ_id != "planner":
            return await original(request)
        return OrganResponse("planner", "忽略的普通输出", tool_calls=(next(next_action),))

    monkeypatch.setattr(env.organs, "call", call)
    try:
        for text in ("你好。", "先这样。", "我回来了。"):
            await rig.exchange(text)
        reply = [request for request in env.organs.requests if request.organ_id == "replyer"][-1]
        text = dialogue_text(reply)
        assert "没有说出口，不要直接复述或念出来" in text
        records = rig.timeline.query(TimelineQuery(event_type=EVENT_INNER_MONOLOGUE))
        assert [row.metadata["action_kind"] for row in records] == ["reply", "stop", "reply"]
        positions = [text.index(row.content) for row in records]
        assert positions == sorted(positions)
        history = rig.heartbeat._conversation.chat_history
        for row in records:
            assert row.visibility is VisibilityScope.PRIVATE
            assert await history.project(row) is None
            assert trimmed_learning_sample(row) is None
            assert text.count(row.content) >= 1
        assert "忽略的普通输出" not in text
    finally:
        await rig.heartbeat.shut_down()
        env.close()


@pytest.mark.asyncio
async def test_query_and_wait_emit_only_explicit_valid_monologues():
    calls = iter(
        (
            ToolCall("query_memory", "1", {"keywords": ["月亮"], "monologue": "让我查一下。"}),
            ToolCall("wait", "2", {"seconds": 5, "monologue": "我想再等等。"}),
        )
    )
    recorded = []

    async def planner(_request):
        return OrganResponse("planner", "隐藏字段不使用", tool_calls=(next(calls),))

    async def retrieve(words, _limit):
        return "得到记忆", words

    async def record(kind, text):
        recorded.append((kind, text))
        return None

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "输入"),
        planner_tools(PlannerToolOptions(recall=True, chat_rechecks=True)),
        planner,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        record_monologue=record,
    )
    assert plan is not None and plan.wait_seconds == 5
    assert recorded == [("tool", "让我查一下。"), ("wait", "我想再等等。")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"monologue": "等候回复。"},
        {"monologue": "我" * 200},
        {"monologue": ""},
        {"monologue": None},
        {},
    ],
)
async def test_subjectless_long_and_missing_monologue_still_reply(fields):
    recorded = []

    async def planner(_request):
        call = ToolCall("reply", "1", fields)
        return OrganResponse("planner", "", tool_calls=(call,))

    async def unexpected(*_args):
        pytest.fail("回复无需查询")

    async def record(action, text):
        recorded.append((action, text))
        return 1

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "输入"),
        planner_tools(),
        planner,
        PlannerOperations(retrieve=unexpected),
        record_monologue=record,
    )
    text = fields.get("monologue")
    assert plan is not None and plan.should_reply and plan.monologue == (text or "")
    assert recorded == ([] if text is None else [("reply", text)])
