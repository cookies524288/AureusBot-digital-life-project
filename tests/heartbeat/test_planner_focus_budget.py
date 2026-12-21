"""D489 protects the actual Planner request and its monitor projection."""

import json
import re
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.attention.focus_memory import SHARED_MEMORY_NOTE, FocusContext
from aureus.common import HeartbeatConfig
from aureus.common.prompt_text import join_prompt
from aureus.heartbeat.perception import Perception, TrustLevel
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_tool_catalog import result_reader
from aureus.heartbeat.tool_result_store import ReadToolResult, ToolResultStore
from aureus.organs import (
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolCall,
    VisionImage,
    assemble_messages,
)
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.focus_memory import TOOL_PROJECTION
from tests.heartbeat.test_judging_flow import NOW, ScriptedOrgans, make_rig


def _rows(request: OrganRequest) -> list[dict[str, object]]:
    text = request.prompt
    payload, _ = json.JSONDecoder().raw_decode(text, text.index('{"精选消息":'))
    return payload["精选消息"]


@pytest.mark.asyncio
@pytest.mark.parametrize("lobby", [False, True])
@pytest.mark.parametrize("limit", [None, 12000])
async def test_recent_originals_survive_dispatch_and_monitor(
    tmp_path: Path, lobby: bool, limit: int | None
) -> None:
    reads = []
    dispatched = []

    class Capture(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") not in {"lobby", "plan"}:
                return await super().call(request)
            dispatched.append(request)
            if limit and not reads:
                row = next(item for item in _rows(request) if "result_id" in item)
                reads.append(row["record_id"])
                action = ToolCall(
                    "read_tool_result",
                    "read",
                    {"result_id": row["result_id"], "offset": 340, "limit": 80},
                )
            else:
                action = ToolCall("stop", "stop", {})
            return OrganResponse("planner", "", tool_calls=(action,))

    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=Capture(None),
        config=HeartbeatConfig(planner_input_limit_tokens=limit),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    summary = "以前约好要在周六见面。"
    try:
        rig.timeline.append(
            "working_memory_summary",
            summary,
            ActorType.ME,
            metadata={
                "source": "focus",
                "activity_projection": TOOL_PROJECTION,
                "revision": await heart._focus_memory._revision(),
            },
        )
        records = [
            rig.timeline.append("message", chr(0x4E00 + index) * 600, ActorType.USER)
            for index in range(20)
        ]
        await heart._focus_memory.record_rule_items(
            records, reason="test", scope_label="room", now=NOW
        )
        if lobby:
            heart._navigation.open_lobby("test")
        else:
            assert heart.submit(
                Perception(
                    "web",
                    "local",
                    "最近一次约定是什么？",
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_USER,
                )
            )
        await heart.beat()
        await heart.wait_for_thought()
        assert len(dispatched) == (2 if limit else 1)
        for request in dispatched:
            assert summary in request.prompt and SHARED_MEMORY_NOTE in request.prompt
            if not lobby:
                assert "最近一次约定是什么？" in request.prompt
            selected = _rows(request)
            for row, original in zip(selected, records, strict=True):
                assert row["record_id"] == original.id and row["source_kind"] == "timeline"
                assert row["source"] == "room" and row["time"] == original.timestamp.isoformat()
                if "result_id" in row:
                    assert limit and "read_tool_result" in {tool.name for tool in request.tools}
                    assert row["total_chars"] == len(original.content)
                else:
                    assert row["content"] == original.content
            estimate = PlannerBudget(12000, limit).estimate(request)
            assert estimate <= limit if limit else estimate > 12000
        if limit:
            page = json.loads(dispatched[1].tool_history[0].results[0].content)
            original = next(record for record in records if record.id == reads[0])
            assert page["offset"] == 340 and page["content"] == original.content[340:420]
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot and snapshot.request and snapshot.request.status == "completed"
        [user] = [msg for msg in assemble_messages(dispatched[-1]) if msg["role"] == "user"]
        assert user["content"] in snapshot.model_context_text
        assert "温和。" not in snapshot.model_context_text
    finally:
        await heart.shut_down()
        rig.ledger.close()
        rig.timeline.close()


def test_oversized_summary_has_a_readable_original_and_never_disappears() -> None:
    summary = "摘要" * 3000
    focus = FocusContext(summary, (), summary=summary, retain=20)
    request = OrganRequest("planner", join_prompt([focus, "本轮问题"]))
    store = ToolResultStore(200)
    tools = (result_reader().definition(),)
    budget = PlannerBudget(2000, 2000, background=(focus,))
    packed = budget.fit(request, store, lambda: tools)
    assert "本轮问题" in packed.prompt and "摘要片段" in packed.prompt
    match = re.search(r"result_id=(result-\d+)", packed.prompt)
    assert match and budget.estimate(packed) <= 2000
    page = json.loads(store.read(ReadToolResult(match[1], 200, 100)))
    assert page["content"] == summary[200:300]
    with pytest.raises(OrganCallError):
        budget.fit(request, None)
    with pytest.raises(OrganCallError):
        PlannerBudget(2000, 20, background=(focus,)).fit(request, store, lambda: tools)


def test_shorter_previews_keep_all_recent_rows_and_distinct_originals() -> None:
    rows: list[dict[str, object]] = [
        {
            "record_id": index,
            "source_kind": "timeline",
            "source": "room",
            "time": NOW.isoformat(),
            "speaker": "myself",
            "why": "test",
            "content": "原" * 600,
        }
        for index in range(21)
    ]
    summary = "可见摘要"
    focus = FocusContext(json.dumps(rows, ensure_ascii=False), rows, summary=summary, retain=20)
    block = focus.with_prefix(summary, separator="\n")
    request = OrganRequest("planner", join_prompt([block, "当前问题"]))
    budget = PlannerBudget(2000, 2000, background=(block,))
    store = ToolResultStore(200)
    packed = budget.fit(request, store, lambda: (result_reader().definition(),))
    assert summary in packed.prompt and "当前问题" in packed.prompt
    assert budget.estimate(packed) <= 2000
    selected = _rows(packed)
    assert [row["record_id"] for row in selected] == list(range(1, 21))
    assert len({row["result_id"] for row in selected}) == 20
    for row in selected:
        page = json.loads(store.read(ReadToolResult(str(row["result_id"]), 0, 600)))
        assert page["content"] == "原" * 600


def test_image_estimates_follow_dimensions_without_altering_the_picture() -> None:
    budget = PlannerBudget(2000, 2000)
    estimates = []
    for size, compression in [((512, 512), 0), ((512, 512), 9), ((3840, 2160), 9)]:
        with Image.new("RGB", size, "black") as image, BytesIO() as buffer:
            image.save(buffer, format="PNG", compress_level=compression)
            payload = buffer.getvalue()
        picture = VisionImage(payload, "image/png", 3, "合成图片")
        request = OrganRequest("planner", "图中有什么？", vision_images=(picture,))
        estimates.append(budget.estimate(request))
        assert budget.fit(request, None).vision_images[0] is picture
    assert 0 < estimates[0] == estimates[1] < estimates[2] < 2000
