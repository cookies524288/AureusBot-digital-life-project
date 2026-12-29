"""3.279 candidate comparison using the immutable V1 source bytes and prompt lines."""

import base64
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from PIL import Image

from aureus.common import ManualClock, SystemClock, VisionConfig
from aureus.common.prompt_text import PromptRuns, PromptSlot
from aureus.heartbeat import inline_vision, vision_selection
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MediaReference, Perception
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.vision_selection import (
    StickerSelection,
    VisionSelectionLimits,
    collect_vision_inventory,
    prepare_vision_selection,
    visible_images,
)
from aureus.organs import (
    KeyResolver,
    LLMOrgan,
    OrganRequest,
    ToolCall,
    ToolDefinition,
    ToolExchange,
    ToolResult,
)
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_inline_vision import COLORS, PARENT, SLOTS, fixture_bytes
from tests.heartbeat.test_vision_selection import _no_model, record, source
from tests.organs.test_vision_messages import _forbid_remote, _result, route

# Case, source names, cap, high quota, expected display order and high subset.
_CASES = [
    (case, names, cap, 3, names[-cap:], names[-3:]) for case, names, _ in PARENT for cap in (6, 3)
] + [
    ("quote", "ABCDEFG", 6, 3, "ABDEFG", "ABG"),
    ("quote", "ABCDEFG", 2, 1, "AB", "A"),
    ("quote-repeat", "ABCDEFG", 6, 3, "ABCDEF", "AEF"),
    ("late", "ABCDEFG", 6, 3, "BCDEFG", "EFG"),
]


def _prompt(names: str, case: str) -> PromptRuns:
    # Emit the complete marker bounds as the line is built. Keep V1's text byte-for-byte.
    rows = []
    for name in names:
        prefix = f"{name} 前"
        marker = "[图片]"
        kind = "sticker" if case == "mixed" and name == "B" else "image"
        slot = PromptSlot(len(prefix), len(prefix) + len(marker), SLOTS[name], SLOTS[name][0], kind)
        rows.append(PromptRuns(prefix + marker + "后", (slot,)))
    return PromptRuns.combine((PromptRuns.combine(rows, "\n"), "\n结束"))


def _inspect(body: bytes, case: str, wire: str, detail: str, prompt: str) -> int:
    messages = json.loads(body)["messages"]
    if not wire:
        assert messages[-1]["content"] == prompt
        return 0
    [parts] = [m["content"] for m in messages if isinstance(m["content"], list)]
    assert len(parts) == 2 * len(wire) + 1 and parts[-1]["text"].endswith("后\n结束")
    payload = 0
    for i, name in enumerate(wire):
        text, image, after = parts[2 * i : 2 * i + 3]
        assert image["type"] == "image_url" and after["text"].startswith("后")
        assert f"{name} 前[" in text["text"] and text["text"].endswith(
            f"｜附图{i + 1}/{len(wire)}]"
        )
        animated = case == "mixed" and name == "A"
        assert ("GIF 动图" in text["text"]) == animated
        if animated:
            assert "同一张" in text["text"] and "从左到右" in text["text"]
            assert "从上到下" in text["text"] and "忽略末尾空格" in text["text"]
        data = base64.b64decode(image["image_url"]["url"].split(",", 1)[1], validate=True)
        payload += len(data)
        with Image.open(BytesIO(data)) as frame:
            size = (800, 400) if name in detail else (128, 64)
            if case == "mixed":
                size = (400, 400) if name == "A" else (256, 128)
            assert frame.size == size
            rgb = frame.convert("RGB")
            color = "A" if case == "repeat" and name == "G" else name
            points = [(1, color)]
            if case == "mixed" and name == "A":
                points.append((3, "C"))
            for quarter, key in points:
                pixel = rgb.getpixel((rgb.width // 2, quarter * rgb.height // 4))
                assert isinstance(pixel, tuple)
                assert max(abs(a - b) for a, b in zip(pixel, COLORS[key], strict=True)) < 12
    return payload


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
async def test_gif_budget_repaints_only_the_attached_animation(tmp_path: Path, role: str) -> None:
    now = datetime(2026, 12, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    first = store.add(source("A", "A"), sender_name="A")
    last = store.add(source("B", "B"), sender_name="B")
    assert first and last
    store.mark_read([first.id])
    frames = [Image.new("RGB", (160, 160), color) for color in (*COLORS.values(), "black", "white")]
    stream = BytesIO()
    frames[0].save(stream, "GIF", save_all=True, append_images=frames[1:], duration=100)
    data = stream.getvalue()

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return data, "image/gif"

    inventory = await collect_vision_inventory(
        VisionConfig(),
        store,
        read,
        lambda _: True,
        last.conversation,
        VisibilityScope.GROUP,
        [record(last.id, "B", now)],
        [last.perception],
        [record(first.id, "A", now)],
    )
    priorities = inventory.priorities()
    selection = await prepare_vision_selection(inventory, priorities, VisionSelectionLimits(2, 1))
    prompt = _prompt("AB", "repeat")
    bound = await inline_vision.bind_vision(OrganRequest(role, prompt), selection)
    [high] = bound.vision_images
    assert high.width == high.height == 480
    reduced = inline_vision.reduce_vision(bound)
    [thumb] = reduced.vision_images
    direct = await prepare_vision_selection(inventory, priorities, VisionSelectionLimits(2, 0))
    assert thumb.data == direct.selected[0].image.data
    assert thumb.width == thumb.height == 128
    assert thumb.tier == "thumbnail" and "GIF 动图" in thumb.source_label
    with Image.open(BytesIO(thumb.data)) as grid:
        # A 3x3 sheet resized as a whole cannot put the final white frame here.
        pixel = grid.getpixel((76, 76))
        assert isinstance(pixel, tuple) and min(pixel) > 240
    assert reduced.vision_layout
    [text] = reduced.vision_layout.texts
    assert text.count("GIF 动图") == 1 and "｜同 m2" in text
    assert "GIF 动图" not in text.split("B 前")[0]
    removed = inline_vision.reduce_vision(reduced)
    assert removed.vision_layout and removed.vision_layout.texts == (prompt,)
    assert not removed.vision_images
    restored = inline_vision.without_vision(bound)
    assert restored.prompt == prompt and restored.vision_layout is None


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["planner", "replyer"])
@pytest.mark.parametrize(("case", "names", "cap", "high", "wire", "detail"), _CASES)
async def test_candidate_inline_vision_replay(
    tmp_path: Path, role: str, case: str, names: str, cap: int, high: int, wire: str, detail: str
) -> None:
    now = datetime(2026, 12, 26, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    raw_case = "repeat" if case == "quote-repeat" else case
    raws = {name: fixture_bytes(name, raw_case) for name in names}
    original = [sha256(data).digest() for data, _ in raws.values()]
    reads: list[str] = []
    bodies: list[bytes] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return raws[attachment.file_id]

    def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return _result()

    media = InboxMedia(_no_model, inbox_store=store)
    media.read = read
    stickers = StickerSelection(media, {})
    stickers.enriched.set()
    rows = []
    records = []
    for name in names:
        perception = source(name, name, emoji=case == "mixed" and name == "B")
        if name == "G" and case.startswith("quote"):
            perception = replace(perception, quoted_message_id="A")
        row = store.add(perception, sender_name=name)
        assert row and (row.id, 0) == SLOTS[name]
        rows.append(row)
        records.append(record(row.id, name, now))
    organ = LLMOrgan(
        role,
        [route("vision", True)],
        KeyResolver(tmp_path / "absent", {}),
        _forbid_remote,
        transport=httpx.MockTransport(respond),
    )
    prompt = _prompt(names, case)
    assert prompt == "\n".join(f"{name} 前[图片]后" for name in names) + "\n结束"
    request = OrganRequest(role, prompt)
    timer = SystemClock()
    with (
        patch.object(
            vision_selection,
            "prepare_vision_variant",
            wraps=vision_selection.prepare_vision_variant,
        ) as variants,
        patch.object(
            inline_vision, "prepare_vision_variant", wraps=inline_vision.prepare_vision_variant
        ) as alternatives,
    ):
        start = timer.now()
        if rows:
            store.mark_read([r.id for r in rows[:-1]])
            latest = rows[-1]
            inventory = await collect_vision_inventory(
                VisionConfig(max_images_per_request=cap),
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
            target = rows[1].perception if case == "quote" else None
            if case == "late" and role == "replyer":
                target = rows[0].perception
                wire, detail = "ACDEFG", "AFG"
            selection = await prepare_vision_selection(
                inventory, inventory.priorities(target=target), VisionSelectionLimits(cap, high)
            )
            assert [item.location for item in selection.selected] == [SLOTS[name] for name in wire]
            assert len(
                visible_images(store, latest.conversation, selection.selected, media)
            ) == len(wire)
            request = await inline_vision.bind_vision(request, selection)
            assert [img.location for img in request.vision_images if img.tier == "high"] == [
                SLOTS[name] for name in detail
            ]
        budget = PlannerBudget(limit=64 if case == "tight" else None)
        estimates = [budget.estimate(request)]
        assert len(reads) == len(wire) + int(case == "quote-repeat")
        assert variants.call_count == len(wire) + int(case == "mixed")
        request = budget.fit(request, None)
        if case == "tight":
            assert budget.estimate(request) <= 64
            estimates.append(budget.estimate(request))
            assert not request.vision_images
            wire = detail = ""
        elapsed = (timer.now() - start) // timedelta(microseconds=1)
    await organ.process(request)
    if case == "tools":
        request.tools = (ToolDefinition("read", "展开", {"type": "object"}),)
        request.tool_history = (
            ToolExchange((ToolCall("read", "call-1", {}),), (ToolResult("call-1", "已展开"),)),
        )
        estimates.append(budget.estimate(request))
        await organ.process(budget.fit(request, None))
    assert len(bodies) == (2 if case == "tools" else 1)
    payload = sum(_inspect(body, case, wire, detail, prompt) for body in bodies)
    assert original == [sha256(data).digest() for data, _ in raws.values()]
    print(
        "V4",
        role,
        case,
        cap,
        high,
        wire,
        detail,
        "".join(reads),
        variants.call_count,
        alternatives.call_count,
        payload,
        [len(b) for b in bodies],
        estimates,
        elapsed,
    )
