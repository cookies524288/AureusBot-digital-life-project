"""通过实际心跳与送达回执验证大厅提示和发言续轮。"""

import asyncio
from pathlib import Path

import pytest

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, HormonesConfig, InitiativeConfig, MoodConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.heartbeat.conversation_round import _Heard, _Thought
from aureus.heartbeat.heartbeat_navigation import ENTERED_TASK, WEB_KEY
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.hormones import HormoneKind, Hormones, HormoneTrigger
from aureus.mood import Mood
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig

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
@pytest.mark.parametrize("after_reply", [None, "stop", "continue"])
async def test_web_reply_only_resumes_once_after_delivery(
    tmp_path: Path, accepted: bool, after_reply: str | None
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
    host.attach_channel("web", rig.sent.append, confirms_delivery=True)
    try:
        assert host.submit(
            Perception(
                "web", "local", "测试回执", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await host.beat()
        await host.wait_for_thought()
        await host.beat()
        [message] = rig.sent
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
        resumes = accepted and after_reply == "continue"
        assert len(plans) == (2 if resumes else 1)
        if resumes:
            assert plans[-1].tool_history[-1].calls[-1].name == "reply"
            result = plans[-1].tool_history[-1].results[-1].content
            assert "回复已送达" in result and "不要重复回复" in result
        assert host._navigation.pending_entry is None
        assert host._navigation.continuation is None
        assert rig.sent == [message]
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
