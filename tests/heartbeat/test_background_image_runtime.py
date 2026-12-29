"""从假 QQ 来信到真实心跳投递，验证后台普通图识别不会挡住前台回复。"""

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from threading import get_ident

import pytest
from PIL import Image

from aureus.common import (
    BudgetCalendar,
    HeartbeatConfig,
    IndexingConfig,
    ManualClock,
    SafetyConfig,
    VisionConfig,
)
from aureus.common.sqlite import WriteGateTimeoutError
from aureus.heartbeat import (
    Heartbeat,
    MediaReference,
    MessageComponent,
    MessageKind,
    OutgoingMessage,
    Perception,
    TrustLevel,
    deferred_image,
)
from aureus.heartbeat.events import EVENT_BACKGROUND_IMAGES, EVENT_REPLY_DELIVERED, EVENT_SHUT_DOWN
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxStore
from aureus.heartbeat.inline_vision import without_vision
from aureus.heartbeat.main_loop import SHUTDOWN_REQUESTED
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.memory import EmojiStore, EmojiTags
from aureus.organs import CallAttempt, CallPurpose, OrganBus, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.timeline.database import AfterInsert
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize("gate_timeout", [False, True], ids=["sqlite-error", "write-gate-timeout"])
async def test_background_trace_write_failure_does_not_stop_live_group_reply(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    gate_timeout: bool,
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    replying, release, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()
    description = "合成图注"

    class GatedOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "vlm":
                await replying.wait()
                return OrganResponse("vlm", description)
            if request.context.get("task") == "reply":
                replying.set()
                await release.wait()
            return await super().call(request)

    organs = GatedOrgans()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        indexing=IndexingConfig(auto_build_enabled=False),
        vision=VisionConfig(enabled=False, background_descriptions=True),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    key = ConversationKey("qq", "bot", "group", "room")

    async def read(_source: Perception, _reference: MediaReference) -> tuple[bytes, str]:
        return image_bytes("purple", size=(4, 4)), "image/png"

    def acknowledge(message: OutgoingMessage) -> None:
        if message.kind == MessageKind.REPLY:
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery("synthetic-receipt")
            delivered.set()

    heart.attach_channel("qq", acknowledge, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda candidate: candidate == key)
    heart.set_inbox_attachment_reader(read)
    heart.update_available_organs(frozenset({"planner", "replyer", "vlm"}))
    if gate_timeout:
        write_record = timeline._write_record

        def write_with_timeout(
            listener_loop: asyncio.AbstractEventLoop | None,
            timestamp: datetime,
            event_type: str,
            content: str,
            actor_type: ActorType,
            actor_id: str,
            visibility: VisibilityScope,
            metadata: dict | None,
            in_transaction: Callable[[sqlite3.Connection], None] | None = None,
            after_insert: AfterInsert | None = None,
        ) -> TimelineRecord:
            if event_type == EVENT_BACKGROUND_IMAGES:
                raise WriteGateTimeoutError("timeline.write", path, 30.0)
            return write_record(
                listener_loop,
                timestamp,
                event_type,
                content,
                actor_type,
                actor_id,
                visibility,
                metadata,
                in_transaction,
                after_insert,
            )

        monkeypatch.setattr(timeline, "_write_record", write_with_timeout)
    else:
        with closing(sqlite3.connect(path, autocommit=True)) as connection:
            connection.execute("""
                CREATE TRIGGER reject_background_trace BEFORE INSERT ON timeline
                WHEN NEW.event_type = 'background_images'
                BEGIN SELECT RAISE(ABORT, 'synthetic background trace write failure'); END
                """)

    message = store.add(
        Perception(
            "qq",
            "owner",
            "看看这张图",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "incoming"),
            attachments=(MediaReference("image", "picture"),),
        )
    )
    assert message is not None
    running = asyncio.create_task(heart.run())
    receipt = asyncio.create_task(delivered.wait())
    with closing(timeline):
        try:
            async with asyncio.timeout(5):
                while heart.downtime is None:
                    await asyncio.sleep(0)
                heart.on_inbox_message(message)
                await replying.wait()
                await heart._wait_for_background_images()
                release.set()
                await asyncio.wait({receipt, running}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            release.set()
            heart.request_stop()
            receipt.cancel()
            await asyncio.gather(receipt, return_exceptions=True)
            await asyncio.wait_for(running, 5)
        assert delivered.is_set()
        assert len(timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))) == 1
        assert timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES)) == []
        (shutdown,) = timeline.query(TimelineQuery(event_type=EVENT_SHUT_DOWN))
        assert shutdown.metadata["reason"] == SHUTDOWN_REQUESTED
        image = store.get_visible_image(key, message.id, 0)
        assert image and image[2] == InboxImageNote("vlm_direct", description)
        expected_error = WriteGateTimeoutError if gate_timeout else sqlite3.IntegrityError
        (diagnostic,) = (
            record for record in caplog.records if "后台图片轨迹写入失败" in record.message
        )
        assert diagnostic.exc_info and isinstance(diagnostic.exc_info[1], expected_error)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("attachment", "describe", "index", "size", "collect"),
    [
        (MediaReference("image", "picture"), True, False, (4, 4), False),
        (MediaReference("image", "picture"), False, True, (4, 4), False),
        (MediaReference("image", "picture"), False, False, (4, 4), False),
        (MediaReference("image", "picture", is_emoji=True), False, False, (4, 4), False),
        (MediaReference("image", "picture", is_emoji=True), False, False, (4, 4), True),
        (MediaReference("image", "legacy", is_emoji=True), False, False, (4, 4), False),
        (MediaReference("image", "scene-only", is_emoji=True), False, False, (4, 4), False),
        (MediaReference("image", "scene-only", is_emoji=True), False, False, (4, 4), True),
        (MediaReference("image", "legacy-scene-only", is_emoji=True), False, False, (4, 4), False),
        (MediaReference("image", "new-direct", is_emoji=True), False, False, (4, 4), False),
        (MediaReference("image", "legacy-direct", is_emoji=True), False, False, (4, 4), True),
        (MediaReference("file", "picture", name="photo.png"), True, False, (4, 4), False),
        (MediaReference("file", "picture", name="photo.png"), False, False, (4, 4), False),
        (MediaReference("image", "picture"), True, False, (2160, 3840), False),
        (MediaReference("file", "picture", name="photo.png"), True, False, (2160, 3840), False),
        (MediaReference("image", "large"), True, False, (768, 1536), False),
        (MediaReference("file", "large", name="photo.png"), True, False, (768, 1536), False),
        (MediaReference("image", "custom"), True, False, (480, 960), False),
        (MediaReference("file", "custom", name="photo.png"), True, False, (480, 960), False),
    ],
    ids=[
        "slow-vlm",
        "only-index",
        "no-image-work",
        "unknown-emoji",
        "collected-emoji",
        "legacy-emoji",
        "scoped-scene-only",
        "collected-scene-only",
        "legacy-scene-only",
        "direct-sticker-before-scoped-scene",
        "direct-sticker-before-catalog-scene",
        "image-file",
        "disabled-image-file",
        "4k-image",
        "4k-file",
        "large-image",
        "large-file",
        "custom-threshold-image",
        "custom-threshold-file",
    ],
)
async def test_background_work_is_independent_of_text_delivery(
    tmp_path: Path,
    attachment: MediaReference,
    describe: bool,
    index: bool,
    size: tuple[int, int],
    collect: bool,
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    started, release = asyncio.Event(), asyncio.Event()
    expect_vlm = describe or attachment.is_emoji
    direct = attachment.file_id.endswith("-direct")
    description = (
        "橘猫举起左爪，旁边写着早上好。" if attachment.is_emoji else "紫色方块上有蓝色三角形"
    )
    large = attachment.file_id in {"large", "custom"}
    custom = attachment.file_id == "custom"
    default_threshold = VisionConfig().image_compression_threshold_mb
    threshold = 0.75 if custom else default_threshold
    payload = image_bytes("purple", size=size, compress_level=0 if large else 6)
    catalog = EmojiStore(path, tmp_path / "memory", clock) if attachment.is_emoji else None
    existing = None
    tags = EmojiTags(("开心",), ("挥手",))
    response_tags = EmojiTags() if attachment.file_id.endswith("scene-only") else tags
    if catalog is not None:
        catalog.open()
        if attachment.file_id.startswith("legacy"):
            digest = catalog.collect(payload).digest
            assert digest and catalog.register_recognition(digest, tags)
            existing = InboxImageNote("emoji_catalog", digest, exact_emoji=True)

    class GatedOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "vlm":
                self.requests.append(request)
                started.set()
                assert request.purpose == CallPurpose.OPTIONAL
                await release.wait()
                attempts = [CallAttempt("vision", "synthetic", 4, 2)]
                if attachment.is_emoji:
                    assert request.context["task"] == "emoji_grouped_tags"
                    return OrganResponse(
                        "vlm",
                        json.dumps(
                            {
                                "description": description,
                                "emotion_tags": response_tags.emotion,
                                "content_tags": response_tags.content,
                            }
                        ),
                        attempts=attempts,
                    )
                return OrganResponse("vlm", description, attempts=attempts)
            if request.organ_id == "image_embedding":
                self.requests.append(request)
                assert request.embedding_inputs == (payload,)
                return OrganResponse(
                    "image_embedding",
                    "",
                    embeddings=((1.0, 0.0),),
                    metadata={"embedding_space": "mock"},
                )
            return await super().call(request)

    organs = GatedOrgans()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            qq_emoji_collection_enabled=collect,
        ),
        emoji_store=catalog,
        indexing=IndexingConfig(auto_build_enabled=False),
        vision=VisionConfig(
            enabled=direct,
            background_descriptions=describe,
            image_max_side=768,
            image_compression_threshold_mb=threshold,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    sent: list[OutgoingMessage] = []
    reads: list[str] = []
    key = ConversationKey("qq", "bot", "group", "room")

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        assert ConversationKey.from_perception(source) == key
        reads.append(attachment.file_id)
        return payload, "image/png"

    def acknowledge(message: OutgoingMessage) -> None:
        sent.append(message)
        if message.kind == MessageKind.REPLY:
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery(f"synthetic-{len(sent)}")

    heart.attach_channel("qq", acknowledge, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda candidate: candidate == key)
    heart.set_inbox_attachment_reader(read)
    image_index = InboxImageIndex(path, organs.call, lambda: index, clock=clock)
    heart.set_inbox_image_indexer(image_index)
    available = {"planner", "replyer", "vlm"} | ({"image_embedding"} if index else set())
    heart.update_available_organs(
        frozenset(available), vision_organs=frozenset({"planner", "replyer"})
    )
    heart.wake_up()

    async def receive(number: int) -> int:
        message = store.add(
            Perception(
                "qq",
                "owner",
                ("[文件]photo.png" if attachment.kind == "file" else "[图片]")
                if number == 1
                else "之前的图是什么？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", str(number)),
                attachments=(attachment,) if number == 1 else (),
                components=(MessageComponent(attachment.kind, 0, attachment_index=0),)
                if number == 1
                else (),
            )
        )
        assert message
        heart.on_inbox_message(message)
        await heart.beat()
        return message.id

    try:
        async with asyncio.timeout(8):
            identifier = await receive(1)
            if expect_vlm:
                await started.wait()
                [request] = [req for req in organs.requests if req.organ_id == "vlm"]
                assert request.media_bytes and request.media_type == "image/png"
                if not large:
                    assert request.media_bytes == payload
                else:
                    assert len(payload) > threshold * 1024**2
                    if custom:
                        assert len(payload) < default_threshold * 1024**2
                    with Image.open(BytesIO(request.media_bytes)) as picture:
                        assert picture.size == (384, 768)
                        assert picture.getpixel((0, 0)) == (128, 0, 128)
            await heart.wait_for_thought()
            await heart.beat()
            await heart.flush_channel_records()
            assert len(sent) == 1 and sent[0].kind == MessageKind.REPLY
            (delivery,) = timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
            metadata = delivery.metadata
            calls = [call["organ"] for call in metadata["organ_calls"]]
            assert "planner" in calls and "replyer" in calls and "vlm" not in calls
            assert "image_embedding" not in calls and "background_images" not in metadata
            if direct:
                plan, reply = [req for req in organs.requests if req.vision_images]
                assert (plan.context["task"], reply.context["task"]) == ("plan", "reply")
                [sticker] = plan.vision_images
                assert reply.vision_images == (sticker,)
                assert sticker.record_id == identifier and "表情包" in sticker.source_label
                for request in (plan, reply):
                    text = dialogue_text(request)
                    assert sticker.source_label in text and "｜附图1/1]" in sticker.source_label
                    assert "GIF 动图" not in text and "开心，挥手" not in text
                with Image.open(BytesIO(sticker.data)) as thumbnail:
                    assert thumbnail.size == size and thumbnail.getpixel((0, 0)) == (128, 0, 128)
            else:
                assert all(not request.vision_images for request in organs.requests)
            if expect_vlm:
                running = heart.live_background_image_snapshot(key)
                assert (
                    running
                    and running["status"] == "running"
                    and running["round_id"] == metadata["round_id"]
                )
                assert not timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
            snapshot = store.get_visible_attachment(key, identifier, 0)
            assert snapshot and snapshot[2] == existing
            if existing:
                for role in ("plan", "reply"):
                    [request] = [req for req in organs.requests if req.context.get("task") == role]
                    assert description not in dialogue_text(request)
                    # D530 suppresses duplicate tags only while the sticker is attached.
                    fallback = dialogue_text(without_vision(request) if direct else request)
                    assert "【表情包】开心，挥手" in fallback
                    assert "｜附图" not in fallback and description not in fallback
            release.set()
            await heart._wait_for_background_images()
            await heart.flush_channel_records()
            saved = InboxStore(path, clock).get_visible_attachment(key, identifier, 0)
            ordinary = attachment.kind == "image" and not attachment.is_emoji
            expected = (
                InboxImageNote("vlm_direct" if ordinary else "vlm", description)
                if expect_vlm
                else None
            )
            if catalog is not None:
                if collect or existing:
                    [entry] = catalog.browse("", 0, 10)
                    assert entry.digest and entry.description == description
                    assert entry.grouped_tags == (tags if existing else response_tags)
                    assert entry.collection_count == 1
                    assert not catalog.allows_send(entry.digest)
                    expected = InboxImageNote("emoji_catalog", entry.digest, exact_emoji=True)
                else:
                    assert not catalog.browse("", 0, 10)
            assert saved and saved[2] == expected
            assert len(image_index.browse(None, 10)) == int(index)
            inspect_file = attachment.kind == "file"
            assert reads == ([attachment.file_id] if expect_vlm or index or inspect_file else [])
            assert [req.organ_id for req in organs.requests].count("vlm") == int(expect_vlm)
            if not expect_vlm:
                assert not timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
            if expect_vlm:
                (background,) = timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
                summary = background.metadata["background_images"]
                assert (summary["round_id"], summary["image_count"], summary["status"]) == (
                    metadata["round_id"],
                    1,
                    "completed",
                )
                assert summary["duration_ms"] >= 0
                assert metadata["image_submission_sequence"] == summary["submission_sequence"] > 0
                assert summary["inference_count"] == 1
                assert summary["joined_count"] == summary["cache_hit_count"] == 0
                assert (
                    timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))[0].metadata
                    == metadata
                )
                organs.requests.clear()
                await receive(2)
                await heart.wait_for_thought()
                await heart.beat()
                text_calls = [
                    request
                    for request in organs.requests
                    if request.context.get("task") in ("plan", "reply")
                ]
                assert {request.context["task"] for request in text_calls} == {"plan", "reply"}
                visible = f"【表情包】{description}" if attachment.is_emoji else description
                assert all(
                    not request.vision_images and visible in dialogue_text(request)
                    for request in text_calls
                )
                assert len(sent) == 2
                await heart._wait_for_background_images()
                assert all(req.organ_id != "vlm" for req in organs.requests)
    finally:
        release.set()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["invalid", "recalled"])
@pytest.mark.parametrize(
    "attachment",
    [MediaReference("image", "picture"), MediaReference("file", "picture", name="photo.png")],
)
async def test_background_resize_rechecks_original_before_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str, attachment: MediaReference
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false,"stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off"),
        vision=VisionConfig(enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    key = ConversationKey("qq", "bot", "group", "room")
    prepare = deferred_image.prepare_vision_image
    threads = []

    def resize(data: bytes, mime: str, side: int, *, threshold_mb: float) -> tuple[bytes, str]:
        threads.append(get_ident())
        result = prepare(data, mime, side, threshold_mb=threshold_mb)
        if failure == "recalled":
            store.mark_recalled(key, "original")
        return result

    monkeypatch.setattr(deferred_image, "prepare_vision_image", resize)
    data = image_bytes("blue")

    async def read(source: Perception, item: MediaReference) -> tuple[bytes, str]:
        return (data[:30] if failure == "invalid" else data), "image/png"

    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda candidate: candidate == key)
    heart.set_inbox_attachment_reader(read)
    heart.update_available_organs(frozenset({"planner", "replyer", "vlm"}))
    heart.wake_up()
    try:
        message = store.add(
            Perception(
                "qq",
                "owner",
                "看看图片",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "original"),
                attachments=(attachment,),
            )
        )
        assert message
        heart.on_inbox_message(message)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart._wait_for_background_images()
        assert len(threads) == 1 and threads[0] != get_ident()
        assert all(request.organ_id != "vlm" for request in organs.requests)
        saved = store.get_visible_attachment(key, message.id, 0)
        assert saved is None if failure == "recalled" else saved and saved[2] is None
    finally:
        await heart.shut_down()
        timeline.close()


@dataclass
class _ScriptedOrgan:
    organ_id: str
    respond: Callable[[OrganRequest], Awaitable[OrganResponse]]

    async def process(self, request: OrganRequest) -> OrganResponse:
        return await self.respond(request)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("background_organ", "finish", "emoji"),
    [
        ("vlm", "next-message", False),
        ("vlm", "next-message", True),
        ("image_embedding", "next-message", False),
        ("vlm", "stop", False),
        ("vlm", "revoke", False),
        ("vlm", "planner-stop-complete", False),
        ("vlm", "planner-stop-preempt", False),
    ],
)
async def test_single_gateway_permit_prioritizes_chat_over_images(
    tmp_path: Path, background_organ: str, finish: str, emoji: bool
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(path, clock)
    ledger = Ledger(path, clock, calendar=BudgetCalendar(UTC))
    timeline.open()
    ledger.open()
    store = InboxStore(path, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    permissions = PermissionChecker(stop)
    key = ConversationKey("qq", "bot", "group", "room")
    image = image_bytes("green", size=(4, 4))
    planner_started, allow_plan = asyncio.Event(), asyncio.Event()
    image_started, image_cancelled, release_image = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    responses = Organs()
    reply_plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    planner_stops = finish.startswith("planner-stop")
    responses.plan = '{"reply":false}' if planner_stops else reply_plan

    async def process(request: OrganRequest) -> OrganResponse:
        if request.organ_id == background_organ:
            image_started.set()
            try:
                await release_image.wait()
            except asyncio.CancelledError:
                image_cancelled.set()
                if emoji:
                    return OrganResponse("vlm", '{"emotion_tags":["迟到"],"content_tags":[]}')
                raise
            return OrganResponse(request.organ_id, "后台合成说明")
        if request.context.get("task") == "plan":
            planner_started.set()
            await allow_plan.wait()
        return await responses.call(request)

    bus = OrganBus()
    for name in ("planner", "replyer", background_organ):
        bus.register(_ScriptedOrgan(name, process))
    gateway = SafetyGateway(
        bus, ledger, timeline, clock, SafetyConfig(max_concurrent_organ_calls=1), permissions
    )
    catalog = EmojiStore(path, tmp_path / "memory", clock) if emoji else None
    if catalog is not None:
        catalog.open()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=gateway,
        serial_organ_calls=True,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            qq_emoji_collection_enabled=emoji,
        ),
        emoji_store=catalog,
        indexing=IndexingConfig(auto_build_enabled=False),
        vision=VisionConfig(enabled=False, background_descriptions=background_organ == "vlm"),
        permissions=permissions,
        emergency_stop=stop,
        inbox_store=store,
    )
    reads: list[str] = []
    sent: list[OutgoingMessage] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return image, "image/png"

    def acknowledge(message: OutgoingMessage) -> None:
        if message.kind == MessageKind.REPLY:
            sent.append(message)
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery(f"receipt-{len(sent)}")

    async def receive(number: int) -> int:
        message = store.add(
            Perception(
                "qq",
                "owner",
                "请回复",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", str(number)),
                attachments=(MediaReference("image", "picture", is_emoji=emoji),)
                if number == 1
                else (),
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        await heart.beat()
        return message.id

    heart.attach_channel("qq", acknowledge, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda route: route == key)
    heart.set_inbox_attachment_reader(read)
    if background_organ == "image_embedding":
        heart.set_inbox_image_indexer(
            InboxImageIndex(path, gateway.call, lambda: True, clock=clock)
        )
    heart.update_available_organs(
        frozenset(bus.list_organs()), vision_organs=frozenset({"planner", "replyer"})
    )
    heart.wake_up()
    try:
        async with asyncio.timeout(5):
            image_message_id = await receive(1)
            await planner_started.wait()
            # Emoji lookup reads the original before planning. Recognition waits for the permit.
            await heart._wait_for_background_images()
            assert reads == (["picture"] if emoji else [])
            assert not image_started.is_set()
            allow_plan.set()
            await heart.wait_for_thought()
            if finish == "stop":
                heart.request_stop()
                await heart.shut_down()
            elif finish == "revoke":
                # 即使随即恢复同一会话权限，旧轮次的补图也已作废。
                heart.set_inbox_route_filter(lambda route: False)
                heart.set_inbox_route_filter(lambda route: route == key)
                await heart.beat()
            else:
                await heart.beat()
                await image_started.wait()
                assert reads == ["picture"]
                assert len(sent) == (0 if planner_stops else 1)
                assert all(not request.vision_images for request in responses.requests)
                if planner_stops:
                    assert [request.context.get("task") for request in responses.requests] == [
                        "plan"
                    ]
                    assert not timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
                if finish == "planner-stop-complete":
                    release_image.set()
                    await heart._wait_for_background_images()
                    saved = store.get_visible_image(key, image_message_id, 0)
                    assert saved is not None and saved[2] == InboxImageNote(
                        "vlm_direct", "后台合成说明"
                    )
                else:
                    # 不放开旧图片器官：下一条来信只能在取消旧任务后得到这一个许可。
                    responses.plan = reply_plan
                    await receive(2)
                    await heart.wait_for_thought()
                    assert image_cancelled.is_set()
                    await heart.beat()
                    assert len(sent) == (1 if planner_stops else 2)
                    if catalog is not None:
                        await heart._wait_for_background_images()
                        saved = store.get_visible_image(key, image_message_id, 0)
                        assert saved is not None and saved[2] is None
                        [item] = catalog.browse("", 0, 1)
                        assert not item.is_registered and not item.tags
            if finish in {"stop", "revoke"}:
                await heart._wait_for_background_images()
                assert reads == [] and not image_started.is_set()
    finally:
        allow_plan.set()
        release_image.set()
        await heart.shut_down()
        timeline.close()
        ledger.close()
