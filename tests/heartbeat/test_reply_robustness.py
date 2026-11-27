"""通过合成会话验证回复批次边界和回执语义。"""

import asyncio
from pathlib import Path

import pytest

from aureus.heartbeat.conversation import _ThoughtOutcome
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import TimelineQuery
from tests.heartbeat.test_residence import (
    Organs,
    active_inbox,
    finish_round,
    immediate_config,
    running_heart,
    save,
)

pytestmark = pytest.mark.asyncio


async def test_active_residence_batch_respects_working_memory_capacity(tmp_path: Path) -> None:
    organs = Organs()
    config = immediate_config()
    async with running_heart(tmp_path, config, organs) as (heart, store, _, _):
        first = save(store, "group", "入场", mentioned=True)
        heart.on_inbox_message(first)
        await finish_round(heart)
        assert active_inbox(heart).active_conversation == first.conversation

        organs.wait = asyncio.Event()
        heart.on_inbox_message(save(store, "group", "思考中"))
        await heart.beat()
        await asyncio.wait_for(organs.entered.wait(), timeout=2)
        messages = [f"间隔消息 #{number:02d}" for number in range(60)]
        for start in range(0, len(messages), 15):
            for message in messages[start : start + 15]:
                heart.on_inbox_message(save(store, "group", message))
            await heart.beat()
        organs.wait.set()
        await heart.wait_for_thought()
        await finish_round(heart)

        originals = heart._timeline.query(TimelineQuery(event_type="message", limit=100))
        source_ids = {row.content: row.id for row in originals}
        assert all(content in source_ids for content in messages)
        assert store.find_platform_message(first.conversation, messages[0]) is not None
        assert organs.plans[-1].context["in_reply_to"] == [
            source_ids[content] for content in messages[-config.working_memory_capacity :]
        ]
        assert not list(heart._unanswered)


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("model-error", "规划调用失败"),
        ("target-missing", "目标不在本批"),
        ("gateway-rejected", "合成额度不足"),
        ("stop", ""),
    ],
)
async def test_multi_message_failure_records_interrupted_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, reason: str
) -> None:
    organs = Organs()
    async with running_heart(tmp_path, immediate_config(), organs) as (heart, store, _, sent):
        heart.on_inbox_message(save(store, "group", "入场", mentioned=True))
        await finish_round(heart)
        sent.clear()

        if scenario == "target-missing":

            async def wrong_target(*args: object) -> _ThoughtOutcome:
                return _ThoughtOutcome(target_record_id=-1)

            monkeypatch.setattr(heart._conversation, "_think", wrong_target)
        elif scenario == "stop":
            organs.reply = False
        else:

            async def failed_model(request: OrganRequest) -> OrganResponse:
                if scenario == "gateway-rejected":
                    raise CallRejectedError(request.organ_id, reason)
                raise OSError("合成模型不可用")

            monkeypatch.setattr(organs, "call", failed_model)
        for text in ("问题一", "问题二"):
            heart.on_inbox_message(save(store, "group", text))
        await finish_round(heart)

        interrupted = heart._timeline.query(TimelineQuery(event_type="planning_interrupted"))
        if reason:
            [record] = interrupted
            assert len(record.metadata["in_reply_to"]) == 2
            assert reason in record.content
        else:
            assert not interrupted
        assert not sent
