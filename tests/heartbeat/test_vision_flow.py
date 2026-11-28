"""用收件箱和心跳真正记录的来信验证视觉规划、回复和历史原件。"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes


class SlowBackgroundOrgans(Organs):
    """让后台 VLM 等待，确认主规划可以先完成。"""

    def __init__(self) -> None:
        super().__init__()
        self.vlm_started = asyncio.Event()
        self.vlm_release = asyncio.Event()
        self.vlm_requests = 0

    async def call(self, request: OrganRequest) -> OrganResponse:
        if request.organ_id == "vlm":
            self.vlm_requests += 1
            self.vlm_started.set()
            await self.vlm_release.wait()
            return OrganResponse("vlm", "后台合成图注")
        return await super().call(request)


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
async def test_background_vlm_does_not_block_planner_when_direct_vision_is_disabled(
    tmp_path: Path,
) -> None:
    """后台 VLM 仍运行时，视觉直连关闭也不阻塞规划和回复。"""
    clock = ManualClock(datetime(2026, 11, 28, tzinfo=UTC))
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    organs = SlowBackgroundOrgans()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        vision=VisionConfig(enabled=False, background_descriptions=True),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda message: None)
    heart.set_inbox_route_filter(lambda key: key.recipient_id == "room")
    heart.update_available_organs(
        frozenset({"planner", "replyer", "vlm"}), vision_organs=frozenset()
    )
    reads: list[str] = []

    async def read(source: Perception, attachment: MediaReference) -> tuple[bytes, str]:
        reads.append(attachment.file_id)
        return b"synthetic-background-image", "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    source = Perception(
        "qq",
        "owner",
        "[图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "slow-vlm"),
        attachments=(MediaReference("image", "slow-vlm-image"),),
        components=(MessageComponent("image", 0, attachment_index=0),),
    )
    message = store.add(source)
    assert message is not None
    try:
        heart.on_inbox_message(message)
        await heart.beat()
        await asyncio.wait_for(organs.vlm_started.wait(), timeout=2)

        await asyncio.wait_for(heart.wait_for_thought(), timeout=2)
        assert organs.vlm_requests == 1
        assert reads == ["slow-vlm-image"]
        assert not any(request.vision_images for request in organs.requests)
        pending = store.get_visible_image(message.conversation, message.id, 0)
        assert pending is not None and pending[2] is None

        organs.vlm_release.set()
        await asyncio.wait_for(heart._wait_for_background_images(), timeout=3)
        saved = store.get_visible_image(message.conversation, message.id, 0)
        assert saved is not None and saved[2] == InboxImageNote("vlm", "后台合成图注")

        record = timeline.query(
            TimelineQuery(event_type="message", metadata={"inbox_message_id": message.id})
        )[0]
        projected = await heart._conversation.inbox_media.cached_descriptions(
            [record], message.conversation
        )
        assert projected[0].content == "[图片识别] 后台合成图注"
    finally:
        organs.vlm_release.set()
        await heart.shut_down()
        timeline.close()
