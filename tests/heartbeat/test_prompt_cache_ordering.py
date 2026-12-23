"""D345 检查实际器官收到的缓存前缀与共享屏幕。"""

from datetime import UTC, timedelta
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.context import (
    ReplyIntent,
    ReplyReferences,
    ReplyWorkingContext,
    build_reply_request,
)
from aureus.organs import OrganRequest, assemble_messages
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_context import message
from tests.heartbeat.test_judging_flow import make_rig


def _wire_text(request: OrganRequest) -> str:
    return "\n".join(
        (
            request.system_context,
            *(text for _, text in request.preceding_messages),
            request.prompt,
        )
    )


def test_reply_without_viewport_keeps_references_before_each_new_message() -> None:
    history = [message(1, ActorType.USER, "上一句", 3), message(2, ActorType.ME, "上次回复", 2)]
    sentinel = "reply_review_0123456789abcdef0123456789abcdef"
    prefixes = []
    for marker in ("询问甲", "询问乙"):
        request = build_reply_request(
            "replyer",
            history,
            [message(3, ActorType.USER, marker, 1), message(4, ActorType.USER, "补充来信", 0)],
            "阿明",
            UTC,
            system_context="固定身份",
            working=ReplyWorkingContext(memory="稳定摘要", activity=("本轮自我轨迹",)),
            references=ReplyReferences(recall="召回参考"),
            intent=ReplyIntent(review_sentinel=sentinel),
        )
        messages = assemble_messages(request)
        assert [row["role"] for row in messages] == [
            "system",
            "user",
            "user",
            "assistant",
            "user",
            "user",
            "user",
        ]
        expected = (
            "固定身份",
            "稳定摘要",
            "上一句",
            "上次回复",
            marker,
            "补充来信",
            f"</{sentinel}>",
        )
        for row, text in zip(messages, expected, strict=True):
            assert text in row["content"]
            assert sum(other["content"].count(text) for other in messages) == 1
        references = messages[1]["content"]
        assert (
            references.index("稳定摘要")
            < references.index("召回参考")
            < references.index("本轮自我轨迹")
        )
        prefixes.append(messages[:4])
    assert prefixes[0] == prefixes[1]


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
            metadata={"source": "focus", "activity_projection": "tool_v1", "revision": None},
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
                    assert prompt_text.count(snapshot.title_bar) == 1
                    marker_label = "刚收到、还没回复的消息：\n"
                    assert prompt_text.count(marker_label) == 1
                    assert prompt_text.split(marker_label)[1].splitlines()[0].endswith(marker)
                    assert prompt_text.replace(marker_label, "").count(snapshot.body_text) == 1
                    assert prompt_text.count(snapshot.status_bar) == 1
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
                    assert "【当前时间】" in request.preceding_messages[0][1]
                assert "别处约定的原文" in wire
                assert prefix == prefixes.setdefault(name, prefix), name
            await heart.beat()
            clock.advance(timedelta(minutes=2))
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
