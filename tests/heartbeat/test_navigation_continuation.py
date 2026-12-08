"""通过实际心跳与送达回执验证大厅提示和发言续轮。"""

from pathlib import Path

import pytest

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, HormonesConfig, MoodConfig
from aureus.heartbeat import Perception, TrustLevel
from aureus.hormones import HormoneKind, Hormones, HormoneTrigger
from aureus.mood import Mood
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig

pytestmark = pytest.mark.asyncio


async def test_lobby_uses_body_emotion_mood_and_legacy_checkpoint(tmp_path: Path) -> None:
    class Lobby(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))

    config = HeartbeatConfig(focus_working_memory_enabled=False, working_memory_enabled=True)
    rig = make_rig([], tmp_path, None, organs=Lobby(None), config=config)
    host = rig.heartbeat
    host.attach_channel("web", rig.sent.append)
    try:
        rig.timeline.append("working_memory_checkpoint", "摘要", ActorType.ME,
                            metadata={"through": 0, "summaries": {"内部经历": "旧摘要样本"}})
        host._working_memory = WorkingMemory(rig.timeline, config)
        host._working_memory.restore()
        host._mood = Mood(MoodConfig())
        host._hormones = Hormones(HormonesConfig())
        now = host._clock.now()
        host._hormones.add((HormoneTrigger(HormoneKind.JOY, .8, now, None, "测试喜悦", 1,
                                          VisibilityScope.USER_ONLY),), now)
        host._navigation.open_lobby("测试大厅动态提示")
        await host.beat()
        await host.wait_for_thought()
        [request] = rig.organs.requests
        for marker in ("旧摘要样本", "【身体状态】", "测试喜悦", "【心情】"):
            assert request.prompt.count(marker) == 1 and marker not in request.system_context
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.parametrize("accepted", [True, False])
async def test_web_reply_only_resumes_once_after_delivery(tmp_path: Path, accepted: bool) -> None:
    class ReplyThenStop(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan" and request.tool_history:
                self.requests.append(request)
                return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))
            return await super().call(request)

    rig = make_rig([], tmp_path, None, organs=ReplyThenStop(None), enabled=False)
    host = rig.heartbeat
    host.attach_channel("web", rig.sent.append, confirms_delivery=True)
    try:
        assert host.submit(Perception("web", "local", "测试回执", VisibilityScope.USER_ONLY,
                                      TrustLevel.VERIFIED_USER))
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
        assert len(plans) == (2 if accepted else 1)
        if accepted:
            assert plans[-1].tool_history[-1].calls[-1].name == "reply"
        assert rig.sent == [message]
    finally:
        await host.shut_down()
        rig.timeline.close()
        rig.ledger.close()
