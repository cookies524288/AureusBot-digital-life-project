"""用收件箱和心跳真正记录的来信验证视觉规划、回复和历史原件。"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.attention import WorkingMemory
from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_BACKGROUND_IMAGES
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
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

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.organ_id == "vlm":
            if request.media_bytes == b"old-picture":
                self.old_started.set()
                try:
                    await self.release_old.wait()
                except asyncio.CancelledError:
                    self.old_cancelled.set()
                    await self.release_old.wait()
                return OrganResponse("vlm", "旧会话迟到图注")
            assert request.media_bytes == b"new-picture"
            self.new_started.set()
            return OrganResponse("vlm", "新会话图注")
        return await super().call(request)


@pytest.mark.asyncio
@pytest.mark.parametrize("using_focus", [False, True])
@pytest.mark.parametrize(
    ("text_limit", "image_limit", "direct"), [(5, 20, True), (20, 5, True), (5, 20, False)]
)
async def test_image_six_messages_back_uses_image_window_not_text_window(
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
    config = HeartbeatConfig(message_debounce_mode="off", recent_message_limit=text_limit)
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
        for number in range(7):
            if number == 6:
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
        assert ("紫方块样本" in dialogue_text(plan)) == (text_limit >= 6)
        assert reads == (["picture"] if image_limit >= 6 else [])
        original = timeline.query(
            TimelineQuery(event_type="message", metadata={"message_id": "0"})
        )[0]
        assert [image.record_id for image in plan.vision_images] == (
            [original.id] if direct and image_limit >= 6 else []
        )
        assert first is not None
        stored = store.get_visible_image(first.conversation, first.id, 0)
        assert stored and stored[2] == (None if direct else InboxImageNote("vlm", "识别出的内容"))
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("vision_organs", "vision"),
    [
        (frozenset({"planner", "replyer"}), VisionConfig()),
        (frozenset({"replyer"}), VisionConfig()),
        (frozenset(), VisionConfig()),
        (frozenset({"planner", "replyer"}), VisionConfig(enabled=False)),
        (frozenset({"planner", "replyer"}), VisionConfig(max_images_per_request=0)),
    ],
)
async def test_planner_replyer_use_current_and_then_recorded_history(
    tmp_path: Path, vision_organs: frozenset[str], vision: VisionConfig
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

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append((source.sender_id, attachment.file_id))
        return image_bytes("green", size=(8, 4)), "image/png"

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
            records = timeline.query(
                TimelineQuery(event_type="message", metadata={"message_id": "0", "channel": "qq"})
            )
            (original,) = records
            assert original.actor_id == "owner" and original.metadata["inbox_message_id"] == 1
            by_task = {req.context.get("task"): req for req in organs.requests}
            for task, name in (("plan", "planner"), ("reply", "replyer")):
                assert [item.record_id for item in by_task[task].vision_images] == (
                    [original.id]
                    if name in vision_organs and vision.enabled and vision.max_images_per_request
                    else []
                )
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
@pytest.mark.parametrize("switch", [True, False], ids=["switch-conversation", "shutdown"])
async def test_heartbeat_discard_late_background_image_description(
    tmp_path: Path, switch: bool
) -> None:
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
        vision=VisionConfig(enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id in {"old", "new"})
    heart.update_available_organs(frozenset({"planner", "replyer", "vlm"}))

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        return attachment.file_id.encode(), "image/png"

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

    def round_id(message: InboxMessage) -> int:
        (record,) = timeline.query(
            TimelineQuery(event_type="message", metadata={"inbox_message_id": message.id})
        )
        return record.id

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
                await organs.new_started.wait()
                await heart.wait_for_thought()
                await heart.beat()
            else:
                shutdown = asyncio.create_task(heart.shut_down())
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
            assert saved is not None and saved[2] is None
            events = timeline.query(TimelineQuery(event_type=EVENT_BACKGROUND_IMAGES))
            assert len(events) == (2 if switch else 1)
            traces = {
                event.metadata["round_id"]: event.metadata["background_images"] for event in events
            }
            assert traces[round_id(old)]["status"] == "cancelled"
            if new is not None:
                assert traces[round_id(new)]["status"] == "completed"
                saved = store.get_visible_image(new.conversation, new.id, 0)
                assert saved is not None and saved[2] == InboxImageNote("vlm", "新会话图注")
    finally:
        organs.release_old.set()
        await heart.shut_down()
        timeline.close()
