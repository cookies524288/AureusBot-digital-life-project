"""Exercise the validated visual handoff and captions completed during planning."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.heartbeat import Heartbeat, MediaReference, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import MessageRoute
from aureus.identity import Identity
from aureus.memory.emoji import EmojiStore, EmojiTags
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_vision_selection import image_bytes
from tests.prompt_assertions import dialogue_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "no-vlm",
        "recorded",
        "ordinary",
        "image-file",
        "scoped",
        "catalog",
        "legacy",
        "history",
        "history-banned",
        "known",
        "blocked",
        "labels",
        "banned",
        "mixed-route",
        "denied",
        "withdrawn",
    ],
)
async def test_reply_tool_hands_off_visual_facts_and_only_completed_scenes(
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
    payload = image_bytes("green", size=(16, 8))
    scene = "纯绿色铺满长方形画面。"
    direction = "告诉对方来信 m1 的图是绿色的。"
    ignored = "不交给回复器的普通输出。"
    sticker = case not in ("ordinary", "image-file")
    historical = case.startswith("history")
    expect_vlm = not historical and case not in ("no-vlm", "recorded", "known")
    started, release = asyncio.Event(), asyncio.Event()
    allowed = True
    digest = None
    if historical or case in ("legacy", "banned"):
        digest = catalog.collect(payload).digest
        assert digest and catalog.register_recognition(digest, EmojiTags(("平静",), ("绿色",)))
    if case == "known":
        catalog.upload(payload, registration_description=scene)

    class DelayedCaption(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            nonlocal allowed
            if request.organ_id == "vlm":
                self.requests.append(request)
                started.set()
                await release.wait()
                tags: dict[str, object] = {"emotion_tags": ["平静"], "content_tags": ["绿色"]}
                if case != "labels":
                    tags["description"] = scene
                return OrganResponse("vlm", json.dumps(tags) if sticker else scene)
            if request.context.get("task") != "plan":
                return await super().call(request)
            self.requests.append(request)
            if expect_vlm:
                await started.wait()
                if case != "blocked":
                    release.set()
                    await heart._wait_for_background_images()
            if historical:
                assert digest and catalog.fill_missing_scene(digest, scene)
            if case in ("banned", "history-banned"):
                [entry] = catalog.browse("", 0, 1)
                assert entry.digest and catalog.update_catalog(entry.digest, is_banned=True)
            if case == "denied":
                allowed = False
            if case == "withdrawn":
                assert message
                store.mark_recalled(message.conversation, "source")
            return OrganResponse(
                "planner",
                ignored,
                tool_calls=(ToolCall("reply", "visual", {"monologue": direction}),),
            )

    organs = DelayedCaption()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            inner_monologue_enabled=case == "recorded",
            qq_emoji_collection_enabled=case in ("catalog", "legacy", "banned"),
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        emoji_store=catalog,
        vision=VisionConfig(background_descriptions=True),
    )
    sent = []
    heart.attach_channel("qq", sent.append)
    heart.set_inbox_route_filter(lambda key: allowed and key.recipient_id == "room")
    available = {"planner", "replyer"} | ({"vlm"} if expect_vlm else set())
    routes = {"planner", "replyer"} if case == "mixed-route" else {"planner"}
    heart.update_available_organs(frozenset(available), vision_organs=frozenset(routes))

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return payload, "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        attachment = MediaReference("file" if case == "image-file" else "image", "a.png", sticker)
        if historical:
            previous = store.add(
                Perception(
                    "qq",
                    "owner",
                    "【表情包】",
                    VisibilityScope.GROUP,
                    TrustLevel.VERIFIED_CONTACT,
                    route=MessageRoute("bot", "group", "room", "previous"),
                    attachments=(attachment,),
                )
            )
            assert previous and digest
            assert store.save_image_note(
                previous.id,
                previous.perception,
                0,
                InboxImageNote("emoji_catalog", digest, exact_emoji=True),
            )
            store.mark_read([previous.id])
        message = store.add(
            Perception(
                "qq",
                "owner",
                "什么颜色？",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "source"),
                attachments=() if historical else (attachment,),
                components=()
                if historical
                else (MessageComponent(attachment.kind, 0, attachment_index=0),),
            )
        )
        assert message
        async with asyncio.timeout(8):
            heart.on_inbox_message(message)
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
        assert sum(req.organ_id == "vlm" for req in organs.requests) == int(expect_vlm)
        [plan] = [req for req in organs.requests if req.context.get("task") == "plan"]
        [tool] = [tool for tool in plan.tools if tool.name == "reply"]
        assert "monologue" in tool.parameters["required"]
        assert "来信编号" in tool.parameters["properties"]["monologue"]["description"]
        assert "实际看见的关键细节" in plan.system_context
        assert bool(plan.vision_images) == (case not in ("known", "image-file"))
        assert (scene in dialogue_text(plan)) == (case == "known")
        replies = [req for req in organs.requests if req.context.get("task") == "reply"]
        if case in ("withdrawn", "denied"):
            assert all(scene not in dialogue_text(req) for req in replies)
            return
        if case in ("banned", "history-banned"):
            assert "【表情包】平静，绿色" in dialogue_text(plan)
            await heart.flush_channel_records()
            [interruption] = timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
            assert any(
                action.get("reason") == "已读媒体说明或来源已变化"
                for action in interruption.metadata["actions"]
            )
            assert not replies and not sent
            assert not timeline.query(TimelineQuery(event_type=EVENT_REPLY_DELIVERED))
            return
        [reply] = replies
        text = dialogue_text(reply)
        assert direction in text and ignored not in text
        assert bool(reply.vision_images) == (case == "mixed-route")
        assert bool(timeline.query(TimelineQuery(event_type=EVENT_INNER_MONOLOGUE))) == (
            case == "recorded"
        )
        added = case in (
            "ordinary",
            "image-file",
            "scoped",
            "catalog",
            "legacy",
            "history",
            "mixed-route",
        )
        assert text.count(scene) == int(added or case == "known")
        assert ("来信 m1 附件 1" in text) == added
        if case == "blocked":
            assert not release.is_set()
    finally:
        release.set()
        await heart.shut_down()
        timeline.close()
