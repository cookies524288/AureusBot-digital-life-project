"""夜间沉淀的材料边界与工作记忆注入。"""

import json
from datetime import date

import pytest

from aureus.attention.working_memory import WorkingMemory
from aureus.common import HeartbeatConfig
from aureus.heartbeat.nightly_reflection import reflect_at_night
from aureus.organs import OrganRequest, OrganResponse
from tests.safety.test_gateway import Harness

pytest_plugins = ("tests.safety.test_gateway",)


@pytest.mark.asyncio
async def test_nightly_reflection_contains_only_supplied_material() -> None:
    async def summarize(request: OrganRequest) -> OrganResponse:
        assert request.organ_id == "summarizer"
        assert json.loads(request.prompt) == {
            "日记": "把文章读了一半。",
            "翻到的旧事": ["此前答应继续读。"],
            "未竟日程": ["周五前读完。"],
        }
        assert "不要虚构梦境或线下活动" in request.system_context
        return OrganResponse("summarizer", "读到一半，周五前继续。")

    result = await reflect_at_night(
        date(2026, 12, 4), "把文章读了一半。", ["此前答应继续读。"], ["周五前读完。"], summarize
    )
    assert result.text == "读到一半，周五前继续。"


@pytest.mark.asyncio
async def test_nightly_reflection_appears_in_working_memory_without_new_messages(
    harness: Harness,
) -> None:
    memory = WorkingMemory(harness.timeline, HeartbeatConfig())
    memory.restore()
    memory.note_nightly_reflection("读到一半，周五前继续。")
    context = await memory.describe_context(focus=())
    assert "昨晚的整理所得" in context
    assert "读到一半，周五前继续。" in context
    memory.note_nightly_reflection("")
    assert "昨晚的整理所得" not in await memory.describe_context(focus=())
