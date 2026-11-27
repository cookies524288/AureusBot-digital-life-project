"""通过合成会话验证回复批次边界和回执语义。"""

import asyncio
from pathlib import Path

import pytest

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
