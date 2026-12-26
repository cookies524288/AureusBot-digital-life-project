"""同会话选图只读原件，使用合成 PNG，不接真实 QQ。"""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from sqlite3 import Connection

import pytest
from PIL import Image

from aureus.channels.qq import QQChannel
from aureus.channels.qq_inbound import apply_forward_data
from aureus.common import ManualClock, QQConfig, VisionConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import InboxMedia, StickerReads
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import (
    MediaReference,
    MessageRoute,
    Perception,
    TrustLevel,
)
from aureus.heartbeat.vision_selection import (
    StickerSelection,
    prepare_vision_image,
    select_vision_images,
    visible_images,
)
from aureus.memory import EmojiStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event


def image_bytes(
    color: str, *, size: tuple[int, int] = (1200, 600), compress_level: int = 6
) -> bytes:
    output = BytesIO()
    Image.new("RGB", size, color).save(output, format="PNG", compress_level=compress_level)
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
    payloads = {"same": image_bytes("red", compress_level=0), "emoji": image_bytes("blue")}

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


async def _no_model(request: OrganRequest) -> OrganResponse:
    pytest.fail(f"Selection called {request.organ_id}")


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [0, 1, 2, 3])
async def test_sticker_and_ordinary_candidates_share_newest_first_budget(
    tmp_path: Path, limit: int
) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    raw = {name: image_bytes(name) for name in ("red", "green", "blue")}
    old = store.add(source("old", "blue", emoji=True))
    earlier = store.add(source("earlier", "green"))
    latest = store.add(
        replace(
            source("latest", "red"),
            content="【表情包】这段用户文字不代表已经识别。",
            attachments=(
                MediaReference("image", "red"),
                MediaReference("image", "red-copy", is_emoji=True),
                MediaReference("image", "quoted", is_emoji=True, forward_sender="someone"),
                MediaReference("image", "offline", is_emoji=True),
            ),
        )
    )
    assert old and earlier and latest
    store.mark_read([old.id, earlier.id])
    key = latest.conversation
    config = VisionConfig(max_images_per_request=limit)
    media = InboxMedia(_no_model, inbox_store=store)
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return raw[attachment.file_id], "image/png"

    media.read = read
    cached: StickerReads = {(latest.id, 1): (raw["red"], "image/png"), (latest.id, 3): None}
    stickers = StickerSelection(media, cached)
    stickers.enriched.set()
    selected = await select_vision_images(
        config,
        store,
        read,
        lambda _: True,
        key,
        VisibilityScope.GROUP,
        [inbox_message_to_record(latest)],
        [latest.perception],
        [inbox_message_to_record(row) for row in (old, earlier, latest)],
        stickers=stickers,
    )
    assert stickers.ordinary_positions == set([(latest.id, 0), (earlier.id, 0)][:limit])
    assert [item.attachment.file_id for item in selected] == ["red-copy", "green", "blue"][:limit]
    assert reads == ["red", "green", "blue"][:limit]
    if limit:
        assert selected[0].image.source_label.endswith(f"来信 m{latest.id} · 表情包")
        with Image.open(BytesIO(selected[0].image.data)) as sticker:
            assert sticker.size == (256, 128)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["resolved", "late-caption", "forbidden", "withdrawn", "banned", "missing", "damaged"]
)
async def test_sticker_rechecks_eligibility_without_losing_late_caption_race(
    tmp_path: Path, change: str
) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    clock = ManualClock(now)
    store = InboxStore(tmp_path / "inbox.db", clock)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    row = store.add(source("sticker", "red", emoji=True))
    assert row
    store.mark_read([row.id])
    key = row.conversation
    config = VisionConfig()
    media = InboxMedia(_no_model, catalog, store)
    raw = image_bytes("red")
    allowed = True
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        nonlocal allowed
        reads.append(attachment.file_id)
        if change == "forbidden":
            allowed = False
        if change == "missing":
            return None
        return (b"bad" if change == "damaged" else raw), "image/png"

    media.read = read
    stickers = StickerSelection(media)
    note = InboxImageNote("vlm", "橘猫在窗边举起左爪。")
    if change == "resolved":
        assert store.save_image_note(row.id, row.perception, 0, note)
    stickers.enriched.set()
    selected = await select_vision_images(
        config,
        store,
        read,
        lambda _: allowed,
        key,
        VisibilityScope.GROUP,
        (),
        (),
        [inbox_message_to_record(row)],
        stickers=stickers,
    )
    assert reads == ([] if change == "resolved" else ["red"])
    if change in {"resolved", "forbidden", "missing", "damaged"}:
        assert not selected
        return
    [sticker] = selected
    assert visible_images(store, key, selected, media) == (sticker.image,)
    if change == "withdrawn":
        store.mark_recalled(key, "sticker")
    elif change == "banned":
        digest = catalog.collect(raw).digest
        assert digest
        catalog.set_status(digest, is_registered=False, is_banned=True)
    else:
        assert store.save_image_note(row.id, row.perception, 0, note)
    dispatched = visible_images(store, key, selected, media)
    assert dispatched == ((sticker.image,) if change == "late-caption" else ())


async def _mixed_message(
    store: InboxStore, *, private: bool = False, message_id: int = 1234
) -> InboxMessage:
    admitted: list[InboxMessage] = []
    channel = QQChannel(
        QQConfig(account_id=str(ACCOUNT)),
        None,
        Receiver(),
        lambda sender: sender == "3001",
        inbox_store=store,
        clock=ManualClock(datetime(2026, 11, 28, tzinfo=UTC)),
        on_inbox_message=admitted.append,
    )
    await channel._receive(
        event(
            message_id,
            3001,
            [
                {"type": "image", "data": {"file": "direct"}},
                {"type": "text", "data": {"text": "看图 "}},
                {"type": "forward", "data": {"id": "bundle"}},
            ],
            group=None if private else GROUP,
            sender={"nickname": "原昵称", "card": "群名片"},
        )
    )
    [row] = admitted
    assert row.perception.trust is (
        TrustLevel.VERIFIED_USER if private else TrustLevel.VERIFIED_CONTACT
    )
    return row


def _resolve(store: InboxStore, row: InboxMessage, case: str) -> None:
    if case == "recalled":
        store.mark_recalled(row.conversation, "1234")
        return
    if case == "forward":
        nodes = [
            {
                "nickname": "转发者",
                "message": [
                    {"type": "text", "data": {"text": "样例"}},
                    {"type": "image", "data": {"file": "quoted"}},
                ],
            }
        ]
        apply_forward_data(store, row, {"bundle": nodes}, lambda: True)
        return
    original = row.perception
    direct = original.attachments[0]
    if case == "replaced":
        direct = replace(direct, file_id="different")
    text = "已更改 " if case == "edited" else "看图 "
    updated = replace(
        original,
        content=("已更改 " if case == "forged-content" else text) + "[合并转发] 样例…",
        components=(
            original.components[0],
            replace(original.components[1], text=text),
            replace(
                original.components[2],
                text="转发者：样例",
                forward_preview="[合并转发] 样例…",
                forward_id="another" if case == "another-card" else "bundle",
                attachment_indices=(1,),
            ),
        ),
        attachments=(direct, MediaReference("image", "quoted", forward_sender="other")),
    )
    store.enrich_forwards(row, updated, current=lambda: True)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case", ["notice", "forward", "replaced", "edited", "another-card", "trust"]
)
async def test_matching_uses_inbox_identity_and_original_attachment(
    tmp_path: Path, case: str
) -> None:
    now = datetime(2026, 11, 28, tzinfo=UTC)
    store = InboxStore(tmp_path / "inbox.db", ManualClock(now))
    row = await _mixed_message(store)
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
    elif case == "trust":
        messages, history, sources = (
            [item],
            [],
            [replace(row.perception, trust=TrustLevel.UNVERIFIED)],
        )
    else:
        _resolve(store, row, case)
        messages, history, sources = [item], [], [row.perception]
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


_FORWARD_CHANGES = ["forward", "replaced", "edited", "another-card", "forged-content", "recalled"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["lookup", "dispatch"])
@pytest.mark.parametrize("case", _FORWARD_CHANGES)
async def test_forward_resolves_during_vision_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, stage: str
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(datetime(2026, 11, 28, tzinfo=UTC)))
    row = await _mixed_message(store, private=stage == "dispatch")
    lookup = store.get_visible_message
    reads: list[str] = []

    def resolve_after_lookup(key: ConversationKey, identifier: int) -> InboxMessage | None:
        snapshot = lookup(key, identifier)
        _resolve(store, row, case)
        return snapshot

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return image_bytes("green", size=(4, 4)), "image/png"

    if stage == "lookup":
        monkeypatch.setattr(store, "get_visible_message", resolve_after_lookup)
    selected = await select_vision_images(
        VisionConfig(),
        store,
        read,
        lambda _: True,
        row.conversation,
        row.perception.visibility,
        [inbox_message_to_record(row)],
        [row.perception],
        [],
    )
    if stage == "dispatch":
        _resolve(store, row, case)
    assert reads == (["direct"] if stage == "dispatch" or case == "forward" else [])
    images = visible_images(store, row.conversation, selected)
    assert [image.record_id for image in images] == ([row.id] if case == "forward" else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["save", "read"])
@pytest.mark.parametrize("case", _FORWARD_CHANGES)
async def test_archive_tracks_only_the_original_direct_picture(
    tmp_path: Path, case: str, stage: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    row = await _mixed_message(store)
    archive = InboxMediaArchive(
        path, tmp_path / "media", clock, max_bytes=1000, total_bytes=1000, retention_days=1
    )
    direct = row.perception.attachments[0]
    original = image_bytes("green", size=(4, 4)), "image/png"
    if stage == "save":
        _resolve(store, row, case)
    archive.save(row, direct, *original)
    if stage == "read":
        _resolve(store, row, case)
    assert archive.read(row, direct) == (original if case == "forward" else None)
    current = store.get_visible_message(row.conversation, row.id)
    if current is not None:
        assert archive.read(current, current.perception.attachments[1]) is None
        if stage == "save":
            assert archive.read(current, direct) == (original if case == "forward" else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("pathway", ["cached", "recall"])
@pytest.mark.parametrize("case", [*_FORWARD_CHANGES, "rename"])
async def test_caption_read_across_forward_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, pathway: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    note = InboxImageNote("vlm_direct", "绿色方块")
    data = image_bytes("green", size=(4, 4))
    reads: list[str] = []

    async def no_call(request: OrganRequest) -> OrganResponse:
        pytest.fail(request.organ_id)

    async def read(source: Perception, item: MediaReference) -> tuple[bytes, str]:
        reads.append(item.file_id)
        return data, "image/png"

    media = InboxMedia(no_call, inbox_store=store)
    media.read = read
    if pathway == "recall":
        archive = InboxMediaArchive(
            path, tmp_path / "media", clock, max_bytes=1000, total_bytes=1000, retention_days=1
        )
        original = await _mixed_message(store, message_id=1233)
        archive.save(original, original.perception.attachments[0], data, "image/png")
        media.caption_index = InboxImageIndex(
            path,
            no_call,
            lambda: False,
            clock=clock,
            files=InboxMediaFiles(tmp_path / "media", 1000),
        )
        row = await _mixed_message(store)
    else:
        original = row = await _mixed_message(store)
    assert store.save_image_note(original.id, original.perception, 0, note)

    def change_after_lookup(snapshot: InboxMessage) -> InboxMessage:
        if case == "rename":
            return replace(
                snapshot, perception=replace(snapshot.perception, sender_nickname="新昵称")
            )
        _resolve(store, row, case)
        return snapshot

    if pathway == "cached":
        batch = store.get_messages_by_ids

        def change_after_page(
            identifiers: Iterable[int],
            *,
            connection: Connection | None = None,
            include_archived: bool = False,
        ) -> dict[int, InboxMessage]:
            page = batch(identifiers, connection=connection, include_archived=include_archived)
            if connection is None:
                page[row.id] = change_after_lookup(page[row.id])
            return page

        monkeypatch.setattr(store, "get_messages_by_ids", change_after_page)
    else:
        lookup = store.get_visible_message

        def change_after_one(key: ConversationKey, identifier: int) -> InboxMessage:
            snapshot = lookup(key, identifier)
            assert snapshot
            return change_after_lookup(snapshot)

        monkeypatch.setattr(store, "get_visible_message", change_after_one)
    records = [inbox_message_to_record(row)]
    if pathway == "cached":
        [rendered] = await media.cached_descriptions(records, row.conversation)
    else:
        [rendered] = await media.recall_earlier_images(
            records, row.conversation, ModelPreference.PREFERRED
        )
    accepted = case in ("forward", "rename")
    assert rendered.content.count(note.value) == int(accepted)
    assert reads == (["direct"] if accepted and pathway == "recall" else [])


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
        compressed, mime = prepare_vision_image(raw, "image/png", side, threshold_mb=0)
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
