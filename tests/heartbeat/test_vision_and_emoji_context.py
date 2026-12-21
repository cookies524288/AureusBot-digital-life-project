"""Tests for vision visibility, emoji vs image context tags, and similar image recall (D428)."""

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.channels.onebot import decode_message
from aureus.common import ManualClock, VisionConfig
from aureus.common.inbox_media_schema import initialize_media_schema
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.chat_history import ChatHistory
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.vision_selection import select_vision_images, visible_images
from aureus.memory.emoji import EmojiStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import TimelineDatabase, VisibilityScope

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
        assert by_id2["i1"].content == "[图片：窗外下着雨]"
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
    with write_transaction(db, operation="test.media_schema") as conn:
        initialize_media_schema(conn)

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
    assert store.save_image_note(
        group_msg.id, group_msg.perception, 0, InboxImageNote("vlm", "绿色森林风景")
    )
    with write_transaction(db, operation="test.seed_private_note") as conn:
        conn.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?",
            ('{"0":["vlm","私密文档截图"]}', private_msg.id),
        )
    group_digest = sha256(group_img).hexdigest()
    private_digest = sha256(private_img).hexdigest()
    with write_transaction(db, operation="test.seed_media") as conn:
        conn.execute(
            "INSERT INTO inbox_media_assets(digest, mime, size, available, saved_at)"
            " VALUES (?, 'image/png', ?, 1, ?)",
            (group_digest, len(group_img), NOW.isoformat()),
        )
        conn.execute(
            "INSERT INTO inbox_media_links(message_id, position, file_id, digest)"
            " VALUES (?, 0, 'g-file', ?)",
            (group_msg.id, group_digest),
        )
        conn.execute(
            "INSERT INTO inbox_media_assets(digest, mime, size, available, saved_at)"
            " VALUES (?, 'image/png', ?, 1, ?)",
            (private_digest, len(private_img), NOW.isoformat()),
        )
        conn.execute(
            "INSERT INTO inbox_media_links(message_id, position, file_id, digest)"
            " VALUES (?, 0, 'p-file', ?)",
            (private_msg.id, private_digest),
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
    )

    # Exact digest hit for group image makes zero embedding calls.
    hit = await index.recall_similar_caption(
        other_group_msg.conversation,
        VisibilityScope.GROUP,
        group_img,
        "image/png",
        exclude_message_id=other_group_msg.id,
    )
    assert hit == "绿色森林风景"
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
    assert vec_hit == "绿色森林风景"
    assert embed_calls == [private_img, query_vec_img]


async def asyncio_index_save(
    index: InboxImageIndex, msg_id: int, file_id: str, space: str, vec: tuple[float, ...]
) -> bool:
    return index._save(msg_id, file_id, space, vec)
