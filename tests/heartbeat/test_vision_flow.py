"""用收件箱和心跳真正记录的来信验证视觉规划、回复和历史原件。"""

import asyncio
from collections.abc import MutableSequence, Sequence
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_BACKGROUND_IMAGES, EVENT_REPLY_DELIVERED
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import DeferredImage, StickerReads
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageKind, MessageRoute, OutgoingMessage
from aureus.identity import Identity
from aureus.memory.emoji import EmojiStore, EmojiTags
from aureus.organs import CallAttempt, ModelPreference, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, TimelineRecord, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_emoji_recognition import _animation
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes
from tests.prompt_assertions import dialogue_text


class LateBackgroundOrgans(Organs):
    """模拟收到取消后仍迟到返回的图片器官。"""

    def __init__(self) -> None:
        super().__init__()
        self.old_started = asyncio.Event()
        self.old_cancelled = asyncio.Event()
        self.release_old = asyncio.Event()
        self.new_started = asyncio.Event()
        self.pictures = {
            "old-picture": image_bytes("red", size=(8, 4)),
            "new-picture": image_bytes("blue", size=(8, 4)),
        }

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.organ_id == "vlm":
            if request.media_bytes == self.pictures["old-picture"]:
                self.old_started.set()
                try:
                    await self.release_old.wait()
                except asyncio.CancelledError:
                    self.old_cancelled.set()
                    await self.release_old.wait()
                return OrganResponse(
                    "vlm", "旧会话迟到图注", attempts=[CallAttempt("vlm", "fake", 7, 2)]
                )
            assert request.media_bytes == self.pictures["new-picture"]
            self.new_started.set()
            return OrganResponse("vlm", "新会话图注")
        return await super().call(request)


@pytest.mark.asyncio
@pytest.mark.parametrize("using_focus", [False, True])
@pytest.mark.parametrize(
    ("text_limit", "image_limit", "direct"), [(10, 20, True), (20, 5, True), (10, 20, False)]
)
async def test_image_ten_messages_back_uses_image_window_not_text_window(
    tmp_path: Path, text_limit: int, image_limit: int, direct: bool, using_focus: bool
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false,"stay_in_conversation":true}'
    config = HeartbeatConfig(
        message_debounce_mode="off",
        viewport_page_size=text_limit,
    )
    memory = WorkingMemory(timeline, config) if using_focus else None
    if memory is not None:
        memory.restore()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=config,
        working_memory=memory,
        vision=VisionConfig(
            enabled=direct, history_scan_limit=image_limit, background_descriptions=not direct
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    reads: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return image_bytes("green", size=(8, 4)), "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    first = None
    try:
        for number in range(11):
            if number == 10:
                available = {"planner", "replyer"} if direct else {"planner", "replyer", "vlm"}
                heart.update_available_organs(
                    frozenset(available),
                    vision_organs=frozenset({"planner"}) if direct else frozenset(),
                )
            message = store.add(
                Perception(
                    "qq",
                    "owner",
                    "紫方块样本[图片]" if not number else f"当前话题第 {number} 项",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", str(number)),
                    attachments=() if number else (MediaReference("image", "picture"),),
                )
            )
            assert message is not None
            organs.requests.clear()
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            assert any(req.context.get("task") == "plan" for req in organs.requests)
            if not number:
                first = message
        await heart._wait_for_background_images()
        (plan,) = [req for req in organs.requests if req.context.get("task") == "plan"]
        assert ("紫方块样本" in dialogue_text(plan)) == (text_limit > 10)
        assert reads == (["picture"] if image_limit >= 10 else [])
        assert first is not None
        original = store.find_platform_message(first.conversation, "0")
        assert original is not None and original.id == first.id
        assert [image.record_id for image in plan.vision_images] == (
            [original.id] if direct and image_limit >= 10 else []
        )
        stored = store.get_visible_image(first.conversation, first.id, 0)
        assert stored and stored[2] == (
            None if direct else InboxImageNote("vlm_direct", "识别出的内容")
        )
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vision_organs", "vision", "size"),
    [
        (frozenset({"planner", "replyer"}), VisionConfig(), (8, 4)),
        (frozenset({"planner", "replyer"}), VisionConfig(), (3840, 2160)),
        (
            frozenset({"planner", "replyer"}),
            VisionConfig(image_compression_threshold_mb=0),
            (1200, 600),
        ),
        (frozenset({"replyer"}), VisionConfig(), (8, 4)),
        (frozenset(), VisionConfig(), (8, 4)),
        (frozenset({"planner", "replyer"}), VisionConfig(enabled=False), (8, 4)),
        (frozenset({"planner", "replyer"}), VisionConfig(max_images_per_request=0), (8, 4)),
    ],
)
async def test_planner_replyer_use_current_and_then_recorded_history(
    tmp_path: Path, vision_organs: frozenset[str], vision: VisionConfig, size: tuple[int, int]
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    timeline = TimelineDatabase(tmp_path / "synthetic.db", clock)
    timeline.open()
    store = InboxStore(tmp_path / "synthetic.db", clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = Organs()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        vision=vision,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(frozenset({"planner", "replyer"}), vision_organs=vision_organs)
    reads = []
    payload = image_bytes("green", size=size)

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append((source.sender_id, attachment.file_id))
        return payload, "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        for number in range(2):
            message = store.add(
                Perception(
                    "qq",
                    "owner",
                    "[图片]" if not number else "刚才那张图？",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", str(number)),
                    attachments=() if number else (MediaReference("image", "picture"),),
                    components=()
                    if number
                    else (MessageComponent("image", 0, attachment_index=0),),
                )
            )
            assert message
            organs.requests.clear()
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            original = store.find_platform_message(message.conversation, "0")
            assert original is not None and original.perception.sender_id == "owner"
            assert original.id == 1
            by_task = {req.context.get("task"): req for req in organs.requests}
            if not number and by_task["plan"].vision_images:
                assert "m1·附件1" in by_task["plan"].vision_images[0].source_label
            for task, name in (("plan", "planner"), ("reply", "replyer")):
                assert [item.record_id for item in by_task[task].vision_images] == (
                    [original.id]
                    if name in vision_organs and vision.enabled and vision.max_images_per_request
                    else []
                )
                for image in by_task[task].vision_images:
                    assert image.mime == "image/png"
                    if vision.image_compression_threshold_mb:
                        assert image.data == payload
                    with Image.open(BytesIO(image.data)) as picture:
                        assert picture.width == (
                            size[0]
                            if vision.image_compression_threshold_mb
                            else vision.image_max_side
                        )
                        assert picture.getpixel((0, 0)) == (0, 128, 0)
            assert all(
                not req.vision_images
                for req in organs.requests
                if req.context.get("task") not in ("plan", "reply")
            )
        assert len(reads) == (
            2 if vision_organs and vision.enabled and vision.max_images_per_request else 0
        )
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "legacy",
        "scene",
        "matching-off",
        "gif",
        "mixed",
        "withdrawn",
        "unavailable",
        "oversized",
        "vision-off",
        "zero-limit",
        "text-only",
        "reply-only",
        "plan-only",
        "blocked-reply-only",
        "banned-after-plan",
    ],
)
async def test_unresolved_sticker_reaches_visual_routes_without_vlm(
    tmp_path: Path, case: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    catalog = EmojiStore(database, tmp_path / "memory", clock)
    catalog.open()
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    text_planned = asyncio.Event()

    class PlanningOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            response = await super().call(request)
            if request.context.get("task") == "plan":
                text_planned.set()
                if case == "banned-after-plan":
                    digest = catalog.collect(payload).digest
                    assert digest
                    catalog.set_status(digest, is_registered=False, is_banned=True)
            return response

    organs = PlanningOrgans()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            qq_emoji_collection_enabled=False,
            qq_emoji_inbound_match_enabled=case not in {"matching-off", "blocked-reply-only"},
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        emoji_store=catalog,
        vision=VisionConfig(
            enabled=case != "vision-off",
            max_images_per_request=0 if case == "zero-limit" else 1,
            background_descriptions=False,
        ),
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    available = frozenset({"planner", "replyer"})
    routes = {
        "text-only": frozenset(),
        "reply-only": frozenset({"replyer"}),
        "blocked-reply-only": frozenset({"replyer"}),
        "plan-only": frozenset({"planner"}),
    }
    visual = routes.get(case, available)
    heart.update_available_organs(available, vision_organs=visual)
    payload = image_bytes("red", size=(2001, 2000) if case == "oversized" else (800, 400))
    scene = "红色铺满了整个画面。"
    if case == "legacy":
        digest = catalog.collect(payload).digest
        assert digest and catalog.register_recognition(digest, EmojiTags(("开心",), ("挥手",)))
    elif case in ("scene", "matching-off"):
        catalog.upload(payload, registration_description=scene)
    elif case == "gif":
        payload = _animation((32, 16), [(255, 0, 0), (0, 0, 255)])
    attachments = (MediaReference("image", "sticker", is_emoji=True),)
    if case == "mixed":
        attachments = (MediaReference("image", "photo"), *attachments)
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str] | None:
        reads.append(attachment.file_id)
        if attachment.file_id == "photo":
            return image_bytes("green", size=(8, 4)), "image/png"
        if case == "unavailable":
            return None
        if case == "blocked-reply-only":
            await asyncio.wait_for(text_planned.wait(), timeout=3)
        return payload, "image/gif" if case == "gif" else "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        for turn in range(2):
            items = () if turn else attachments
            message = store.add(
                Perception(
                    "qq",
                    "owner",
                    "刚才的表情呢？" if turn else "[图片]" * len(items),
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", str(turn)),
                    attachments=items,
                    components=tuple(
                        MessageComponent("image", index, attachment_index=index)
                        for index in range(len(items))
                    ),
                )
            )
            assert message
            organs.requests.clear()
            reads.clear()
            text_planned.clear()
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            tasks = {req.context.get("task"): req for req in organs.requests}
            plan, reply = tasks["plan"], tasks["reply"]
            assert all(req.organ_id not in ("image_embedding", "vlm") for req in organs.requests)
            assert all(not req.vision_images for req in organs.requests if req not in (plan, reply))
            if case == "scene":
                assert all(scene in dialogue_text(req) for req in (plan, reply))
            if case == "legacy":
                for req in (plan, reply):
                    assert ("开心，挥手" in dialogue_text(req)) == (not req.vision_images)
            unresolved = case in (
                "unknown",
                "legacy",
                "matching-off",
                "gif",
                "mixed",
                "reply-only",
                "plan-only",
                "blocked-reply-only",
            ) or (case in {"withdrawn", "banned-after-plan"} and not turn)
            for request in (plan, reply):
                expected = (
                    unresolved
                    and request.organ_id in visual
                    and not (case == "banned-after-plan" and request is reply)
                )
                assert len(request.vision_images) == int(expected)
                if case == "gif":
                    assert "GIF 动图" in request.vision_images[0].source_label
            if plan.vision_images and reply.vision_images:
                assert plan.vision_images[0].data == reply.vision_images[0].data
            if unresolved:
                [sticker] = plan.vision_images or reply.vision_images
                assert reads.count("sticker") == 1
                assert (
                    sticker.record_id == 1
                    and "表情包" in sticker.source_label
                    and f"m1·附件{2 if case == 'mixed' else 1}" in sticker.source_label
                )
                with Image.open(BytesIO(sticker.data)) as thumbnail:
                    if case == "gif":
                        assert sticker.mime == "image/jpeg" and thumbnail.size == (32, 32)
                        top, bottom = thumbnail.getpixel((16, 8)), thumbnail.getpixel((16, 24))
                        assert isinstance(top, tuple) and top[0] > 240 and top[2] < 15
                        assert isinstance(bottom, tuple) and bottom[2] > 240 and bottom[0] < 15
                    else:
                        assert thumbnail.size == (256, 128)
                        assert thumbnail.getpixel((0, 0)) == (255, 0, 0)
            if case == "withdrawn" and not turn:
                store.mark_recalled(message.conversation, "0")
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["exact", "indexed", "withdrawn", "denied", "different"])
async def test_direct_vision_background_reuses_only_permitted_exact_captions(
    tmp_path: Path, case: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    path = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = InboxStore(path, clock)
    archive = InboxMediaArchive(
        path, tmp_path / "media", clock, max_bytes=4 << 20, total_bytes=8 << 20, retention_days=30
    )
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    calls: list[bytes | None] = []
    embeddings: list[tuple[str | bytes, ...]] = []

    class CountingOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "vlm":
                calls.append(request.media_bytes)
                return OrganResponse(
                    "vlm", f"合成图注{len(calls)}", attempts=[CallAttempt("vlm", "fake", 8, 3)]
                )
            if request.organ_id == "image_embedding":
                embeddings.append(request.embedding_inputs)
                return OrganResponse(
                    "image_embedding",
                    "",
                    embeddings=((1.0, 0.0),),
                    metadata={"embedding_space": "mock"},
                )
            return await super().call(request)

    organs = CountingOrgans()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        vision=VisionConfig(
            max_images_per_request=1, background_descriptions=True, image_max_side=768
        ),
    )
    heart.attach_channel("qq", lambda _: None)
    blocked: set[str] = set()
    heart.set_inbox_route_filter(lambda key: key.recipient_id not in blocked)
    available = {"planner", "replyer", "vlm"}
    if case == "indexed":
        available.add("image_embedding")
    heart.update_available_organs(
        frozenset(available), vision_organs=frozenset({"planner", "replyer"})
    )
    index = InboxImageIndex(
        path,
        organs.call,
        lambda: case == "indexed",
        clock=clock,
        spaces=lambda: ((1, "mock"),),
        allows=lambda key: key.recipient_id not in blocked,
        files=InboxMediaFiles(tmp_path / "media", 4 << 20),
    )
    heart.set_inbox_image_indexer(index)
    raw = image_bytes("red", size=(1536, 768), compress_level=0)
    assert len(raw) > 1.5 * 1024 * 1024
    other = image_bytes("blue", size=(1536, 768), compress_level=0) if case == "different" else raw

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return (raw if attachment.file_id == "first" else other), "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        for name in ("first", "copy"):
            attachment = MediaReference("image", name)
            room = "withdrawn-access" if name == "first" and case == "denied" else "room"
            message = store.add(
                Perception(
                    "qq",
                    "owner",
                    "[图片]",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", room, name),
                    attachments=(attachment,),
                    components=(MessageComponent("image", 0, attachment_index=0),),
                )
            )
            assert message
            archive.save(message, attachment, raw if name == "first" else other, "image/png")
            organs.requests.clear()
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            await heart._wait_for_background_images()
            await heart.flush_channel_records()
            for task in ("plan", "reply"):
                [request] = [req for req in organs.requests if req.context.get("task") == task]
                [picture] = request.vision_images
                assert picture.record_id == message.id
                with Image.open(BytesIO(picture.data)) as thumbnail:
                    assert thumbnail.size == (768, 384)
            if name == "first" and case == "withdrawn":
                store.mark_recalled(message.conversation, name)
            if name == "first" and case == "denied":
                blocked.add(room)
                heart.set_inbox_route_filter(lambda key: key.recipient_id not in blocked)
        expected_calls = 1 if case in {"exact", "indexed"} else 2
        assert len(calls) == expected_calls
        assert len(embeddings) == (1 if case == "indexed" else 0)
        events = timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
        traces = [event.metadata["background_images"] for event in events]
        assert len(traces) == 2
        assert all(t["status"] == "completed" and t["image_count"] == 1 for t in traces)
        assert sum(t["inference_count"] for t in traces) == expected_calls
        assert sum(t["cache_hit_count"] for t in traces) == 2 - expected_calls
        assert all(t["joined_count"] == 0 for t in traces)
        recent = next(t for t in traces if t["round_id"] == message.id)
        assert (recent["inference_count"], recent["cache_hit_count"]) == (
            (0, 1) if expected_calls == 1 else (1, 0)
        )
        snapshot = store.get_visible_image(message.conversation, message.id, 0)
        assert snapshot and snapshot[2] == InboxImageNote(
            "vlm_exact" if expected_calls == 1 else "vlm_direct", f"合成图注{expected_calls}"
        )
        for payload in calls:
            assert payload
            with Image.open(BytesIO(payload)) as picture_data:
                assert picture_data.size == (768, 384)
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["plan", "cancel", "context_error"])
async def test_planner_vision_read_runs_while_context_is_enriched(
    tmp_path: Path, outcome: str
) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false,"stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", shutdown_grace_seconds=0),
        vision=VisionConfig(max_images_per_request=2),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(
        frozenset({"planner", "replyer"}), vision_organs=frozenset({"planner"})
    )
    read_started = asyncio.Event()
    release_read = asyncio.Event()
    context_started = asyncio.Event()
    read_finished = asyncio.Event()
    reads: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        read_started.set()
        try:
            await release_read.wait()
            return image_bytes(attachment.file_id, size=(8, 4)), "image/png"
        finally:
            read_finished.set()

    async def enrich(
        messages: Sequence[TimelineRecord],
        sources: Sequence[Perception],
        preference: ModelPreference,
        *,
        deferred: MutableSequence[DeferredImage] | None = None,
        sticker_reads: StickerReads | None = None,
    ) -> Sequence[TimelineRecord]:
        await read_started.wait()
        context_started.set()
        if outcome == "cancel":
            await release_read.wait()
        if outcome == "context_error":
            raise RuntimeError("模拟上下文读取失败")
        release_read.set()
        return messages

    heart.set_inbox_attachment_reader(read)
    heart._conversation.inbox_media.enrich = enrich
    message = store.add(
        Perception(
            "qq",
            "owner",
            "看看这几张图",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room", "picture"),
            attachments=tuple(MediaReference("image", color) for color in ("red", "blue", "green")),
        )
    )
    assert message is not None
    assert store.save_image_note(
        message.id, message.perception, 0, InboxImageNote("vlm", "第一张是红色")
    )
    heart.on_inbox_message(message)
    heart.wake_up()
    try:
        await heart.beat()
        await asyncio.wait_for(context_started.wait(), timeout=5)
        if outcome != "plan":
            if outcome == "context_error":
                await asyncio.wait_for(heart.wait_for_thought(), timeout=5)
                with pytest.raises(RuntimeError, match="模拟上下文读取失败"):
                    await heart.beat()
            await asyncio.wait_for(heart.shut_down(), timeout=5)
            assert read_finished.is_set()
            assert not any(req.context.get("task") == "plan" for req in organs.requests)
            return
        await asyncio.wait_for(heart.wait_for_thought(), timeout=5)
        plan = next(req for req in organs.requests if req.context.get("task") == "plan")
        assert "看看这几张图" in dialogue_text(plan)
        assert len(plan.vision_images) == 2
        assert "第一张是红色" in dialogue_text(plan)
        assert reads == ["green", "blue"]
        assert [image.record_id for image in plan.vision_images] == [message.id, message.id]
    finally:
        release_read.set()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["silent", "reply", "direct_and_background"])
async def test_only_visual_calls_wait_for_pictures(tmp_path: Path, mode: str) -> None:
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    planned, plan_returned, described, release = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    background = mode == "direct_and_background"
    sent: list[OutgoingMessage] = []

    class GatedOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                planned.set()
            if request.organ_id == "vlm":
                described.set()
                await release.wait()
            response = await super().call(request)
            if request.context.get("task") == "plan":
                plan_returned.set()
            return response

    organs = GatedOrgans()
    if mode == "silent":
        organs.plan = '{"reply":false,"stay_in_conversation":true}'
    elif mode in {"reply", "direct_and_background"}:
        organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        vision=VisionConfig(max_images_per_request=2, background_descriptions=background),
    )

    def acknowledge(message: OutgoingMessage) -> None:
        if message.kind == MessageKind.REPLY:
            sent.append(message)
            assert message.confirm_platform_delivery is not None
            message.confirm_platform_delivery(f"confirmed-test-reply-{len(sent)}")

    heart.attach_channel("qq", acknowledge, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(
        frozenset({"planner", "replyer", "vlm"}),
        vision_organs=frozenset({"planner", "replyer"} if background else {"replyer"}),
    )
    read_started = asyncio.Event()

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        read_started.set()
        if not background:
            await release.wait()
        return image_bytes(attachment.file_id, size=(8, 4)), "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        msg = store.add(
            Perception(
                "qq",
                "owner",
                "看看这张图",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "example"),
                attachments=tuple(
                    MediaReference("image", color) for color in ("red", "blue", "green")
                ),
            )
        )
        assert msg is not None
        heart.on_inbox_message(msg)
        async with asyncio.timeout(5):
            await heart.beat()
            if mode == "reply":
                await read_started.wait()
                await plan_returned.wait()
                assert not release.is_set()
                release.set()
            elif mode == "direct_and_background":
                await planned.wait()
                await described.wait()
            await heart.wait_for_thought()
            await heart.beat()
            await heart.flush_channel_records()
            calls = {req.context.get("task"): req for req in organs.requests}
            assert bool(calls["plan"].vision_images) == background
            if mode == "silent":
                assert "reply" not in calls
            else:
                assert [pic.record_id for pic in calls["reply"].vision_images] == [msg.id, msg.id]
            if background:
                pixels = []
                for picture in calls["plan"].vision_images:
                    with Image.open(BytesIO(picture.data)) as decoded:
                        pixels.append(decoded.getpixel((0, 0)))
                assert pixels == [(0, 0, 255), (0, 128, 0)]
                deliveries = timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
                assert len(deliveries) == 1 and len(sent) == 1
                assert not release.is_set()
                release.set()
                await heart._wait_for_background_images()
                snapshot = store.get_visible_image(msg.conversation, msg.id, 0)
                assert snapshot and snapshot[2] == InboxImageNote("vlm_direct", "识别出的内容")
    finally:
        planned.set()
        release.set()
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("max_images", "high_detail", "expected_tiers", "expected_size"),
    [
        (6, 0, ("thumbnail",) * 6, (128, 64)),
        (1, 3, ("high",), (320, 160)),
        (0, 3, (), None),
    ],
)
async def test_configured_vision_quota_reaches_planner(
    tmp_path: Path,
    max_images: int,
    high_detail: int,
    expected_tiers: tuple[str, ...],
    expected_size: tuple[int, int] | None,
) -> None:
    """Apply both configured caps to the first real visual Planner request."""
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = Organs()
    organs.plan = '{"reply":false,"stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off"),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        vision=VisionConfig(
            max_images_per_request=max_images,
            high_detail_images_per_request=high_detail,
            background_descriptions=False,
        ),
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(
        frozenset({"planner", "replyer"}), vision_organs=frozenset({"planner"})
    )
    reads: list[str] = []

    async def read(_source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        shade = int(attachment.file_id.removeprefix("picture-")) + 1
        return image_bytes(f"#{shade:02x}0000", size=(320, 160)), "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        attachments = tuple(MediaReference("image", f"picture-{index}") for index in range(6))
        message = store.add(
            Perception(
                "qq",
                "owner",
                "[图片]" * len(attachments),
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "quota"),
                attachments=attachments,
                components=tuple(
                    MessageComponent("image", index, attachment_index=index)
                    for index in range(len(attachments))
                ),
            )
        )
        assert message
        heart.on_inbox_message(message)
        await heart.beat()
        await heart.wait_for_thought()
        request = next(req for req in organs.requests if req.context.get("task") == "plan")
        assert tuple(image.tier for image in request.vision_images) == expected_tiers
        assert tuple((image.width, image.height) for image in request.vision_images) == (
            (expected_size,) * len(expected_tiers) if expected_size else ()
        )
        assert len(reads) == len(expected_tiers)
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["continue", "cancel-on-switch", "shutdown"])
async def test_heartbeat_discard_late_background_image_description(
    tmp_path: Path, mode: str
) -> None:
    switch = mode != "shutdown"
    drain = mode == "continue"
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = LateBackgroundOrgans()
    organs.plan = '{"reply":true,"intent":"回应","stay_in_conversation":true}'
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        vision=VisionConfig(
            enabled=False, continue_recognition_on_switch=mode != "cancel-on-switch"
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id in {"old", "new"})
    heart.update_available_organs(frozenset({"planner", "replyer", "vlm"}))

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return organs.pictures[attachment.file_id], "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    shutdown: asyncio.Task[None] | None = None

    def receive(room: str) -> InboxMessage:
        message = store.add(
            Perception(
                "qq",
                "owner",
                "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", room, "picture"),
                attachments=(MediaReference("image", f"{room}-picture"),),
                components=(MessageComponent("image", 0, attachment_index=0),),
            )
        )
        assert message is not None
        heart.on_inbox_message(message)
        return message

    try:
        async with asyncio.timeout(8):
            new = None
            old = receive("old")
            await heart.beat()
            await organs.old_started.wait()
            await heart.wait_for_thought()
            await heart.beat()

            if switch:
                new = receive("new")
                await heart.beat()
                await heart.wait_for_thought()
                await heart.beat()
            else:
                shutdown = asyncio.create_task(heart.shut_down())
            if drain:
                assert not organs.old_cancelled.is_set()
                assert heart.live_background_image_snapshot(old.conversation)
            else:
                await organs.old_cancelled.wait()
                assert heart.live_background_image_snapshot(old.conversation) is None
            if shutdown is not None:
                assert not shutdown.done()
            organs.release_old.set()
            if shutdown is not None:
                await shutdown
            else:
                await heart._wait_for_background_images()
                await heart.flush_channel_records()

            saved = store.get_visible_image(old.conversation, old.id, 0)
            expected = InboxImageNote("vlm_direct", "旧会话迟到图注") if drain else None
            assert saved is not None and saved[2] == expected
            events = timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
            assert len(events) == (2 if switch else 1)
            traces = {
                event.metadata["round_id"]: event.metadata["background_images"] for event in events
            }
            assert traces[old.id]["status"] == ("completed" if drain else "cancelled")
            assert traces[old.id]["inference_count"] == 1
            if new is not None:
                assert organs.new_started.is_set()
                assert traces[new.id]["status"] == "completed"
                assert traces[new.id]["submission_sequence"] > traces[old.id]["submission_sequence"]
                saved = store.get_visible_image(new.conversation, new.id, 0)
                assert saved is not None and saved[2] == InboxImageNote("vlm_direct", "新会话图注")
    finally:
        organs.release_old.set()
        await heart.shut_down()
        timeline.close()
