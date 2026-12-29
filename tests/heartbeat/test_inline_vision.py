"""3.279 V1. Synthetic parent selector-to-wire measurement.

Variant and unchanged-original checks adapted from MaiBot 1.4.8,
pytests/maisaka/test_deferred_images.py (GPL-3.0).
"""

import base64
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image

from aureus.common import ManualClock, SystemClock, VisionConfig
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.vision_selection import (
    StickerSelection,
    select_vision_images,
    visible_images,
)
from aureus.organs import (
    KeyResolver,
    LLMOrgan,
    OrganCallError,
    OrganRequest,
    ToolCall,
    ToolDefinition,
    ToolExchange,
    ToolResult,
)
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_vision_selection import _no_model, record, source
from tests.organs.test_vision_messages import _forbid_remote, _result, route
from tests.safety.test_gateway import Harness
from tests.safety.test_gateway import harness as harness

COLORS = {
    "A": (224, 32, 32),
    "B": (32, 224, 32),
    "C": (32, 32, 224),
    "D": (224, 224, 32),
    "E": (224, 32, 224),
    "F": (32, 224, 224),
    "G": (112, 112, 112),
}
SLOTS = {name: (index, 0) for index, name in enumerate("ABCDEFG", 1)}
# Case, source order and observed parent selection. Candidate expectations live in the register.
PARENT = (
    ("text", "", ""),
    ("one", "A", "A"),
    ("seven", "ABCDEFG", "GFE"),
    ("repeat", "ABCDEFG", "GFE"),
    ("mixed", "AB", "BA"),
    ("tools", "ABCDEFG", "GFE"),
    ("tight", "ABCDEFG", "GFE"),
)


def fixture_bytes(name: str, case: str) -> tuple[bytes, str]:
    """Use lossless inputs below the parent's ordinary compression threshold."""
    stream = BytesIO()
    color = COLORS["A" if case == "repeat" and name == "G" else name]
    if case == "mixed" and name == "A":
        first = Image.new("RGB", (800, 400), color)
        second = Image.new("RGB", first.size, COLORS["C"])
        first.save(stream, "GIF", save_all=True, append_images=[second], duration=120)
        return stream.getvalue(), "image/gif"
    mode = "RGBA" if case == "mixed" else "RGB"
    Image.new(mode, (800, 400), color).save(stream, "PNG", compress_level=0)
    return stream.getvalue(), "image/png"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
@pytest.mark.parametrize(("case", "names", "expected"), PARENT)
async def test_parent_inline_vision_replay(
    tmp_path: Path, role: str, case: str, names: str, expected: str
) -> None:
    now = datetime(2026, 12, 26, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    raws = {name: fixture_bytes(name, case) for name in names}
    original = [sha256(data).digest() for data, _ in raws.values()]
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return raws[attachment.file_id]

    media = InboxMedia(_no_model, inbox_store=store)
    media.read = read
    stickers = StickerSelection(media, {})
    stickers.enriched.set()
    rows = []
    records = []
    for name in names:
        row = store.add(source(name, name, emoji=case == "mixed" and name == "B"), sender_name=name)
        assert row and (row.id, 0) == SLOTS[name]
        rows.append(row)
        records.append(record(row.id, name, now))
    prompt = "\n".join(f"{name} 前[图片]后" for name in names) + "\n结束"
    bodies: list[bytes] = []

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return _result()

    organ = LLMOrgan(
        role,
        [route("vision", True)],
        KeyResolver(tmp_path / "absent", {}),
        _forbid_remote,
        transport=httpx.MockTransport(respond),
    )
    images = ()
    timer = SystemClock()
    start = timer.now()
    if rows:
        store.mark_read([row.id for row in rows[:-1]])
        latest = rows[-1]
        selected = await select_vision_images(
            VisionConfig(max_images_per_request=3, high_detail_images_per_request=3),
            store,
            read,
            lambda _: True,
            latest.conversation,
            VisibilityScope.GROUP,
            records[-1:],
            [latest.perception],
            records[:-1],
            stickers=stickers,
        )
        assert [(s.inbox_id, s.position) for s in selected] == [SLOTS[name] for name in expected]
        images = visible_images(store, latest.conversation, selected, media)
    request = OrganRequest(role, prompt, vision_images=images)
    budget = PlannerBudget(limit=64 if case == "tight" else None)
    estimates = [budget.estimate(request)]
    if case == "tight":
        with pytest.raises(OrganCallError):
            budget.fit(request, None)
    else:
        request = budget.fit(request, None)
    elapsed = (timer.now() - start) // timedelta(microseconds=1)
    if case != "tight":
        await organ.process(request)
    if case == "tools":
        request.tools = (ToolDefinition("read", "展开", {"type": "object"}),)
        request.tool_history = (
            ToolExchange((ToolCall("read", "call-1", {}),), (ToolResult("call-1", "已展开"),)),
        )
        estimates.append(budget.estimate(request))
        await organ.process(budget.fit(request, None))
    assert len(bodies) == (0 if case == "tight" else 2 if case == "tools" else 1)
    sizes = []
    payload = 0
    for body in bodies:
        messages = json.loads(body)["messages"]
        if not expected:
            assert messages[-1]["content"] == prompt
            continue
        [content] = [m["content"] for m in messages if isinstance(m["content"], list)]
        assert content[0] == {"type": "text", "text": prompt}
        parts = [p for p in content if p["type"] == "image_url"]
        assert len(parts) == len(expected)
        for index, (part, name) in enumerate(zip(parts, expected, strict=True)):
            animated = case == "mixed" and name == "A"
            assert ("GIF 动图" in content[2 * index + 1]["text"]) == animated
            data = base64.b64decode(part["image_url"]["url"].split(",", 1)[1], validate=True)
            payload += len(data)
            with Image.open(BytesIO(data)) as frame:
                sizes.append(frame.size)
                rgb = frame.convert("RGB")
                pixel = rgb.getpixel((frame.width // 2, frame.height // 4))
                assert isinstance(pixel, tuple)
                if animated:
                    last = rgb.getpixel((frame.width // 2, 3 * frame.height // 4))
                    assert isinstance(last, tuple)
                    assert max(abs(x - y) for x, y in zip(last, COLORS["C"], strict=True)) < 12
                color = COLORS["A" if case == "repeat" and name == "G" else name]
                assert max(abs(x - y) for x, y in zip(pixel, color, strict=True)) < 12
    assert original == [sha256(data).digest() for data, _ in raws.values()]
    print(
        "V1",
        role,
        case,
        "".join(reads),
        sizes,
        payload,
        [len(b) for b in bodies],
        estimates,
        elapsed,
    )


@pytest.mark.asyncio
async def test_quote_and_final_target_binding(harness: Harness) -> None:
    """The quote is active before the Planner chooses its author as the final target."""
    from tests.heartbeat.test_reply_image_handoff import inline_turn

    assert await inline_turn(harness, (True,), True, quote=True) == [
        ("planner0", "ACDEFG", "AFG"),
        ("replyer0", "ABDEFG", "ABG"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalidate", ["withdraw", "grant", "replace", "alias"])
async def test_final_dispatch_evidence(harness: Harness, invalidate: str) -> None:
    from tests.heartbeat.test_reply_image_handoff import inline_turn

    restarted = await inline_turn(harness, (True,), True, invalidate=invalidate)
    if invalidate == "withdraw":
        assert restarted == [("planner0", "ABCDEF", "DEF"), ("replyer0", "ABCDEF", "AEF")]
    elif invalidate == "alias":
        assert restarted == [("planner0", "ABCDEG", "DEG"), ("replyer0", "ABCDEG", "AEG")]
    else:
        assert restarted == []
