"""T8: authenticated Inbox projections and scoped invalidation, without a QQ connection."""

import asyncio
import json
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.common.inbox_media_files import InboxMediaFiles
from aureus.common.sqlite import write_transaction
from aureus.heartbeat import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import (
    ConversationKey,
    InboxImageNote,
    InboxMessage,
    InboxStore,
    SentMedia,
)
from aureus.heartbeat.live import TOPIC_INBOX, TOPIC_RESYNC, LiveEvent, LiveEventHub
from aureus.heartbeat.media_context import MediaContext, MediaPage, MediaPurpose
from aureus.heartbeat.perception import ForwardLayer, ForwardMediaSlot, MessageComponent
from aureus.memory import EmojiStore
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import VisibilityScope
from tests.web.config_rig import ConfigRig
from tests.web.test_inbox_api import GROUP, MESSAGES
from tests.web.test_timeline_api import NOW
from tests.web.test_websocket import SAME_ORIGIN

KEY = ConversationKey(**GROUP)
SCENE = "小狗用鼻子顶起蓝色气球"
CAPTION = "远处的小船靠岸了"
ASSET = "private-local-only.png"
ORIGINAL = "original-not-a-download-handle.png"


def picture(color: str) -> bytes:
    image = BytesIO()
    Image.new("RGB", (4, 5), color).save(image, "PNG")
    return image.getvalue()


def message(identifier: str, *, outgoing: bool = False) -> Perception:
    return Perception(
        "qq",
        "1" if outgoing else "8",
        "原文 [图片]",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("1", "group", "2", identifier),
        components=(
            MessageComponent("reply", 0, target_message_id="55"),
            MessageComponent("text", 1, text="原文 [图片]"),
            MessageComponent("image", 2),
            MessageComponent("text", 3, text="和"),
            MessageComponent("image", 4),
            MessageComponent("image", 5),
        )
        if outgoing
        else (
            MessageComponent("image", 0, attachment_index=0),
            MessageComponent(
                "forward",
                1,
                text="旧转发",
                forward_id="internal-ticket",
                forward_media_slots=(ForwardMediaSlot(0, 3, 1),),
                forward_children=(ForwardLayer("private-child"),),
            ),
        ),
        attachments=()
        if outgoing
        else (
            MediaReference("image", ORIGINAL, name="../unsafe-local-name.png"),
            MediaReference("image", "forward.png", forward_sender="nested-speaker"),
        ),
    )


@dataclass
class Thread:
    app: ConfigRig
    store: InboxStore
    emojis: EmojiStore
    allowed: set[ConversationKey]
    live: LiveEventHub
    source: InboxMessage
    sent: InboxMessage
    sticker: str
    asset: Path

    def read(self, **params: int) -> list[dict[str, Any]]:
        response = self.app.client.get(MESSAGES, params={**GROUP, **params})
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        return response.json()["messages"]


@pytest.fixture
def thread(tmp_path: Path) -> Iterator[Thread]:
    async def never_embed(request: OrganRequest) -> OrganResponse:
        raise AssertionError("Viewing confirmed media must never call the embedding model")

    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    emojis = EmojiStore(tmp_path / "emoji.db", tmp_path / "memory", clock)
    emojis.open()
    live = LiveEventHub()
    allowed = {KEY}
    images = InboxImageIndex(
        store.db_path,
        never_embed,
        lambda: False,
        clock=clock,
        allows=allowed.__contains__,
        files=InboxMediaFiles(AureusPaths(tmp_path).inbox_media_dir, 5000),
    )
    app = ConfigRig(
        tmp_path,
        clock=clock,
        inbox_store=store,
        resource_images=images,
        emoji_store=emojis,
        allows_inbox_conversation=allowed.__contains__,
        live_hub=live,
    )
    try:
        app.log_in()
        source = store.add(message("55"))
        assert source
        archive = InboxMediaArchive(
            store.db_path,
            app.paths.inbox_media_dir,
            clock,
            max_bytes=5000,
            total_bytes=20000,
            retention_days=10,
        )
        raw = picture("red")
        archive.save(source, source.perception.attachments[0], raw, "image/png")
        sticker, _ = emojis.upload(picture("green"), registration_description=SCENE)
        asset = app.paths.chat_assets_dir / "1" / "group" / "2" / ASSET
        asset.parent.mkdir(parents=True)
        asset.write_bytes(picture("blue"))
        sent = store.add_delivered(
            message("56", outgoing=True),
            sender_name="测试机器人",
            sent_media=(
                SentMedia(5, "asset", sha256(asset.read_bytes()).hexdigest(), asset_name=ASSET),
                SentMedia(4, "resend", sha256(raw).hexdigest(), source.id, ORIGINAL, 0),
                SentMedia(2, "sticker", sticker),
            ),
        )
        assert sent
        yield Thread(app, store, emojis, allowed, live, source, sent, sticker, asset)
    finally:
        app.close()


def test_both_page_shapes_expose_only_the_confirmed_media_view(thread: Thread) -> None:
    assert thread.store.save_image_note(
        thread.source.id, thread.source.perception, 0, InboxImageNote("vlm", CAPTION)
    )
    assert thread.store.add(message("57"))
    [cursor] = thread.read(limit=1, before_id=thread.sent.id + 1)
    [numbered] = thread.read(limit=1, page=2)
    assert cursor == numbered
    assert cursor["content"] == "原文 [图片]"
    assert cursor["attachments"] == []
    assert cursor["sent_media"] == [
        dict(position=2, kind="sticker", description=SCENE, origin="catalog", availability="ready"),
        dict(position=4, kind="image", description=CAPTION, origin="legacy", availability="ready"),
        dict(position=5, kind="image", description=None, origin="none", availability="pending"),
    ]
    public = json.dumps(cursor)
    for value in (
        thread.sticker,
        ORIGINAL,
        ASSET,
        "digest",
        "file_id",
        "source_position",
        "source_inbox_id",
        "asset_name",
        "witness",
        "base64",
        "inbox_media_dir",
    ):
        assert value not in public
    [incoming] = thread.read(limit=1)
    assert "sent_media" not in incoming
    assert incoming["attachments"][0]["file_id"] == ORIGINAL
    for value in (
        "unsafe-local-name",
        "forward_id",
        "internal-ticket",
        "forward_media_slots",
        "forward_children",
        "private-child",
        "nested-speaker",
    ):
        assert value not in json.dumps(incoming)
    assert ORIGINAL not in json.dumps(thread.read(page=1))
    for identifier, position, recipient in (
        (thread.sent.id, 2, "2"),
        (thread.source.id, 0, "3"),
        (thread.source.id, 3, "2"),
    ):
        denied = thread.app.client.get(
            f"{MESSAGES}/{identifier}/images/{position}",
            params={**GROUP, "recipient_id": recipient, "view": "description", "file_id": ORIGINAL},
        )
        assert denied.status_code == 404 and denied.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("stored", "origin"), [("vlm_direct", "direct"), ("vlm_exact", "exact"), ("vlm", "legacy")]
)
def test_resend_and_original_agree_without_exposing_storage_tags(
    thread: Thread, stored: str, origin: str
) -> None:
    source = thread.source
    with write_transaction(thread.store.db_path, operation="test.caption_origin") as db:
        db.execute(
            "UPDATE inbox_messages SET image_notes=json_object('0', json_array(?, ?)) WHERE id=?",
            (stored, CAPTION, source.id),
        )
    result = thread.app.client.get(
        f"{MESSAGES}/{source.id}/images/0", params={**GROUP, "view": "description"}
    )
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    assert result.json() == dict(description=CAPTION, origin=origin, source="vlm", reason=None)
    for messages in (thread.read(), thread.read(page=1)):
        assert messages[0]["sent_media"][1] == dict(
            position=4, kind="image", description=CAPTION, origin=origin, availability="ready"
        )


def test_asset_uses_only_current_matching_original_with_trusted_caption(thread: Thread) -> None:
    source = thread.store.add(message("57"))
    assert source
    archive = InboxMediaArchive(
        thread.store.db_path,
        thread.app.paths.inbox_media_dir,
        thread.app.clock,
        max_bytes=5000,
        total_bytes=20000,
        retention_days=10,
    )
    archive.save(source, source.perception.attachments[0], thread.asset.read_bytes(), "image/png")
    legacy = InboxImageNote("vlm", "未经确认的旧图注")
    assert thread.store.save_image_note(source.id, source.perception, 0, legacy)
    assert thread.read()[1]["sent_media"][2]["description"] is None
    assert thread.store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm_direct", CAPTION), expected_note=legacy
    )
    assert thread.read()[1]["sent_media"][2] == dict(
        position=5, kind="image", description=CAPTION, origin="exact", availability="ready"
    )
    thread.store.mark_recalled(KEY, "57")
    assert thread.read()[1]["sent_media"][2]["description"] is None


def test_late_description_live_refresh_and_withdrawal(thread: Thread) -> None:
    assert thread.read()[0]["sent_media"][1]["availability"] == "pending"
    source = thread.source
    assert thread.store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm", CAPTION)
    )
    assert thread.read()[0]["sent_media"][1]["description"] == CAPTION
    assert thread.emojis.update_catalog(thread.sticker, description="小狗转身接住气球")
    assert thread.read(page=1)[0]["sent_media"][0]["description"] == "小狗转身接住气球"
    assert thread.emojis.update_catalog(thread.sticker, is_banned=True)
    thread.asset.write_bytes(picture("purple"))
    thread.store.mark_recalled(KEY, "55")
    sent = thread.read()[0]
    assert CAPTION not in str(sent)
    assert all(
        part["description"] is None and part["availability"] == "unavailable"
        for part in sent["sent_media"]
    )
    thread.store.mark_recalled(KEY, "56")
    assert "sent_media" not in thread.read()[0]
    thread.allowed.clear()
    assert not thread.read()
    assert not thread.store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm", "过期")
    )


@pytest.mark.parametrize("expire", [False, True])
def test_authorization_checked_after_off_loop_projection(
    thread: Thread,
    monkeypatch: pytest.MonkeyPatch,
    expire: bool,
) -> None:
    resolve = MediaContext.resolve
    calls: list[list[int]] = []

    def read(
        self: MediaContext, rows: Sequence[InboxMessage], *, purpose: MediaPurpose
    ) -> MediaPage:
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        assert purpose == "console"
        calls.append([row.id for row in rows])
        parts = resolve(self, rows, purpose=purpose)
        assert parts[thread.sent.id][0].text == SCENE
        if expire:
            thread.app.clock.advance(timedelta(days=WebConfig().session_days))
        else:
            thread.allowed.clear()
        return parts

    monkeypatch.setattr(MediaContext, "resolve", read)
    response = thread.app.client.get(MESSAGES, params=GROUP)
    assert calls == [[thread.sent.id]]
    assert response.headers["Cache-Control"] == "no-store"
    assert SCENE not in response.text
    if expire:
        assert response.status_code == 401
    else:
        assert response.json() == {"messages": [], "next_before_id": None}


def test_scoped_socket_releases_media_subscription_on_disconnect(thread: Thread) -> None:
    source = thread.source
    changes = thread.store.media_changes
    assert not changes
    with thread.app.client as client:
        with client.websocket_connect("/ws", headers=SAME_ORIGIN):
            assert not changes
        for i in range(2):
            with client.websocket_connect("/ws?events=1", headers=SAME_ORIGIN) as socket:
                assert client.portal is not None
                assert client.portal.call(len, changes) == 1
                assert thread.store.save_image_note(
                    source.id, source.perception, 0, InboxImageNote("vlm", f"说明{i}")
                )
                assert socket.receive_json() == {
                    "type": "event",
                    "topic": TOPIC_INBOX,
                    "data": {"conversation": asdict(KEY), "media_changed": True},
                }
                thread.allowed.clear()
                assert thread.store.save_image_note(
                    source.id, source.perception, 0, InboxImageNote("vlm", f"不可见说明{i}")
                )
                thread.live.publish(LiveEvent(TOPIC_RESYNC))
                assert socket.receive_json()["topic"] == TOPIC_RESYNC
                thread.allowed.add(KEY)
            assert not changes


def test_faulty_listener_does_not_undo_a_committed_note(
    thread: Thread, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_key: ConversationKey) -> None:
        raise RuntimeError("private-error-content")

    observed: list[ConversationKey] = []
    thread.store.media_changes.subscribe(broken)
    thread.store.media_changes.subscribe(observed.append)
    source = thread.source
    assert thread.store.save_image_note(
        source.id, source.perception, 0, InboxImageNote("vlm", CAPTION)
    )
    assert "RuntimeError" in caplog.text and "private-error-content" not in caplog.text
    assert observed == [KEY]
    assert thread.read()[0]["sent_media"][1]["description"] == CAPTION
    thread.store.mark_recalled(KEY, "55")
    assert observed == [KEY, KEY]
