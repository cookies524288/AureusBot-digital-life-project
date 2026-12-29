"""Tests for vision visibility, emoji vs image context tags, and similar image recall (D428)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from math import sqrt
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from aureus.channels.onebot import decode_message
from aureus.common import HeartbeatConfig, ManualClock, VisionConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import write_transaction
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxMessage, InboxStore
from aureus.heartbeat.media_context import media_witnesses
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.vision_selection import select_vision_images, visible_images
from aureus.identity import Identity
from aureus.memory.emoji import EmojiStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_busy_group_debounce import _IDENTITY
from tests.heartbeat.test_image_description_worker import KEY, _source
from tests.heartbeat.test_inbox_attention import Organs
from tests.prompt_assertions import dialogue_text

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def _png(color: str, size: tuple[int, int] = (16, 16)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_onebot_decode_distinguishes_emoji_from_ordinary_image() -> None:
    emoji_payload = {
        "post_type": "message",
        "message_type": "group",
        "self_id": 100,
        "group_id": 200,
        "user_id": 300,
        "message_id": 1,
        "message": [{"type": "image", "data": {"file": "emoji.png", "sub_type": 1}}],
    }
    image_payload = {
        **emoji_payload,
        "message_id": 2,
        "message": [{"type": "image", "data": {"file": "photo.png", "sub_type": 0}}],
    }
    emoji_msg = decode_message(emoji_payload, "100")
    image_msg = decode_message(image_payload, "100")
    assert emoji_msg is not None and emoji_msg.content == "【表情包】"
    assert image_msg is not None and image_msg.content == "[图片]"


@pytest.mark.asyncio
async def test_vision_selection_tolerates_cosmetic_sender_change_and_labels_message_id(
    tmp_path: Path,
) -> None:
    store = InboxStore(tmp_path / "inbox.db", ManualClock(NOW))
    raw = _png("teal")
    stored_perception = Perception(
        "qq",
        "sender",
        "[图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "m-vis"),
        attachments=(MediaReference("image", "pic-1"),),
        sender_nickname="旧昵称",
    )
    row = store.add(stored_perception, sender_name="旧昵称")
    assert row is not None
    # Incoming batch perception may carry a newer nickname/card than the stored snapshot.
    current_perception = replace(stored_perception, sender_nickname="新昵称")
    record = inbox_message_to_record(row)

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return raw, "image/png"

    selected = await select_vision_images(
        VisionConfig(max_images_per_request=3),
        store,
        read,
        lambda _: True,
        row.conversation,
        VisibilityScope.GROUP,
        (record,),
        (current_perception,),
        (),
    )
    assert len(selected) == 1
    assert f"来信 m{row.id}" in selected[0].image.source_label
    assert visible_images(store, row.conversation, selected) == (selected[0].image,)


def test_live_inbox_page_omits_missing_description_and_normalizes_legacy_emoji(
    tmp_path: Path,
) -> None:
    db = tmp_path / "inbox.db"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(db, clock)
    timeline.open()
    try:
        store = InboxStore(db, clock)
        emoji_row = store.add(
            Perception(
                "qq",
                "u1",
                "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "e1"),
                attachments=(MediaReference("image", "e-file", is_emoji=True),),
            )
        )
        img_row = store.add(
            Perception(
                "qq",
                "u1",
                "[图片]",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "i1"),
                attachments=(MediaReference("image", "i-file", is_emoji=False),),
            )
        )
        assert emoji_row and img_row
        history = ChatHistory(timeline, store, lambda _: True)
        records, _ = history.inbox_page(emoji_row.conversation, None, 10)
        by_id = {r.metadata["message_id"]: r for r in records}
        assert by_id["e1"].content == "【表情包】"
        assert by_id["i1"].content == "[图片]"
        assert "没有已取得的说明" not in by_id["e1"].content
        assert "没有已取得的说明" not in by_id["i1"].content

        assert store.save_image_note(
            img_row.id, img_row.perception, 0, InboxImageNote("vlm", "窗外下着雨")
        )
        records2, _ = history.inbox_page(img_row.conversation, None, 10)
        by_id2 = {r.metadata["message_id"]: r for r in records2}
        assert by_id2["i1"].content == "[图片：窗外下着雨]（历史说明）"
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("registered", [True, False])
@pytest.mark.parametrize("scene", ["", "小狗戴着墨镜，冲镜头竖起大拇指。"])
async def test_recognized_emoji_recalls_semantic_even_without_vlm(
    tmp_path: Path, registered: bool, scene: str
) -> None:
    clock = ManualClock(NOW)
    db = tmp_path / "app.db"
    catalog = EmojiStore(db, tmp_path / "emojis", clock)
    catalog.open()
    inbox = InboxStore(db, clock)
    raw = _png("orange")
    entry = catalog.collect(raw)
    assert entry.digest is not None
    from aureus.memory.emoji_types import EmojiTags

    assert catalog.register_recognition(
        entry.digest, EmojiTags(emotion=("开心",), content=("点赞",)), description=scene
    )
    if registered:
        assert catalog.update_catalog(entry.digest, is_registered=True)
    perception = Perception(
        "qq",
        "u1",
        "【表情包】",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "m-emoji"),
        attachments=(MediaReference("image", "em1", is_emoji=True),),
    )
    row = inbox.add(perception)
    assert row is not None

    async def no_call(_req: OrganRequest) -> OrganResponse:
        pytest.fail("Recognized emoji should not call any model")

    async def read(_src: Perception, _att: MediaReference) -> tuple[bytes, str]:
        return raw, "image/png"

    media = InboxMedia(no_call, catalog, inbox, image_match_enabled=False)
    media.read = read
    media.available = frozenset()  # VLM is NOT available.
    original = inbox_message_to_record(row)
    [enriched] = await media.enrich([original], [perception], ModelPreference.PREFERRED)
    [cached] = await media.cached_descriptions([original], row.conversation)
    visible = f"【表情包】{scene or '开心，点赞'}"
    assert visible in enriched.content and visible in cached.content
    assert catalog.allows_send(entry.digest) is registered


@pytest.mark.asyncio
async def test_recall_similar_caption_exact_vector_and_visibility_isolation(
    tmp_path: Path,
) -> None:
    clock = ManualClock(NOW)
    db = tmp_path / "inbox.db"
    store = InboxStore(db, clock)
    archive = InboxMediaArchive(
        db, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )

    group_img = _png("green")
    private_img = _png("purple")
    query_vec_img = _png("lime")

    group_msg = store.add(
        Perception(
            "qq",
            "u1",
            "[图片]",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room1", "g1"),
            attachments=(MediaReference("image", "g-file"),),
        )
    )
    private_msg = store.add(
        Perception(
            "qq",
            "friend",
            "[图片]",
            VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "private", "friend", "p1"),
            attachments=(MediaReference("image", "p-file"),),
        )
    )
    other_group_msg = store.add(
        Perception(
            "qq",
            "u2",
            "[图片]",
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "room2", "g2"),
            attachments=(MediaReference("image", "q-file"),),
        )
    )
    assert group_msg and private_msg and other_group_msg
    for row, data in ((group_msg, group_img), (private_msg, private_img)):
        archive.save(row, row.perception.attachments[0], data, "image/png")
    assert store.save_image_note(
        group_msg.id, group_msg.perception, 0, InboxImageNote("vlm_direct", "绿色森林风景")
    )
    # Simulate an existing private caption; ordinary collection never creates one here.
    with write_transaction(db, operation="test.seed_private_note") as conn:
        conn.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?",
            ('{"0":["vlm_direct","私密文档截图"]}', private_msg.id),
        )

    embed_calls: list[str | bytes] = []

    async def call(req: OrganRequest) -> OrganResponse:
        assert req.organ_id == "image_embedding"
        assert req.embedding_inputs
        embed_calls.append(req.embedding_inputs[0])
        return OrganResponse(
            "image_embedding",
            "",
            embeddings=((0.99, 0.14),),
            metadata={"embedding_space": "space-a"},
        )

    index = InboxImageIndex(
        db,
        call,
        lambda: True,
        clock=clock,
        allows=lambda _k: True,
        spaces=lambda: ((1, "space-a"),),
        files=InboxMediaFiles(tmp_path / "media", 4096),
    )

    # Exact digest hit for group image makes zero embedding calls.
    hit = await index.recall_similar_caption(
        other_group_msg.conversation,
        VisibilityScope.GROUP,
        group_img,
        "image/png",
        exclude_message_id=other_group_msg.id,
    )
    assert hit and hit.kind == "exact" and hit.text == "绿色森林风景"
    assert embed_calls == []

    # Private image caption must NEVER leak into a group chat.
    leaked = await index.recall_similar_caption(
        other_group_msg.conversation,
        VisibilityScope.GROUP,
        private_img,
        "image/png",
        exclude_message_id=other_group_msg.id,
    )
    assert leaked is None

    # Vector similarity hit in same active space returns saved group caption.
    assert await asyncio_index_save(index, group_msg.id, "g-file", "space-a", (1.0, 0.0))
    vec_hit = await index.recall_similar_caption(
        other_group_msg.conversation,
        VisibilityScope.GROUP,
        query_vec_img,
        "image/png",
        exclude_message_id=other_group_msg.id,
        min_score=0.95,
    )
    assert vec_hit and vec_hit.kind == "similar" and vec_hit.text == "绿色森林风景"
    assert embed_calls == [private_img, query_vec_img]


async def asyncio_index_save(
    index: InboxImageIndex, msg_id: int, file_id: str, space: str, vec: tuple[float, ...]
) -> bool:
    return index._save(msg_id, file_id, space, vec)


def _screenshot(result: str) -> bytes:
    with Image.new("RGB", (192, 64), "white") as screen, BytesIO() as output:
        ImageDraw.Draw(screen).text((8, 24), f"Build status: {result}", fill="black")
        screen.save(output, format="PNG")
        return output.getvalue()


def _submit(worker: ImageDescriptionWorker, row: InboxMessage) -> None:
    worker.start(
        row.conversation,
        row.perception.visibility,
        1,
        (),
        [inbox_message_to_record(row)],
        [row.perception],
    )


@pytest.mark.asyncio
async def test_near_match_never_becomes_observation(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    db = tmp_path / "inbox.db"
    store = InboxStore(db, clock)
    archive = InboxMediaArchive(
        db, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    original = store.add(_source("success"))
    target = store.add(_source("failure"))
    assert original and target
    data = {"success": _screenshot("PASS"), "failure": _screenshot("FAIL")}
    for row in (original, target):
        [item] = row.perception.attachments
        archive.save(row, item, data[item.file_id], "image/png")
    embeddings: list[str] = []
    recognitions: list[str] = []

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        return data[item.file_id], "image/png"

    async def describe(_source: Perception, item: MediaReference, _data: bytes, _mime: str) -> str:
        recognitions.append(item.file_id)
        return "构建成功" if item.file_id == "success" else "构建失败"

    async def embed(request: OrganRequest) -> OrganResponse:
        embeddings.append(request.organ_id)
        return OrganResponse(
            "image_embedding",
            "",
            embeddings=((0.94, sqrt(1 - 0.94**2)),),
            metadata={"embedding_space": "mock"},
        )

    index = InboxImageIndex(
        db,
        embed,
        lambda: True,
        clock=clock,
        spaces=lambda: ((1, "mock"),),
        allows=lambda _: True,
        files=InboxMediaFiles(tmp_path / "media", 4096),
    )
    worker = ImageDescriptionWorker(store, read, describe=describe)
    worker.caption_index = index
    _submit(worker, original)
    await worker.wait()
    assert index._save(original.id, "success", "mock", (1.0, 0.0))
    media = InboxMedia(embed, inbox_store=store)
    media.read = read
    media.caption_index = index
    [view] = await media.recall_earlier_images(
        [inbox_message_to_record(target)], KEY, ModelPreference.PREFERRED
    )
    [repeated] = await media.recall_earlier_images([view], KEY, ModelPreference.PREFERRED)
    assert repeated.content == view.content and repeated.content.count("构建成功") == 1
    before = store.get_visible_image(KEY, target.id, 0)
    assert before is not None
    _submit(worker, target)
    await worker.wait()
    reopened = InboxStore(db, clock).get_visible_image(KEY, target.id, 0)
    assert reopened is not None and reopened[2] is not None
    assert reopened[2].source == "vlm_direct"
    [confirmed] = await media.recall_earlier_images([view], KEY, ModelPreference.PREFERRED)
    assert "构建失败" in confirmed.content and "构建成功" not in confirmed.content
    assert embeddings == ["image_embedding"]
    assert {
        "source_visible": "构建成功" in view.content,
        "similarity_labeled": "相似" in view.content and "0.94" in view.content,
        "copied_note": before[2] is not None,
        "recognitions": recognitions,
        "direct_result": reopened[2].value == "构建失败",
    } == {
        "source_visible": True,
        "similarity_labeled": True,
        "copied_note": False,
        "recognitions": ["success", "failure"],
        "direct_result": True,
    }
    # Equal vector scores prefer the newest independent original. A former hint is never a seed.
    assert index._save(target.id, "failure", "mock", (1.0, 0.0))
    third = store.add(_source("third"))
    assert third
    third_data = _screenshot("RETRY")
    tie = await index.recall_similar_caption(
        KEY, VisibilityScope.GROUP, third_data, "image/png", exclude_message_id=third.id
    )
    assert tie and tie.kind == "similar" and tie.source_inbox_id == target.id
    assert tie.text == "构建失败" and tie.score == pytest.approx(0.94)
    assert embeddings == ["image_embedding"] * 2
    # A later identical copy of the target has no reason to embed or describe anything.
    repeat = store.add(_source("repeat"))
    assert repeat
    data["repeat"] = data["failure"]
    archive.save(repeat, repeat.perception.attachments[0], data["repeat"], "image/png")
    media = InboxMedia(embed, inbox_store=store, vision=VisionConfig(similar_caption_hints=False))
    media.read = read
    media.caption_index = index
    [copy] = await media.recall_earlier_images(
        [inbox_message_to_record(repeat)], KEY, ModelPreference.PREFERRED
    )
    assert copy.content.count("构建失败") == 1 and "相似" not in copy.content
    saved = store.get_visible_image(KEY, repeat.id, 0)
    assert saved and saved[2] == InboxImageNote("vlm_exact", "构建失败")
    _submit(worker, repeat)
    await worker.wait()
    assert embeddings == ["image_embedding"] * 2 and recognitions == ["success", "failure"]
    assert media.media and not media.media.invalid(media_witnesses(view))
    store.mark_recalled(KEY, "success")
    assert media.media.invalid(media_witnesses(view)) == media_witnesses(view)
    assert not media.media.invalid(media_witnesses(copy))


@pytest.mark.qq_integration
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["near", "equal", "miss", "disabled", "revoke"])
async def test_hint_on_first_dispatch_yields_to_independent_observation(
    tmp_path: Path, mode: str
) -> None:
    clock = ManualClock(NOW)
    db = tmp_path / "inbox.db"
    timeline = TimelineDatabase(db, clock)
    timeline.open()
    store = InboxStore(db, clock)
    stop = EmergencyStop(tmp_path / "stop.json", clock)
    archive = InboxMediaArchive(
        db, tmp_path / "media", clock, max_bytes=4096, total_bytes=8192, retention_days=30
    )
    old = replace(KEY, recipient_id="earlier-room")
    source = store.add(_source("success", conversation=old))
    assert source
    archive.save(source, source.perception.attachments[0], _screenshot("PASS"), "image/png")
    store.read_window(old, limit=1)
    assert store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm_direct", "构建成功")
    )
    observed = asyncio.Event()
    blocked = set()
    embeddings: list[str] = []
    backfill: list[str] = []
    recognitions: list[bytes | None] = []
    score = {"equal": 1.0, "miss": 0.899}.get(mode, 0.94)

    class CountingOrgans(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id == "image_embedding":
                # Retrieval pins the active space, while independent index backfill discovers it.
                bucket = embeddings if request.embedding_space == "mock" else backfill
                bucket.append("current" if request.embedding_inputs == (data,) else "archive")
                return OrganResponse(
                    "image_embedding",
                    "",
                    embeddings=((score, sqrt(1 - score**2)),),
                    metadata={"embedding_space": "mock"},
                )
            if request.organ_id == "vlm":
                recognitions.append(request.media_bytes)
                await observed.wait()
                return OrganResponse("vlm", "构建失败")
            if request.context.get("task") == "plan":
                observed.set()
                await asyncio.wait_for(heart._wait_for_background_images(), 4)
                if mode == "revoke":
                    blocked.add(old)
            return await super().call(request)

    organs = CountingOrgans()
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=organs,
        identity=Identity.model_validate(_IDENTITY),
        config=HeartbeatConfig(message_debounce_mode="off", split_reply_enabled=False),
        vision=VisionConfig(background_descriptions=True, similar_caption_hints=mode != "disabled"),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _: None)
    heart.set_inbox_route_filter(lambda key: key not in blocked)
    heart.update_available_organs(frozenset({"planner", "replyer", "vlm"}))
    index = InboxImageIndex(
        db,
        organs.call,
        lambda: True,
        clock=clock,
        spaces=lambda: ((1, "mock"),),
        allows=lambda key: key not in blocked,
        files=InboxMediaFiles(tmp_path / "media", 4096),
    )
    assert index._save(source.id, "success", "mock", (1.0, 0.0))
    heart.set_inbox_image_indexer(index)
    data = _screenshot("FAIL")

    async def read(_source: Perception, item: MediaReference) -> tuple[bytes, str]:
        assert item.file_id == "failure"
        return data, "image/png"

    heart.set_inbox_attachment_reader(read)
    heart.wake_up()
    try:
        target = store.add(replace(_source("failure"), sender_id="owner", mentioned=True))
        assert target
        archive.save(target, target.perception.attachments[0], data, "image/png")
        heart.on_inbox_message(target)
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        await heart._wait_for_background_images()
        [planner] = [req for req in organs.requests if req.context.get("task") == "plan"]
        text = dialogue_text(planner)
        hint = mode not in ("miss", "disabled")
        assert text.count("构建成功") == int(hint)
        assert (f"相似图片参考 {score:.2f}，非本图说明" in text) is hint
        assert "[图片]" in text and "构建失败" not in text
        assert embeddings == ([] if mode == "disabled" else ["current"])
        assert backfill == ["current"]
        assert recognitions == [data]
        snapshot = store.get_visible_image(KEY, target.id, 0)
        assert snapshot and snapshot[2] == InboxImageNote("vlm_direct", "构建失败")
        replies = [req for req in organs.requests if req.context.get("task") == "reply"]
        if mode == "revoke":
            assert not replies
            [interruption] = timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
            assert "已读媒体说明或来源已变化" in interruption.content
        else:
            [reply] = replies
            text = dialogue_text(reply)
            assert text.count("构建失败") == 1 and "构建成功" not in text
    finally:
        observed.set()
        await heart.shut_down()
        timeline.close()
