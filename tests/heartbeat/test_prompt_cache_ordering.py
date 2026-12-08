"""D345 检查实际器官收到的缓存前缀与共享屏幕。"""

from datetime import timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Perception, TrustLevel
from aureus.organs import OrganRequest
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_judging_flow import make_rig


def _wire_text(request: OrganRequest) -> str:
    return "\n".join(
        (
            request.system_context,
            *(text for _, text in request.preceding_messages),
            request.prompt,
        )
    )


@pytest.mark.asyncio
async def test_planner_and_replyer_share_ordered_context_and_current_screen(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None, enabled=False, config=HeartbeatConfig())
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    clock = heart._clock
    assert isinstance(clock, ManualClock)
    try:
        remembered = rig.timeline.append("message", "别处约定的原文", ActorType.USER)
        rig.timeline.append(
            "working_memory_summary",
            "稳定滚动摘要样本",
            ActorType.ME,
            metadata={"source": "focus"},
        )
        await heart._focus_memory.record_rule_items(
            (remembered,),
            reason="约定",
            scope_label="另一会话",
            now=clock.now(),
        )
        prefixes: dict[str, str] = {}
        for marker in ("回合甲新来信", "回合乙新来信"):
            start = len(rig.organs.requests)
            assert heart.submit(
                Perception(
                    "web",
                    "local",
                    marker,
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_USER,
                )
            )
            await heart.beat()
            await heart.wait_for_thought()
            snapshot = heart.pseudo_cli_snapshot()
            assert snapshot is not None and marker in snapshot.full_screen_text
            requests = {
                request.organ_id: request
                for request in rig.organs.requests[start:]
                if request.organ_id in {"planner", "replyer"}
            }
            assert set(requests) == {"planner", "replyer"}
            for name, request in requests.items():
                wire = _wire_text(request)
                prompt_text = "\n".join(
                    (
                        request.system_context,
                        *(text for _, text in request.preceding_messages),
                        request.prompt,
                    )
                )
                if name == "planner":
                    assert prompt_text.count(snapshot.full_screen_text) == 1
                else:
                    assert prompt_text.count(snapshot.body_text) == 1
                    assert "[窗口与翻页]" not in prompt_text
                assert "回合乙新来信" not in wire if marker == "回合甲新来信" else True
                sections = (
                    "温和。",
                    "稳定滚动摘要样本",
                    "别处约定的原文",
                    marker,
                )
                offsets = [wire.find(section) for section in sections]
                assert all(offset >= 0 for offset in offsets), (name, offsets)
                assert offsets == sorted(offsets), name
                prefix = wire[: offsets[1]]
                if name == "planner":
                    prefix = prefix.split("【当前时间】", 1)[0]
                else:
                    assert request.system_context in wire
                    assert request.preceding_messages
                    prefix = request.system_context
                    assert "【当前时间】" in request.prompt
                assert "别处约定的原文" in wire
                assert prefix == prefixes.setdefault(name, prefix), name
            await heart.beat()
            clock.advance(timedelta(minutes=2))
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
