"""Exercise D498 through real QQ window transitions and delivery receipts."""

from pathlib import Path
from typing import cast

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, InitiativeConfig
from aureus.heartbeat import OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_REPLY_DELIVERY_FAILED
from aureus.heartbeat.perception import MessageRoute
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_autonomous_inbox import _lobby_beats
from tests.heartbeat.test_inbox_attention import _no_names
from tests.heartbeat.test_initiative_lobby import _seed
from tests.heartbeat.test_judging_flow import CALENDAR
from tests.heartbeat.test_lobby_release_h05 import _drive_natural_wakeup
from tests.heartbeat.test_proactive_entry_identity import (
    BOT_QQ,
    FRIEND_QQ,
    GROUP_KEY,
    ProactiveOrgans,
    _make_env,
)
from tests.heartbeat.test_residence import finish_round, immediate_config
from tests.heartbeat.test_tired_reminder import _raise_fatigue


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fatigued", "allow_groups", "fresh"),
    [
        pytest.param(False, True, False, id="ordinary-outreach"),
        pytest.param(False, False, False, id="ordinary-denied"),
        pytest.param(True, True, False, id="tired-outreach"),
        pytest.param(True, False, False, id="tired-denied"),
        pytest.param(True, False, True, id="tired-fresh-inbound"),
    ],
)
async def test_confirm_reply_then_visit_another_group(
    tmp_path: Path, allow_groups: bool, fatigued: bool, fresh: bool
) -> None:
    source = "111222"
    destination = GROUP_KEY.recipient_id

    async def groups() -> list[tuple[str, str]]:
        return [(source, "甲群"), (destination, "乙群")]

    expected_send = allow_groups or fresh
    actions = iter(
        (
            ToolCall("reply", "ack", {"monologue": "先回应请求"}),
            ToolCall("leave_conversation", "leave", {}),
            ToolCall("qq_list_conversations", "list", {"kind": "group"}),
            ToolCall(
                "enter_conversation",
                "enter",
                {"platform": "qq", "kind": "group", "recipient_id": destination},
            ),
            ToolCall("reply", "greet", {"monologue": "向乙群问好"}),
            *((ToolCall("stop", "finish-greeting", {}),) if expected_send else ()),
            ToolCall("qq_list_conversations", "independent", {}),
            ToolCall("stop", "done", {}),
        )
    )
    responses = iter(("收到", "大家好"))

    class SwitchGroups(ProactiveOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            if request.context["task"] == "reply":
                return OrganResponse("replyer", next(responses))
            return OrganResponse("planner", "", tool_calls=(next(actions),))

    env = _make_env(
        tmp_path,
        organs=SwitchGroups(),
        config=immediate_config(
            split_reply_enabled=False, inbox_stale_message_seconds=300, lobby_idle_wakeup_minutes=1
        ),
        initiative=InitiativeConfig(enabled=True, allow_groups=allow_groups),
    )
    heart = env.heartbeat
    sent = cast(list[OutgoingMessage], env.sent)
    requests = env.organs.requests
    try:
        if fatigued:
            heart._body = Body(
                BodyConfig(), None, env.ledger, env.clock, CALENDAR, timeline=env.timeline
            )
        heart._navigation.register_qq(BOT_QQ, groups, _no_names)
        # A fresh, unmentioned message supports a direct reply. A stale one requires D437.
        _seed(env, GROUP_KEY, 60 if fresh else 7200)
        incoming = env.inbox.add(
            Perception(
                "qq",
                FRIEND_QQ,
                "请去乙群问好",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute(BOT_QQ, "group", source, "request"),
                mentioned=True,
            ),
            conversation_name="甲群",
        )
        assert incoming is not None
        heart.on_inbox_message(incoming)
        await finish_round(heart)
        [ack] = sent
        assert ack.route and ack.route.recipient_id == source and ack.content == "收到"
        if fatigued:
            _raise_fatigue(heart)
        await heart.beat()
        if fatigued:
            assert heart._reading and heart._reading.fatigue.high
        assert [r.context["task"] for r in requests] == ["plan", "reply"]
        assert ack.confirm_delivery
        ack.confirm_delivery()
        await _lobby_beats(heart)

        initial, _, resumed, lobby, directory, target, _ = requests
        reply = next(tool for tool in initial.tools if tool.name == "reply")
        assert "after_reply" not in reply.parameters["properties"]
        assert "群聊「甲群」" in resumed.prompt
        [acknowledged] = resumed.tool_history
        assert acknowledged.calls[0].call_id == "ack"
        assert "回复已送达" in acknowledged.results[0].content
        assert lobby.context["task"] == "lobby"
        assert "qq 未读" in lobby.prompt and "暂停自主翻阅" not in lobby.prompt
        page = directory.prompt.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]
        assert f"乙群 [group] ({destination})" in page
        assert directory.tool_history[-1].calls[0].call_id == "list"
        assert directory.tool_history[-1].results[0].content == "已打开页面，内容见当前页面信息。"
        assert "群聊「乙群」" in target.prompt
        assert "上一条回复已送达" not in target.prompt.split("【本轮触发原因】")[1]
        assert [call.call_id for step in target.tool_history for call in step.calls] == [
            "ack",
            "leave",
            "list",
            "enter",
        ]
        assert heart._initiative.state.contacts_today == 0
        if expected_send:
            _, greeting = sent
            assert greeting.route and greeting.route.recipient_id == destination
            assert greeting.content == "大家好" and greeting.confirm_delivery
            greeting.confirm_delivery()
        else:
            [blocked] = env.timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERY_FAILED))
            assert "主动联系条件未满足" in blocked.content
        await _lobby_beats(heart, 2)
        assert len(requests) == 7 + int(expected_send)
        if expected_send:
            review = requests[-1]
            assert "群聊「乙群」" in review.prompt
            assert review.tool_history[-1].calls[-1].call_id == "greet"
            assert "回复已送达" in review.tool_history[-1].results[-1].content
        assert heart._navigation.pending_entry is heart._navigation.continuation is None
        assert len(sent) == 1 + int(expected_send)
        assert heart._initiative.state.contacts_today == int(allow_groups and not fresh)
        if fatigued:
            await _drive_natural_wakeup(heart, env.clock)
            assert heart._reading and heart._reading.fatigue.high
            independent, denied = requests[7 + int(expected_send) :]
            assert not independent.tool_history and "暂停自主翻阅" in independent.prompt
            assert "不能自主翻阅" in denied.tool_history[-1].results[0].content
            assert len(sent) == 1 + int(expected_send)
    finally:
        await heart.shut_down()
        env.close_sync()
