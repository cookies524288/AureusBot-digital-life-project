"""用合成附件和假器官验证收件箱图片说明的生成与保存。"""

from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from json import JSONDecodeError
from pathlib import Path
from sqlite3 import OperationalError

import pytest
from PIL import Image

from aureus.channels.onebot import decode_message
from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.common.sqlite import open_connection
from aureus.heartbeat.context import _dialogue_line, prompt_speakers
from aureus.heartbeat.deferred_image import CatalogMutations, DeferredImages
from aureus.heartbeat.emoji_match import EmojiImageMatcher, EmojiMatch
from aureus.heartbeat.inbox_media import (
    DeferredImage,
    InboxMedia,
    StickerReads,
    with_image_placeholders,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxStore
from aureus.heartbeat.language_runner import trimmed_learning_sample
from aureus.heartbeat.media_context import media_witnesses
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.memory.emoji import EmojiStore
from aureus.memory.emoji_types import EmojiTags
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.memory.test_emoji import _png

NOW = datetime(2026, 11, 28, tzinfo=UTC)
ROUTE = MessageRoute("1", "group", "2", "platform-image")


def _source(*, emoji: bool = False) -> Perception:
    return Perception(
        "qq",
        "sender",
        "请看图",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=ROUTE,
        attachments=(MediaReference("image", "image.png", emoji),),
    )


def _record(identifier: int) -> TimelineRecord:
    return TimelineRecord(
        id=1,
        timestamp=NOW,
        actor_type=ActorType.PERSON,
        event_type="message",
        content="请看图",
        visibility=VisibilityScope.GROUP,
        metadata={"inbox_message_id": identifier},
    )


@pytest.mark.parametrize("bare", [False, True])
def test_unresolved_sticker_mixed_with_text_keeps_one_marker(tmp_path: Path, bare: bool) -> None:
    parts = [{"type": "image", "data": {"file": "sticker", "sub_type": 1}}]
    if not bare:
        parts.insert(0, {"type": "text", "data": {"text": "这是什么？"}})
    source = decode_message(event(123, 899, parts, group=GROUP), str(ACCOUNT))
    assert source
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    row = store.add(source)
    assert row
    record = inbox_message_to_record(row)
    [rendered] = with_image_placeholders([record], [source])
    assert rendered.content.count("【表情包】") == 1
    assert bare or "这是什么？" in rendered.content


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("开心，挥手", True),
        ("开心，挥手，橘猫，白爪，眨眼，打招呼", True),
        ("猫", False),
        ("开心，开心", False),
        ("猫在看，狗在跑", False),
        ("橘猫举起左爪，旁边写着早上好。", False),
    ],
)
def test_scoped_sticker_labels_do_not_suppress_vision(text: str, missing: bool) -> None:
    async def no_model(_request: OrganRequest) -> OrganResponse:
        pytest.fail("No model should run")

    flow = InboxMedia(no_model)
    note = InboxImageNote("vlm", text)
    assert flow.unresolved_sticker(note) is missing
    assert flow.sticker_visible(note, sha256(b"synthetic").hexdigest())


@pytest.mark.parametrize("excluded", ["banned", "removed", "rejected"])
def test_unmatched_sticker_still_respects_catalog_exclusions(tmp_path: Path, excluded: str) -> None:
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", ManualClock(NOW))
    catalog.open()
    entry = catalog.collect(_png("blue"))
    assert entry.digest

    async def no_model(_request: OrganRequest) -> OrganResponse:
        pytest.fail("No model should run")

    media = InboxMedia(no_model, catalog, collect_emojis=False, image_match_enabled=False)
    assert media.unresolved_sticker(None, entry.digest)
    if excluded == "banned":
        assert catalog.update_catalog(entry.digest, is_banned=True)
    elif excluded == "rejected":
        assert catalog.review_catalog(entry.digest, "rejected")
    else:
        assert catalog.set_removed([entry.entry_key], True)
    assert not media.unresolved_sticker(None, entry.digest)
    assert not media.sticker_visible(None, entry.digest)


@pytest.mark.asyncio
async def test_current_sticker_reads_keep_positions_without_waiting_for_a_worker(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    scene, legacy = _png("red"), _png("green")
    digest, _ = catalog.upload(scene, registration_description="红色方块占满画面。")
    old = catalog.collect(legacy).digest
    assert old and catalog.register_recognition(old, EmojiTags(("开心",), ("猫",)))
    source = replace(
        _source(emoji=True),
        attachments=(
            MediaReference("image", "scene", True),
            MediaReference("image", "not-found", True),
            MediaReference("image", "legacy", True),
            MediaReference("image", "quoted", True, forward_sender="转发者"),
        ),
    )
    row = inbox.add(source)
    assert row
    calls: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str] | None:
        calls.append(item.file_id)
        if item.file_id == "not-found":
            return None
        return (scene if item.file_id == "scene" else legacy), "image/png"

    async def no_model(_request: OrganRequest) -> OrganResponse:
        pytest.fail("No model should run")

    matcher = EmojiImageMatcher(catalog, no_model, HeartbeatConfig(), lambda: ())
    flow = InboxMedia(no_model, catalog, inbox, image_matcher=matcher, collect_emojis=False)
    flow.read = read
    reads: StickerReads = {}
    [record] = await flow.enrich(
        [inbox_message_to_record(row)], [source], ModelPreference.PREFERRED, sticker_reads=reads
    )
    assert calls == ["scene", "not-found", "legacy"]
    assert reads == {
        (row.id, 0): (scene, "image/png"),
        (row.id, 1): None,
        (row.id, 2): (legacy, "image/png"),
    }
    [rendered] = with_image_placeholders([record], [source])
    assert rendered.content.count("【表情包】") == 3
    for position, identity, missing in [(0, digest, False), (2, old, True)]:
        snapshot = inbox.get_visible_image(row.conversation, row.id, position)
        assert snapshot and snapshot[2]
        assert flow.unresolved_sticker(snapshot[2], identity) is missing
        assert flow.sticker_visible(snapshot[2], identity)
    note = InboxImageNote("emoji_catalog", old, exact_emoji=True)
    assert not flow.unresolved_sticker(note, digest)
    assert catalog.fill_missing_scene(old, "绿底的小猫在挥手。")
    assert not flow.unresolved_sticker(note, old)
    assert flow.sticker_visible(note, old)
    assert catalog.update_catalog(old, is_banned=True)
    assert not flow.sticker_visible(note, old)
    assert not flow.unresolved_sticker(None, old)


@pytest.mark.asyncio
async def test_robot_mark_filters_learning_and_collection_until_removed(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "test.db"
    people = PeopleDirectory(path, clock)
    people.open()
    try:
        sender = people.meet("qq", "sender")
        store = EmojiStore(path, tmp_path / "memory", clock)
        store.open()
        source = _source(emoji=True)
        record = _record(1).model_copy(
            update={
                "actor_id": "sender",
                "metadata": {
                    "channel": "qq",
                    "account_id": "1",
                    "message_type": "group",
                    "recipient_id": "2",
                    "inbox_message_id": 1,
                    "source_message_id": "platform-image",
                },
            }
        )
        buffer = BytesIO()
        Image.new("RGB", (4, 4), "blue").save(buffer, format="PNG")

        async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
            return buffer.getvalue(), "image/png"

        async def no_model(_request: OrganRequest) -> OrganResponse:
            pytest.fail("没有启用器官")

        flow = InboxMedia(no_model, store, robot_sender=people.robots.is_robot_account)
        flow.read = read
        assert people.robots.mark_robot(
            sender.id, by="planner", verified=False, reason="自称机器人"
        )
        for marked in (True, False):
            if not marked:
                assert people.robots.unmark_robot(sender.id, by="planner")
            [prompt] = prompt_speakers([record], people.robots.is_robot_account)
            rendered = _dialogue_line(prompt, "维护员", None)
            assert rendered.count("该用户为机器人，无需回复该消息") == int(marked)
            assert (
                trimmed_learning_sample(record, people.robots.is_robot_account) is None
            ) == marked
            await flow.enrich([record], [source], ModelPreference.PREFERRED)
            assert len(store.browse("", 0, 10)) == int(not marked)
            assert record.content == "请看图" and "robot_sender" not in record.metadata
    finally:
        people.close()


@pytest.mark.asyncio
async def test_robot_mark_during_emoji_analysis_prevents_registration(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    source = _source(emoji=True)
    marked = False
    buffer = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(buffer, format="PNG")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return buffer.getvalue(), "image/png"

    async def mark(request: OrganRequest) -> OrganResponse:
        nonlocal marked
        marked = True
        return OrganResponse(
            request.organ_id,
            '{"description":"橘猫举起左爪。","emotion_tags":["开心"],"content_tags":["挥手"]}',
        )

    media = InboxMedia(mark, catalog, robot_sender=lambda *_: marked)
    media.read = read
    media.available = frozenset({"vlm"})
    deferred: list[DeferredImage] = []
    await media.enrich([_record(1)], [source], ModelPreference.PREFERRED, deferred=deferred)
    [item] = deferred
    note = await item.recognize()
    assert note == InboxImageNote("vlm", "橘猫举起左爪。")
    [entry] = catalog.browse("", 0, 1)
    assert not entry.description and not entry.tags
    assert not catalog.candidates()


@pytest.mark.asyncio
async def test_cached_ordinary_image_description_replaces_placeholder(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None
    key = message.conversation
    record = _record(message.id).model_copy(
        update={
            "content": "[图片]",
            "metadata": {
                "inbox_message_id": message.id,
                "channel": key.platform,
                "account_id": key.account_id,
                "message_type": key.kind,
                "recipient_id": key.recipient_id,
                "message_id": ROUTE.message_id,
            },
        }
    )

    async def call(request: OrganRequest) -> OrganResponse:
        pytest.fail("缓存图注不调用器官")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        pytest.fail("缓存图注不读附件字节")

    flow = InboxMedia(call, inbox_store=store)
    flow.read = read
    [unchanged] = await flow.cached_descriptions([record], key)
    assert unchanged.content == "[图片]"
    legacy = InboxImageNote("vlm", "一张合成蓝图")
    assert store.save_image_note(message.id, source, 0, legacy)
    [enriched] = await flow.cached_descriptions([record], key)
    assert enriched.content == "[图片：一张合成蓝图]（历史说明）"
    assert not flow.reply_scene(key, message.id, source, 0, None)
    assert flow.media
    [witness] = media_witnesses(enriched)
    assert not flow.media.invalid([witness])
    direct = InboxImageNote("vlm_direct", "一张新版蓝图")
    assert store.save_image_note(message.id, source, 0, direct, expected_note=legacy)
    assert flow.media.invalid([witness]) == {witness}
    [current] = await flow.cached_descriptions([enriched], key)
    assert current.content == f"{source.content}\n[图片：一张新版蓝图]"
    assert flow.reply_scene(key, message.id, source, 0, None) == direct.value


@pytest.mark.asyncio
async def test_disabled_image_file_does_not_displace_sticker_or_skip_document() -> None:
    vision = VisionConfig(background_descriptions=False, background_description_limit=1)
    source = _source(emoji=True)
    source = replace(
        source,
        attachments=(
            *source.attachments,
            MediaReference("file", "photo", name="photo.png"),
            MediaReference("file", "document", name="text.txt"),
        ),
    )
    pending = DeferredImages(vision.background_description_limit)
    reads: list[str] = []
    picture = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(picture, format="PNG")

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        if attachment.file_id == "document":
            return b"sample document", "text/plain"
        return picture.getvalue(), "image/png"

    async def no_model(_request: OrganRequest) -> OrganResponse:
        pytest.fail("Media lookup must not run the VLM in the foreground")

    media = InboxMedia(no_model, vision=vision)
    media.available = frozenset({"vlm"})
    media.read = read
    [record] = await media.enrich(
        [_record(1)], [source], ModelPreference.PREFERRED, deferred=pending
    )
    assert reads == ["image.png", "photo", "document"]
    assert "sample document" in record.content
    [sticker] = pending
    assert sticker.position == 0


@pytest.mark.asyncio
async def test_ordinary_image_enrichment_never_reads_or_calls_vlm(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None

    async def call(_request: OrganRequest) -> OrganResponse:
        pytest.fail("普通图片不在前台调用器官")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        pytest.fail("普通图片不在前台读取原件")

    flow = InboxMedia(call, inbox_store=store)
    flow.read = read
    [unchanged] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)
    assert unchanged.content == "请看图"
    flow.available = frozenset({"vlm"})
    [unchanged] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)
    assert unchanged.content == "请看图"
    saved = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert saved is not None and saved[2] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("collect_emojis", [True, False])
@pytest.mark.parametrize("embedding_available", [True, False])
@pytest.mark.parametrize("robot", [False, True])
async def test_exact_sendable_digest_reuses_catalog_without_embedding_or_collection(
    tmp_path: Path,
    collect_emojis: bool,
    embedding_available: bool,
    robot: bool,
) -> None:
    clock = ManualClock(NOW)
    emoji_store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emoji_store.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    photo = BytesIO()
    Image.new("RGB", (4, 4), "red").save(photo, "PNG")
    image = photo.getvalue()
    digest, _ = emoji_store.upload(image, registration_description="精确摘要描述")
    source = _source(emoji=True)
    message = inbox.add(source)
    assert message is not None
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        pytest.fail("精确摘要命中不得调用模型")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return image, "image/png"

    matcher = EmojiImageMatcher(emoji_store, call, HeartbeatConfig(), lambda: ((1, "space"),))
    flow = InboxMedia(
        call,
        emoji_store,
        inbox,
        image_matcher=matcher,
        collect_emojis=collect_emojis,
        robot_sender=lambda _channel, _sender: robot,
    )
    flow.available = frozenset({"image_embedding", "vlm"} if embedding_available else {"vlm"})
    flow.read = read
    indexed: list[bytes] = []

    async def index(_source: Perception, _attachment: MediaReference, data: bytes) -> None:
        indexed.append(data)

    flow.index_image = index
    before = emoji_store.candidates()[0].collection_count
    deferred: list[DeferredImage] = []
    [enriched] = await flow.enrich(
        [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
    )

    saved = inbox.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert enriched.content.endswith("【表情包】精确摘要描述")
    assert requests == [] and indexed == [] and deferred == []
    assert saved is not None and saved[2] == InboxImageNote(
        "emoji_catalog", digest, exact_emoji=True
    )
    assert emoji_store.candidates()[0].collection_count == before


@pytest.mark.asyncio
@pytest.mark.parametrize("receipt", ["exact", "no_collection", "robot", "unsaved", "forward"])
async def test_only_saved_exact_sticker_hit_restores_missing_original(
    tmp_path: Path, receipt: str
) -> None:
    clock = ManualClock(NOW)
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    catalog.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    with BytesIO() as buffer:
        Image.new("RGB", (4, 4), "blue").save(buffer, "GIF")
        image = buffer.getvalue()
    digest, _ = catalog.upload(image, registration_description="蓝色方块")
    before = catalog.catalog_entry(f"asset:{digest}")
    path = tmp_path / "memory" / "attachments" / digest
    path.unlink()
    catalog.refresh_sendable_pool()
    assert catalog.candidate_count() == 0
    source = _source(emoji=True)
    if receipt == "forward":
        source = replace(source, attachments=(replace(source.attachments[0], forward_sender="甲"),))
    message = inbox.add(source)
    assert message is not None

    async def call(_request: OrganRequest) -> OrganResponse:
        pytest.fail("原件恢复不应调用模型")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return image, "image/gif"

    flow = InboxMedia(
        call,
        catalog,
        inbox,
        image_matcher=EmojiImageMatcher(catalog, call, HeartbeatConfig(), lambda: ()),
        collect_emojis=receipt != "no_collection",
        robot_sender=lambda _channel, _sender: receipt == "robot",
    )
    flow.read = read
    identifier = message.id + 1 if receipt == "unsaved" else message.id
    await flow.enrich([_record(identifier)], [source], ModelPreference.PREFERRED)
    if receipt == "exact":
        assert catalog.candidate_count() == 1 and catalog.read_sendable(digest) == image
        assert catalog.catalog_entry(f"asset:{digest}") == before
    else:
        assert not path.exists() and catalog.candidate_count() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("matching", [False, True])
async def test_disabled_collection_does_not_register_vlm_recognition(
    tmp_path: Path, matching: bool
) -> None:
    clock = ManualClock(NOW)
    emoji_store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emoji_store.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = _source(emoji=True)
    message = inbox.add(source)
    assert message is not None
    image = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(image, "PNG")
    incoming = image.getvalue()
    organs: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        organs.append(request.organ_id)
        return OrganResponse(request.organ_id, '{"emotion_tags":["开心"],"content_tags":["挥手"]}')

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return incoming, "image/png"

    if not matching:
        emoji_store.upload(incoming, registration_description="匹配已关闭")
    matcher = EmojiImageMatcher(emoji_store, call, HeartbeatConfig(), lambda: ())
    flow = InboxMedia(
        call,
        emoji_store,
        inbox,
        collect_emojis=False,
        image_matcher=matcher,
        image_match_enabled=matching,
    )
    flow.available = frozenset({"vlm"})
    flow.read = read
    before = emoji_store.browse("", 0, 10)
    deferred: list[DeferredImage] = []
    [enriched] = await flow.enrich(
        [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
    )

    assert enriched.content == source.content and organs == []
    [recognition] = deferred
    assert await recognition.recognize() == InboxImageNote("vlm", "开心，挥手")
    assert organs == ["vlm"]
    assert emoji_store.browse("", 0, 10) == before
    saved = inbox.get_visible_image(message.conversation, message.id, 0)
    assert saved is not None and saved[2] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", [OperationalError("目录读取失败"), JSONDecodeError("无效标签", "{", 0)]
)
async def test_exact_catalog_read_failure_falls_back_to_vlm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: Exception,
) -> None:
    clock = ManualClock(NOW)
    emoji_store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emoji_store.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = _source(emoji=True)
    message = inbox.add(source)
    assert message is not None
    image = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(image, "PNG")
    incoming = image.getvalue()
    organs: list[str] = []

    def broken_lookup(_digest: str, *, exact: bool) -> None:
        assert exact
        raise failure

    monkeypatch.setattr(emoji_store, "read_incoming_catalog_match", broken_lookup)

    async def call(request: OrganRequest) -> OrganResponse:
        organs.append(request.organ_id)
        return OrganResponse(request.organ_id, '{"emotion_tags":["开心"],"content_tags":["挥手"]}')

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return incoming, "image/png"

    matcher = EmojiImageMatcher(emoji_store, call, HeartbeatConfig(), lambda: ((1, "space"),))
    flow = InboxMedia(call, emoji_store, inbox, image_matcher=matcher, collect_emojis=False)
    flow.available = frozenset({"image_embedding", "vlm"})
    flow.image_spaces = ((1, "space"),)
    flow.read = read
    deferred: list[DeferredImage] = []
    with caplog.at_level("DEBUG", logger="aureus.heartbeat.inbox_media"):
        [enriched] = await flow.enrich(
            [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
        )

    assert enriched.content == source.content and organs == []
    [recognition] = deferred
    assert await recognition.recognize() == InboxImageNote("vlm", "开心，挥手")
    assert organs == ["vlm"]
    assert emoji_store.browse("", 0, 10) == []
    assert any(entry.exc_info and entry.exc_info[1] is failure for entry in caplog.records)


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
async def test_single_space_vector_hit_embeds_once_and_skips_vlm(
    tmp_path: Path, legacy: bool
) -> None:
    clock = ManualClock(NOW)
    emoji_store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emoji_store.open()
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), "red").save(image_buffer, "PNG")
    catalog_image = image_buffer.getvalue()
    if legacy:
        digest = emoji_store.collect(catalog_image).digest
        assert digest and emoji_store.register_recognition(digest, EmojiTags(("开心",), ("猫",)))
        assert emoji_store.update_catalog(digest, is_registered=True)
        assert emoji_store.needs_scene(digest)
        description = "开心，猫"
    else:
        description = "向量命中描述"
        digest, _ = emoji_store.upload(catalog_image, registration_description=description)
    assert emoji_store.write_vector(digest, "image", "", "space", (1.0, 0.0))
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = _source(emoji=True)
    message = inbox.add(source)
    assert message is not None
    request_organs: list[str] = []
    synthetic = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(synthetic, "PNG")
    incoming = synthetic.getvalue()

    async def call(request: OrganRequest) -> OrganResponse:
        request_organs.append(request.organ_id)
        assert request.organ_id == "image_embedding"
        return OrganResponse(
            request.organ_id,
            "",
            metadata={"embedding_space": request.embedding_space},
            embeddings=((1.0, 0.0),),
        )

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return incoming, "image/png"

    matcher = EmojiImageMatcher(emoji_store, call, HeartbeatConfig(), lambda: ((1, "space"),))
    flow = InboxMedia(call, emoji_store, inbox, image_matcher=matcher)
    flow.available = frozenset({"image_embedding", "vlm"})
    flow.image_spaces = ((1, "space"),)
    flow.read = read
    indexed: list[bytes] = []

    async def index(_source: Perception, _attachment: MediaReference, data: bytes) -> None:
        indexed.append(data)

    flow.index_image = index
    deferred: list[DeferredImage] = []
    [enriched] = await flow.enrich(
        [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
    )

    saved = inbox.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert enriched.content.endswith(f"【表情包】{description}")
    assert request_organs == ["image_embedding"] and indexed == [] and deferred == []
    assert saved is not None and saved[2] == InboxImageNote("emoji_catalog", digest)
    incoming_digest = sha256(incoming).hexdigest()
    assert flow.unresolved_sticker(saved[2], incoming_digest)
    assert "相似候选，未确认" in enriched.content
    assert flow.sticker_visible(saved[2], incoming_digest)
    original = inbox_message_to_record(message)
    [before] = await flow.cached_descriptions([original], message.conversation)
    assert description in before.content and "相似候选，未确认" in before.content
    [entry] = emoji_store.browse("", 0, 10)
    assert entry.digest == digest and entry.description == description
    assert emoji_store.update_catalog(digest, is_registered=False)
    assert not flow.sticker_visible(saved[2], incoming_digest)
    [after] = await flow.cached_descriptions([original], message.conversation)
    assert description not in after.content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "spaces",
    [(), ((1, "space-without-vectors"),), ((1, "vector-space"), (2, "other-space"))],
)
async def test_missing_primary_match_falls_back_to_existing_emoji_vlm_flow(
    tmp_path: Path, spaces: tuple[tuple[int, str], ...]
) -> None:
    clock = ManualClock(NOW)
    emoji_store = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emoji_store.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = _source(emoji=True)
    message = inbox.add(source)
    assert message is not None
    image = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(image, "PNG")
    incoming = image.getvalue()
    catalog = BytesIO()
    Image.new("RGB", (4, 4), "red").save(catalog, "PNG")
    digest, _ = emoji_store.upload(catalog.getvalue(), registration_description="合成目录")
    assert emoji_store.write_vector(digest, "image", "", "vector-space", (1.0, 0.0))
    organs: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        organs.append(request.organ_id)
        return OrganResponse(
            request.organ_id,
            '{"description":"橘猫举起左爪。","emotion_tags":["开心"],"content_tags":["挥手"]}',
        )

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return incoming, "image/png"

    matcher = EmojiImageMatcher(emoji_store, call, HeartbeatConfig(), lambda: spaces)
    flow = InboxMedia(call, emoji_store, inbox, image_matcher=matcher)
    flow.available = frozenset({"image_embedding", "vlm"})
    flow.image_spaces = spaces
    flow.read = read
    deferred: list[DeferredImage] = []
    [enriched] = await flow.enrich(
        [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
    )

    assert enriched.content == source.content and organs == []
    pending = inbox.get_visible_image(message.conversation, message.id, 0)
    assert pending is not None and pending[2] is None
    [recognition] = deferred
    result = await recognition.recognize()
    [recognized] = emoji_store.browse("挥手", 0, 1, "known")
    assert organs == ["vlm"]
    assert recognized.digest is not None and recognized.description == "橘猫举起左爪。"
    assert recognized.tags == ("开心", "挥手")
    assert result == InboxImageNote("emoji_catalog", recognized.digest, exact_emoji=True)
    assert not emoji_store.allows_send(recognized.digest)
    deferred.clear()
    [again] = await flow.enrich(
        [_record(message.id)], [source], ModelPreference.PREFERRED, deferred=deferred
    )
    assert "【表情包】橘猫举起左爪。" in again.content
    assert not deferred and organs == ["vlm"]
    assert not emoji_store.allows_send(recognized.digest)


@pytest.mark.asyncio
async def test_ordinary_image_never_calls_emoji_matcher(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = inbox.add(source)
    assert message is not None
    organs: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        organs.append(request.organ_id)
        return OrganResponse("vlm", "普通图片说明")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return b"synthetic-image", "image/png"

    class FailingMatcher:
        async def match(
            self, data: bytes, mime: str, preference: ModelPreference
        ) -> EmojiMatch | None:
            pytest.fail("普通图片不应参与表情匹配")

        def update_spaces(self, spaces: tuple[tuple[int, str], ...]) -> None:
            pytest.fail("普通图片不应更新表情匹配空间")

    flow = InboxMedia(call, image_matcher=FailingMatcher())
    flow.available = frozenset({"vlm", "image_embedding"})
    flow.read = read
    [enriched] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)

    assert enriched.content == "请看图"
    assert organs == []


def test_save_image_note_reports_mismatch_and_bad_note_json_is_missing(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None
    assert not store.save_image_note(message.id, source, 0, InboxImageNote("document", "错误来源"))
    assert store.save_image_note(message.id, source, 0, InboxImageNote("vlm", "描述"))
    with closing(open_connection(tmp_path / "inbox.db")) as connection, connection:
        connection.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?", ("{", message.id)
        )
    corrupted = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert corrupted is not None and corrupted[2] is None
    with closing(open_connection(tmp_path / "inbox.db")) as connection, connection:
        connection.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?", ("[]", message.id)
        )
    malformed = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert malformed is not None and malformed[2] is None


@pytest.mark.asyncio
async def test_shared_sticker_rechecks_each_registration_and_never_evicts_existing_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = EmojiStore(tmp_path / "emoji.db", tmp_path / "media", ManualClock(NOW))
    catalog.open()
    original = _source(emoji=True)
    data = BytesIO()
    Image.new("RGB", (4, 4), "purple").save(data, "PNG")
    calls = 0
    registrations = 0
    register = catalog.register_recognition

    def count_registration(digest: str, tags: EmojiTags, *, description: str = "") -> bool:
        nonlocal registrations
        registrations += 1
        return register(digest, tags, description=description)

    monkeypatch.setattr(catalog, "register_recognition", count_registration)

    async def recognize(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse(
            "vlm", '{"description":"猫抬手","emotion_tags":["开心"],"content_tags":["挥手"]}'
        )

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return data.getvalue(), "image/png"

    marked: set[str] = set()
    media = InboxMedia(recognize, catalog, robot_sender=lambda _, sender: sender in marked)
    media.read = read
    media.available = frozenset({"vlm"})
    batch = DeferredImages(3)
    for index, sender in enumerate(("bot", "first", "second", "overflow"), 1):
        source = replace(original, sender_id=sender)
        await media.enrich([_record(index)], [source], ModelPreference.PREFERRED, deferred=batch)
    assert batch.declined_count == 1 and [item.identifier for item in batch] == [1, 2, 3]
    assert all(item.source_digest == sha256(data.getvalue()).hexdigest() for item in batch)
    bot, first, second = batch
    result = await bot.infer()
    assert result and calls == 1 and not registrations
    marked.add("bot")

    async def allowed() -> bool:
        return True

    mutations: CatalogMutations = {}
    assert await bot.apply(result, allowed, mutations) == InboxImageNote("vlm", "猫抬手")
    assert not registrations
    one = await first.apply(result, allowed, mutations)
    two = await second.apply(result, allowed, mutations)
    assert (
        one
        == two
        == InboxImageNote("emoji_catalog", sha256(data.getvalue()).hexdigest(), exact_emoji=True)
    )
    [entry] = catalog.browse("", 0, 1)
    assert entry.description == "猫抬手" and entry.grouped_tags == EmojiTags(
        emotion=("开心",), content=("挥手",)
    )
    assert registrations == 1
