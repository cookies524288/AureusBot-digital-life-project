"""用收件箱和心跳真正记录的来信验证视觉规划、回复和历史原件。"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes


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
