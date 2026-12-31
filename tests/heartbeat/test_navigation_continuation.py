"""通过实际心跳与送达回执验证大厅提示和发言续轮。"""

import asyncio
from pathlib import Path

import pytest

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, HormonesConfig, InitiativeConfig, MoodConfig
from aureus.heartbeat import OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.heartbeat.conversation_round import _Heard, _Thought
from aureus.heartbeat.events import EVENT_REPLY_DECLINED, EVENT_REPLY_REFERENCE
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, WEB_KEY
from aureus.heartbeat.navigation_enter import TERMINAL_KEY
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.hormones import HormoneKind, Hormones, HormoneTrigger
from aureus.mood import Mood
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig
from tests.heartbeat.test_residence import finish_round

pytestmark = pytest.mark.asyncio


async def test_lobby_uses_body_emotion_mood_and_legacy_checkpoint(tmp_path: Path) -> None:
    class Lobby(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))

    config = HeartbeatConfig()
    rig = make_rig([], tmp_path, None, organs=Lobby(None), config=config)
    host = rig.heartbeat
    host.attach_channel("web", rig.sent.append)
    try:
        rig.timeline.append(
            "working_memory_checkpoint",
            "摘要",
            ActorType.ME,
            metadata={"through": 0, "summaries": {"内部经历": "旧摘要样本"}},
        )
        host._working_memory = WorkingMemory(rig.timeline, config)
        host._working_memory.restore()
        assert await host._working_memory.summaries() == {"all": "旧摘要样本"}
        rig.timeline.append(
            "working_memory_summary",
            "精选摘要样本",
            ActorType.ME,
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": None},
        )
        host._mood = Mood(MoodConfig())
        host._hormones = Hormones(HormonesConfig())
        now = host._clock.now()
        host._hormones.add(
            (
                HormoneTrigger(
                    HormoneKind.JOY, 0.8, now, None, "测试喜悦", 1, VisibilityScope.USER_ONLY
                ),
            ),
            now,
        )
        host._navigation.open_lobby("测试大厅动态提示")
        await host.beat()
        await host.wait_for_thought()
        [request] = rig.organs.requests
        assert "旧摘要样本" not in request.prompt
        for marker in ("精选摘要样本", "【身体状态】", "测试喜悦", "【心情】"):
            assert request.prompt.count(marker) == 1 and marker not in request.system_context
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.parametrize("accepted", [True, False])
@pytest.mark.parametrize(
    ("channel", "after_reply"),
    [("web", None), ("web", "stop"), ("web", "continue"), ("terminal", None)],
)
async def test_local_reply_only_resumes_once_after_delivery(
    tmp_path: Path, accepted: bool, channel: str, after_reply: str | None
) -> None:
    class ReplyThenStop(ScriptedOrgans):
        def plan(self, request: OrganRequest) -> OrganResponse:
            if request.tool_history:
                return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))
            args = {"monologue": "回应一下"}
            if after_reply:
                args["after_reply"] = after_reply
            return OrganResponse("planner", "", tool_calls=(ToolCall("reply", "ack", args),))

    rig = make_rig([], tmp_path, None, organs=ReplyThenStop(None), enabled=False)
    host = rig.heartbeat

    def send(message: OutgoingMessage) -> None:
        rig.sent.append(message)
        if channel == "terminal" and not accepted:
            raise OSError("模拟终端拒绝写入")

    if channel == "terminal":
        host.detach_channel(channel)
    host.attach_channel(channel, send, confirms_delivery=channel == "web")
    try:
        assert host.submit(
            Perception(
                channel, "local", "测试回执", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await host.beat()
        await host.wait_for_thought()
        await host.beat()
        [message] = rig.sent
        if channel == "web":
            assert len(rig.organs.requests) == 2
            if accepted:
                assert message.confirm_delivery is not None
                message.confirm_delivery()
                message.confirm_delivery()
            else:
                assert message.report_delivery_failure is not None
                message.report_delivery_failure("模拟投递失败")
        await host.beat()
        await host.wait_for_thought()
        await host.beat()
        plans = [r for r in rig.organs.requests if r.context.get("task") == "plan"]
        assert len(plans) == (2 if accepted else 1)
        if accepted:
            assert plans[-1].tool_history[-1].calls[-1].name == "reply"
            result = plans[-1].tool_history[-1].results[-1].content
            assert "回复已送达" in result and "不要重复回复" in result
            page = plans[-1].prompt.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]
            assert message.content in page
            assert not rig.records(EVENT_REPLY_DECLINED)
            reference = rig.records(EVENT_REPLY_REFERENCE)[-1]
            assert "复查" in reference.content and "结束" in reference.content
            assert any(
                action["action"] == "stop" and action["status"] == "completed"
                for action in reference.metadata["actions"]
            )
        if channel == "terminal":
            assert channel not in host._navigation.platforms()
            for request in plans:
                assert not {"leave_conversation", "enter_conversation", "wait"} & {
                    tool.name for tool in request.tools
                }
        assert host._navigation.pending_entry is None
        assert host._navigation.continuation is None
        assert rig.sent == [message]
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


async def test_terminal_cannot_be_opened_by_navigation_or_an_unverified_sender(
    tmp_path: Path,
) -> None:
    rig = make_rig([], tmp_path, None, enabled=False)
    host = rig.heartbeat
    try:
        host._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(TERMINAL_KEY, "终端"), 12
        )
        await host.beat()
        assert host._navigation.current is None and not host.is_thinking
        for sender, trust in (
            ("other", TrustLevel.VERIFIED_USER),
            ("local", TrustLevel.UNVERIFIED),
        ):
            target = Perception("terminal", sender, "收件", VisibilityScope.USER_ONLY, trust)
            record = TimelineRecord(
                id=1,
                timestamp=host._clock.now(),
                actor_type=ActorType.PERSON,
                event_type="message",
                content=target.content,
                visibility=target.visibility,
            )
            job = await host._reply_job((_Heard(target, record, False),))
            assert job.window_generation is job.navigation_call is None
            assert host._navigation.current is None
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


async def test_synchronous_receipt_yields_to_an_immediate_maintainer_message(
    tmp_path: Path,
) -> None:
    rig = make_rig([], tmp_path, None, enabled=False)
    host = rig.heartbeat

    def submit(content: str) -> None:
        assert host.submit(
            Perception(
                "terminal", "local", content, VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )

    try:
        submit("第一条来信")
        await host.beat()
        await host.wait_for_thought()
        host._wake.clear()
        await host.beat()
        assert len(rig.sent) == 1 and rig.organ_ids() == ["planner", "replyer"]
        assert not host.is_thinking and host._wake.is_set()
        assert host._navigation.pending_entry and host._navigation.continuation
        submit("还有一个新问题")
        await host.beat()
        await host.wait_for_thought()
        assert rig.organ_ids() == ["planner", "replyer", "planner", "replyer"]
        new_plan = rig.organs.requests[2]
        assert not new_plan.tool_history and "还有一个新问题" in new_plan.prompt
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


async def test_each_web_reply_requires_a_fresh_delivery_review_before_stop(tmp_path: Path) -> None:
    class TwoReplies(ScriptedOrgans):
        def plan(self, request: OrganRequest) -> OrganResponse:
            actions = (
                ToolCall("reply", "first", {"monologue": "先回应一下。"}),
                ToolCall("reply", "second", {"monologue": "再补一条必要的说明。"}),
                ToolCall("stop", "done", {}),
            )
            return OrganResponse("planner", "", tool_calls=(actions[len(request.tool_history)],))

        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "reply":
                self.requests.append(request)
                return OrganResponse("replyer", "补充说明。" if rig.sent else "先回应。")
            return await super().call(request)

    rig = make_rig([], tmp_path, None, organs=TwoReplies(None), enabled=False)
    host = rig.heartbeat
    host.attach_channel("web", rig.sent.append, confirms_delivery=True)
    host._initiative.config = InitiativeConfig(enabled=True)
    try:
        assert host.submit(
            Perception(
                "web", "local", "试试补充说明", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await finish_round(host)
        for index, expected in enumerate(("先回应。", "补充说明。"), start=1):
            assert len(rig.sent) == index
            message = rig.sent[-1]
            assert message.content == expected and message.confirm_delivery
            message.confirm_delivery()
            message.confirm_delivery()
            await host.flush_channel_records()
            carry = host._navigation.continuation
            assert carry and carry.rounds == carry.calls == index
            await finish_round(host)
        assert rig.organ_ids() == ["planner", "replyer", "planner", "replyer", "planner"]
        final = rig.organs.requests[-1]
        assert [step.calls[0].call_id for step in final.tool_history] == ["first", "second"]
        assert all(message.content in final.prompt for message in rig.sent)
        assert host._navigation.pending_entry is host._navigation.continuation is None
        assert not rig.records(EVENT_REPLY_DECLINED)
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


async def test_entered_delivery_records_post_delivery_effects_and_skips_virtual_reply_id(
    tmp_path: Path,
) -> None:
    rig = make_rig([], tmp_path, None, enabled=False)
    host = rig.heartbeat
    host.attach_channel("web", rig.sent.append, confirms_delivery=True)
    rig.heartbeat._initiative.config = InitiativeConfig(enabled=True)
    try:
        target = host._navigation._destination(WEB_KEY)
        record = TimelineRecord(
            id=0,
            timestamp=host._clock.now(),
            actor_type=ActorType.SYSTEM,
            event_type="conversation_opened",
            content="进入会话",
            visibility=VisibilityScope.USER_ONLY,
        )
        heard = _Heard(target, record, True)
        host._navigation.current = PlatformConversationEntry(WEB_KEY, "网页")
        outcome = _ThoughtOutcome(
            response=OrganResponse("replyer", "答复正文"),
            plan=Plan(True, "打招呼", None, "主动进房"),
            reply_segments=("答复正文",),
        )

        async def thought_result():
            return outcome

        task = asyncio.create_task(thought_result(), name=ENTERED_TASK)
        await task
        thought = _Thought(task, (heard,), host._current_strategy(), navigation_opened=True)
        await host._collect_outcome(thought)
        [outgoing] = rig.sent
        assert outgoing.confirm_delivery is not None
        outgoing.confirm_delivery()
        await host.beat()
        records = rig.timeline.query(TimelineQuery(event_type="message", latest=True, limit=1))
        assert records and "in_reply_to" not in records[0].metadata
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()
