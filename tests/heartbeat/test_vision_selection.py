"""同会话选图只读原件，使用合成 PNG，不接真实 QQ。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock, VisionConfig
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.perception import (
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.vision_selection import (
    prepare_vision_image,
    select_vision_images,
    visible_images,
)
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


def image_bytes(color: str, *, size: tuple[int, int] = (1200, 600)) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG")
    return output.getvalue()


def source(message_id: str, file_id: str, *, emoji: bool = False) -> Perception:
    return Perception(
        "qq",
        "person",
        "看图",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", message_id),
        attachments=(MediaReference("image", file_id, emoji),),
    )


def record(identifier: int, message_id: str, timestamp: datetime) -> TimelineRecord:
    return TimelineRecord(
        id=identifier,
        timestamp=timestamp,
        actor_type=ActorType.PERSON,
        actor_id="person",
        event_type="message",
        content="看图",
        visibility=VisibilityScope.GROUP,
        metadata={
            "channel": "qq",
            "account_id": "bot",
            "message_type": "group",
            "recipient_id": "room",
            "message_id": message_id,
            "inbox_message_id": identifier,
        },
    )


@pytest.mark.asyncio
async def test_selects_latest_unique_non_emoji_and_caps_side(tmp_path: Path) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    old = store.add(source("old", "same"), sender_name="甲")
    emoji = store.add(source("emoji", "emoji", emoji=True), sender_name="乙")
    latest = store.add(replace(source("latest", "same"), sender_nickname="主名"), sender_name="丙")
    assert old and emoji and latest
    store.mark_read([old.id, emoji.id, latest.id])
    key = latest.conversation
    records = (
        record(old.id, "old", now - timedelta(minutes=2)),
        record(emoji.id, "emoji", now - timedelta(minutes=1)),
        record(latest.id, "latest", now),
    )
    payloads = {"same": image_bytes("red"), "emoji": image_bytes("blue")}

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        return payloads[attachment.file_id], "image/png"

    selected = await select_vision_images(
        VisionConfig(max_images_per_request=3),
        store,
        read,
        lambda candidate: candidate == key,
        key,
        VisibilityScope.GROUP,
        records[-1:],
        (latest.perception,),
        records[:-1],
    )
    assert len(selected) == 1 and selected[0].image.record_id == latest.id
    assert selected[0].image.source_label.startswith("主名（群名片：丙） / ")
    assert visible_images(store, key, selected) == (selected[0].image,)
    store.mark_recalled(key, "latest")
    assert not visible_images(store, key, selected)
    with Image.open(BytesIO(selected[0].image.data)) as image:
        assert max(image.size) == 512


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["notice", "forward", "replaced", "edited", "another-card"])
async def test_matching_uses_inbox_identity_and_original_attachment(
    tmp_path: Path, case: str
) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    original = replace(
        source("one", "direct"),
        content="看图 [合并转发] …",
        components=(
            MessageComponent("image", 0, attachment_index=0),
            MessageComponent("text", 1, text="看图 "),
            MessageComponent("forward", 2, text="[合并转发] …", forward_id="bundle"),
        ),
    )
    row = store.add(original)
    assert row
    item = inbox_message_to_record(row)
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return image_bytes("green", size=(4, 4)), "image/png"

    if case == "notice":
        store.mark_read([row.id])
        # Timeline notices and inbox messages have independent numeric IDs.
        messages = [item.model_copy(update={"metadata": {"message_id": "poke:1"}})]
        history = [item]
        sources = []
    else:
        direct = original.attachments[0]
        if case == "replaced":
            direct = replace(direct, file_id="different")
        text = "已更改 " if case == "edited" else "看图 "
        updated = replace(
            original,
            content=text + "[合并转发] 样例…",
            components=(
                original.components[0],
                replace(original.components[1], text=text),
                replace(
                    original.components[2],
                    text="转发者：样例",
                    forward_preview="[合并转发] 样例…",
                    forward_id="another" if case == "another-card" else "bundle",
                ),
            ),
            attachments=(direct, MediaReference("image", "quoted", forward_sender="other")),
        )
        store.enrich_forwards(row, updated, current=lambda: True)
        messages, history, sources = [item], [], [original]
    picked = await select_vision_images(
        VisionConfig(),
        store,
        read,
        lambda _: True,
        row.conversation,
        row.perception.visibility,
        messages,
        sources,
        history,
    )
    assert reads == (["direct"] if case in ("notice", "forward") else [])
    assert [selection.attachment.file_id for selection in picked] == reads


@pytest.mark.asyncio
async def test_disabled_or_zero_limit_does_not_read(tmp_path: Path) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    row = store.add(source("one", "one"))
    assert row
    calls = 0
    current = (record(row.id, "one", now),)

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        nonlocal calls
        calls += 1
        return image_bytes("red"), "image/png"

    selected = await select_vision_images(
        VisionConfig(enabled=False),
        store,
        read,
        lambda _: True,
        row.conversation,
        VisibilityScope.GROUP,
        current,
        (row.perception,),
        (),
    )
    assert selected == () and calls == 0
    selected = await select_vision_images(
        VisionConfig(max_images_per_request=0),
        store,
        read,
        lambda _: True,
        row.conversation,
        VisibilityScope.GROUP,
        current,
        (row.perception,),
        (),
    )
    assert selected == () and calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("window", "expected"), [(2, [7, 6]), (20, [7, 6, 3])])
async def test_window_cap_and_visible_originals(
    tmp_path: Path, window: int, expected: list[int]
) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    records = []
    sources = []
    for number in range(1, 8):
        message = source(str(number), str(number))
        if number == 4:
            message = replace(message, route=MessageRoute("bot", "group", "other", str(number)))
        row = store.add(message)
        assert row
        store.mark_read([row.id])
        if number == 5:
            store.mark_recalled(row.conversation, str(number))
        sources.append(message)
        records.append(record(row.id, str(number), now + timedelta(seconds=number)))
    key = ConversationKey.from_perception(sources[-1])
    reads = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(int(attachment.file_id))
        return image_bytes(f"#00{int(attachment.file_id):02x}00", size=(10, 5)), "image/png"

    picked = await select_vision_images(
        VisionConfig(history_scan_limit=window),
        store,
        read,
        lambda candidate: candidate == key,
        key,
        VisibilityScope.GROUP,
        records[-1:],
        sources[-1:],
        records[:-1],
    )
    assert reads == expected == [item.inbox_id for item in picked]


@pytest.mark.parametrize("side", [512, 1024])
def test_compression_preserves_original_and_alpha(side: int) -> None:
    for size in [(1200, 600), (8, 4)]:
        output = BytesIO()
        Image.new("RGBA", size, (10, 20, 30, 5)).save(output, format="PNG")
        raw = output.getvalue()
        compressed, mime = prepare_vision_image(raw, "image/png", side)
        with Image.open(BytesIO(compressed)) as resized, Image.open(BytesIO(raw)) as original:
            assert mime == "image/png" and "A" in resized.getbands() and original.size == size
            assert resized.width == min(side, size[0]) and resized.height == resized.width // 2


def test_tiny_gif_uses_bounded_sheet_without_enlarging_frames() -> None:
    output = BytesIO()
    frames = [Image.new("RGB", (8, 4), color) for color in ("red", "blue")]
    frames[0].save(output, format="GIF", save_all=True, append_images=frames[1:])
    data, mime = prepare_vision_image(output.getvalue(), "image/gif", 512)
    with Image.open(BytesIO(data)) as image:
        assert mime == "image/jpeg" and image.size == (16, 4)


def test_ordinary_static_images_keep_decode_bounds_and_validate_format() -> None:
    data = image_bytes("red", size=(4, 4))
    with pytest.raises(ValueError):
        prepare_vision_image(data, "image/jpeg", 512)
    with pytest.raises(ValueError):
        prepare_vision_image(data + bytes(8 * 1024 * 1024), "image/png", 512)
    with pytest.raises(ValueError):
        prepare_vision_image(image_bytes("red", size=(4001, 4000)), "image/png", 512)


@pytest.mark.asyncio
async def test_bad_image_skipped_and_next_valid_source_returned(tmp_path: Path) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    rows = []
    for name in ("valid", "damaged", "missing", "offline"):
        original = store.add(source(name, name))
        assert original
        rows.append(original)

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        if attachment.file_id == "offline":
            raise OSError("fixture")
        if attachment.file_id == "missing":
            return None
        return (
            image_bytes("green", size=(4, 4)) if attachment.file_id == "valid" else b"invalid",
            "image/png",
        )

    key = rows[0].conversation
    records = [record(row.id, row.perception.attachments[0].file_id, now) for row in rows]
    picked = await select_vision_images(
        VisionConfig(),
        store,
        read,
        lambda _: True,
        key,
        VisibilityScope.GROUP,
        records,
        [row.perception for row in rows],
        [],
    )
    assert [item.inbox_id for item in picked] == [rows[0].id]
