# Adapted from MaiBot 1.4.8, pytests/maisaka/test_emoji_attachment.py (GPL-3.0).
"""T1: compare synthetic OneBot frames, delivery receipts and durable image identities."""

import asyncio
from base64 import b64decode
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from logging import getLogger
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageSequence

from aureus.channels.gif_normalize import MAX_QQ_GIF_FRAMES
from aureus.channels.onebot_transport import OneBotError
from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.heartbeat.image_memory_source import ImageMemorySource
from aureus.heartbeat.inbox_store import ConversationKey, InboxMessage, InboxStore, SentMedia
from aureus.heartbeat.perception import MessageKind, OutgoingMessage, QQChatAction, VisibilityScope
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.memory.emoji_types import EmojiTags
from aureus.organs import OrganRequest, OrganResponse
from tests.channels import test_qq_behavior_replay as scenarios
from tests.channels.test_gif_normalize import _make_animated_image
from tests.channels.test_native_chat_actions import (
    KEY,
    SENDER,
    ActionPeer,
    native_step,
    png,
    settle,
)
from tests.channels.test_qq_behavior_replay import START, Replay, open_replay
from tests.channels.test_qq_random_actions import settle_social
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event
from tests.channels.test_sticker_play_replay import FollowupEmbedding, ask, enter, notify

pytestmark = [pytest.mark.asyncio, pytest.mark.qq_integration]
PRIVATE = ConversationKey("qq", str(ACCOUNT), "private", str(SENDER))
SCENE = "红蓝两种颜色交替闪烁。"
TAGS = EmojiTags(("欢呼",), ("闪烁",))


@pytest.fixture
def peer(monkeypatch: pytest.MonkeyPatch) -> ActionPeer:
    instance = ActionPeer()
    monkeypatch.setattr(scenarios, "FakeOneBot", lambda: instance)
    return instance


@pytest.fixture(scope="module")
def gif() -> bytes:
    return _make_animated_image(
        "GIF", size=(16, 16), frames=240, duration=50, colors=("red", "blue")
    )


def register(replay: Replay, data: bytes) -> str:
    catalog = replay.core.emoji_store
    assert catalog is not None
    entry = catalog.collect(data, description=SCENE, register=True)
    assert entry.digest is not None and entry.is_registered
    assert catalog.fill_missing_tags(entry.digest, TAGS)
    return entry.digest


def assert_frame(frame: dict[str, Any], original: bytes, *, sticker: bool) -> None:
    assert frame["type"] == "image"
    data = frame["data"]
    assert data.keys() == ({"file", "sub_type"} if sticker else {"file"})
    assert data.get("sub_type") == (1 if sticker else None)
    assert data["file"].startswith("base64://")
    actual = b64decode(data["file"].removeprefix("base64://"), validate=True)
    if original.startswith(b"GIF"):
        assert actual != original
        with Image.open(BytesIO(actual)) as image:
            colors = [
                frame.convert("RGB").getpixel((0, 0)) for frame in ImageSequence.Iterator(image)
            ]
            assert 2 <= len(colors) <= MAX_QQ_GIF_FRAMES
            assert set(colors) == {(255, 0, 0), (0, 0, 255)}
    else:
        assert actual == original


def assert_link(
    store: InboxStore,
    sent: InboxMessage,
    original: bytes,
    kind: str,
    *,
    position: int = 0,
    source: InboxMessage | None = None,
    index: int = 0,
    asset: str | None = None,
) -> None:
    perception = sent.perception
    assert sent.direction == "outgoing" and perception.sender_id == str(ACCOUNT)
    assert not perception.attachments
    component = perception.components[position]
    assert component.kind == "image" and component.position == position
    assert component.attachment_index is None
    assert "base64://" not in repr(perception) and SCENE not in perception.content
    rows = store.recent_non_notice(sent.conversation, perception.visibility, 10)
    links = store.sent_media_for(rows)
    assert set(links) == {sent.id}
    [link] = links[sent.id]
    assert link.component_position == position and link.kind == kind
    assert link.digest == sha256(original).hexdigest()
    assert link.asset_name == asset
    assert link.source_inbox_id == (source.id if source else None)
    assert link.source_position == (index if source else None)
    assert link.source_file_id == (source.perception.attachments[index].file_id if source else None)
    reader = ImageMemorySource(store, lambda key: key == sent.conversation, lambda _: True)
    witness = reader.capture(sent, position, "segment")
    assert witness and witness.origin == "sent" and witness.digest == link.digest
    assert witness.kind == ("sticker" if kind == "sticker" else "image")
    assert reader.current(witness, "recall")


@pytest.mark.parametrize("mode", ["only", "before", "after", "late", "followup"])
async def test_confirmed_selection_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, gif: bytes, mode: str
) -> None:
    clock = ManualClock(START)
    async with open_replay(
        tmp_path, monkeypatch, clock, emoji_followup_enabled=mode in {"late", "followup"}
    ) as replay:
        heart, inbox, catalog = (
            replay.core.heartbeat,
            replay.core.inbox_store,
            replay.core.emoji_store,
        )
        assert inbox and catalog
        monkeypatch.setattr(heart, "_social_random", lambda: 1.0)
        digest = register(replay, gif)
        embedding = FollowupEmbedding(replay) if mode == "followup" else None
        replay.planner.plan = {"reply": True, "intent": "欢呼"}
        if mode == "only":
            replay.planner.plan["reply_mode"] = "sticker"
        else:
            replay.planner.plan["quote_source"] = True
            if mode != "followup":
                replay.planner.plan["select_emoji"] = {
                    "emotion": "欢呼",
                    "before_text": mode == "before",
                }
        selecting, selected, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        if mode != "late":
            release.set()

        selector = heart._conversation.emoji_selector
        assert selector is not None
        select = selector.select

        async def choose(*args: Any, **kwargs: Any) -> EmojiReplyPart | None:
            selecting.set()
            await release.wait()
            result = await select(*args, **kwargs)
            selected.set()
            return result

        async def respond(request: OrganRequest) -> OrganResponse:
            if request.context["task"] == "emoji":
                return OrganResponse(request.organ_id, '{"selected":1}')
            if mode != "followup":
                await (selecting if mode == "late" else selected).wait()
            return OrganResponse(request.organ_id, "太好了！")

        monkeypatch.setattr(selector, "select", choose)
        monkeypatch.setattr(replay.replyer, "process", respond)
        await ask(replay, 6100)
        await replay.step()
        await settle(replay)
        if mode in {"late", "followup"}:
            assert len(peer.writes) == 1 and catalog.browse("", 0, 10)[0].use_count == 0
            if embedding:
                assert not embedding.queries
                clock.advance(timedelta(seconds=4))
                await heart.beat()
                await asyncio.wait_for(embedding.pending.wait(), 2)
                assert not selecting.is_set()
                embedding.release.set()
            release.set()
            await heart._sticker_followups.wait()
            if embedding:
                assert sorted(embedding.queries) == sorted(["我们完成啦！\n太好了！", "高兴"])
        await heart.beat()
        await settle(replay)
        frames = [params["message"] for method, params in peer.writes if method == "send_msg"]
        assert len(frames) == len(peer.writes) == (1 if mode == "only" else 2)
        image_index = 0 if mode in {"only", "before"} else 1
        [image] = frames.pop(image_index)
        assert_frame(image, gif, sticker=True)
        if mode != "only":
            assert frames == [
                [
                    {"type": "reply", "data": {"id": "6100"}},
                    {"type": "text", "data": {"text": "太好了！"}},
                ]
            ]
        [entry] = catalog.browse("", 0, 10)
        assert entry.use_count == 1 and entry.digest == digest and entry.grouped_tags == TAGS
        assert (heart._social_receipts.get(KEY).image_cooldown_at is not None) == (
            mode == "followup"
        )
        delivered = replay.records("reply_delivered")
        assert len(delivered) == len(peer.writes)
        receipt = str(-6001 - image_index)
        assert [
            row.metadata["message_id"] for row in delivered if not row.metadata.get("segment")
        ] == [receipt]
        assert not replay.records("reply_delivery_failed")
        path = inbox.db_path
    reopened = InboxStore(path, clock)
    sent = reopened.find_platform_message(KEY, receipt)
    assert sent is not None
    assert_link(reopened, sent, gif, "sticker")


@pytest.mark.parametrize("group", [GROUP, None])
@pytest.mark.parametrize("sticker", [False, True])
async def test_resend_uses_second_original_instead_of_trigger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    peer: ActionPeer,
    group: int | None,
    sticker: bool,
) -> None:
    key = KEY if group else PRIVATE
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        inbox = replay.core.inbox_store
        assert inbox
        peer.media.update(first=png("green"), second=png("red"))
        data = peer.media["second"]
        if sticker:
            register(replay, data)
        parts = [
            {"type": "text", "data": {"text": "先看两张图"}},
            {"type": "image", "data": {"file": "first"}},
            {"type": "image", "data": {"file": "second", "sub_type": int(sticker)}},
        ]
        await replay.receive(event(7401, SENDER, parts, group=group))
        await replay.step()
        await replay.receive(event(7402, SENDER, "重发第二张", group=group))
        await native_step(
            replay,
            "qq_resend_image",
            "completed",
            target_record_id=replay.incoming("7401", key).id,
            image_number=2,
        )
        [(method, params)] = peer.writes
        assert method == "send_msg" and params["message_type"] == key.kind
        [image] = params["message"]
        assert_frame(image, data, sticker=sticker)
        source = inbox.find_platform_message(key, "7401")
        sent = inbox.find_platform_message(key, "-6001")
        assert source and sent and source.id != replay.incoming("7402", key).id
        assert_link(inbox, sent, data, "sticker" if sticker else "resend", source=source, index=1)


@pytest.mark.parametrize("mode", ["qq_plus_one", "repeat"])
@pytest.mark.parametrize("sticker", [False, True])
async def test_repeat_keeps_latest_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, mode: str, sticker: bool
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        inbox, catalog = replay.core.inbox_store, replay.core.emoji_store
        assert inbox and catalog
        data = peer.media["repeat"] = png("green")
        as_sticker = mode == "repeat" or sticker
        if as_sticker:
            register(replay, data)
        part = {"type": "image", "data": {"file": "repeat", "sub_type": int(sticker)}}
        if mode == "repeat":
            await enter(replay)
            replay.planner.plan = {
                "reply": True,
                "intent": "跟一次",
                "reply_mode": "repeat",
                "stay_in_conversation": True,
            }
        await notify(replay, 6301, SENDER, [part])
        if mode == "repeat":
            await replay.step()
            assert not peer.writes
        await notify(replay, 6302, SENDER + 1, [part])
        if mode == "repeat":
            await replay.step()
            await settle(replay)
        else:
            await native_step(replay, mode, "completed")
        [(_, params)] = peer.writes
        [image] = params["message"]
        assert_frame(image, data, sticker=as_sticker)
        source = inbox.find_platform_message(KEY, "6302")
        sent = inbox.find_platform_message(KEY, "-6001")
        assert source and sent
        assert_link(inbox, sent, data, "sticker" if as_sticker else "resend", source=source)
        assert sum(entry.use_count for entry in catalog.browse("", 0, 10)) == int(as_sticker)


async def test_duel_records_selection_without_binding_the_incoming_sticker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    clock = ManualClock(START)
    async with open_replay(
        tmp_path, monkeypatch, clock, random_actions={"qq_emoji_duel_probability": 1.0}
    ) as replay:
        heart, inbox, catalog = (
            replay.core.heartbeat,
            replay.core.inbox_store,
            replay.core.emoji_store,
        )
        assert inbox and catalog
        monkeypatch.setattr(heart, "_social_random", lambda: 0.0)
        peer.media["trigger"] = png("red")
        sent_data = png("blue")
        register(replay, sent_data)

        async def choose(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "emoji"
            return OrganResponse(request.organ_id, '{"selected":1}')

        monkeypatch.setattr(replay.replyer, "process", choose)
        sticker = {"type": "image", "data": {"file": "trigger", "sub_type": 1}}
        await notify(replay, 6351, SENDER, [sticker])
        await settle_social(replay)
        assert not peer.writes
        await notify(replay, 6352, SENDER + 1, [sticker])
        await settle_social(replay)
        [(_, params)] = peer.writes
        [image] = params["message"]
        assert_frame(image, sent_data, sticker=True)
        assert heart._social_receipts.get(KEY).image_cooldown_at == clock.now()
        assert catalog.browse("", 0, 10)[0].use_count == 1
        sent = await replay.wait_for_archived()
        assert_link(inbox, sent, sent_data, "sticker")


@pytest.mark.parametrize("key", [KEY, PRIVATE])
async def test_asset_keeps_scoped_leaf_and_original_gif(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    peer: ActionPeer,
    key: ConversationKey,
    gif: bytes,
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        inbox = replay.core.inbox_store
        assert inbox is not None
        folder = replay.core.paths.chat_assets_dir / key.account_id / key.kind / key.recipient_id
        folder.mkdir(parents=True)
        name = "动图.gif"
        (folder / name).write_bytes(gif)
        await replay.receive(
            event(7310, SENDER, "给我那张动图", group=GROUP if key == KEY else None)
        )
        await native_step(replay, "qq_send_asset", "completed", name=name)
        [(_, params)] = peer.writes
        [image] = params["message"]
        assert_frame(image, gif, sticker=False)
        sent = inbox.find_platform_message(key, "-6001")
        assert sent
        assert_link(inbox, sent, gif, "asset", asset=name)


def addressed(source: InboxMessage, *, digest: str | None = None) -> OutgoingMessage:
    return OutgoingMessage(
        "qq",
        source.conversation.recipient_id,
        "",
        MessageKind.REPLY,
        "测试",
        timeline_id=71,
        route=source.perception.route,
        visibility=source.perception.visibility,
        emoji_digest=digest,
    )


@pytest.mark.parametrize("index,registered", [(0, True), (1, True), (0, False)])
async def test_context_emoji_uses_sticker_index_and_keeps_body_on_invalid_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, index: int, registered: bool
) -> None:
    """P6 uses a typed QQ image reference and still requires a registered sticker."""
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, inbox, catalog = replay.core.qq, replay.core.inbox_store, replay.core.emoji_store
        assert qq and inbox and catalog
        original = peer.media["sticker"] = png("blue")
        catalog.collect(original, description="挥手", register=registered)
        parts = [
            {"type": "text", "data": {"text": "配图"}},
            {"type": "image", "data": {"file": "sticker", "sub_type": 1}},
        ]
        await notify(replay, 6401, SENDER, parts)
        await notify(replay, 6402, SENDER, [{"type": "text", "data": {"text": "重发"}}])
        source = inbox.find_platform_message(KEY, "6401")
        trigger = inbox.find_platform_message(KEY, "6402")
        assert source and trigger
        message = addressed(trigger)
        qq.show(
            replace(
                message,
                content="正文",
                quote_source=True,
                qq_action=QQChatAction("at", str(SENDER)),
            )
        )
        await settle(replay)
        action = QQChatAction("resend_image", "6401", attachment_index=index)
        attempt = qq.send_native_action(replace(message, qq_action=action))
        valid = registered and index == 0
        if valid:
            assert await attempt == "-6002"
        else:
            with pytest.raises(OneBotError, match="原图"):
                await attempt
        assert len(peer.writes) == 1 + int(valid)
        assert peer.writes[0][1]["message"] == [
            {"type": "reply", "data": {"id": "6402"}},
            {"type": "at", "data": {"qq": str(SENDER)}},
            {"type": "text", "data": {"text": "正文"}},
        ]
        body = inbox.find_platform_message(KEY, "-6001")
        assert body and not inbox.sent_media_for([body])
        assert catalog.browse("", 0, 10)[0].use_count == int(valid)
        sent = inbox.find_platform_message(KEY, "-6002")
        if valid:
            [image] = peer.writes[1][1]["message"]
            assert_frame(image, original, sticker=True)
            assert sent and sent.perception.source_message_id == "6402"
            assert_link(inbox, sent, original, "sticker", source=source)
        else:
            assert sent is None


@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("fault", ["none", "transaction", "notification"])
async def test_archive_order_rollback_and_observation_only_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    peer: ActionPeer,
    caplog: pytest.LogCaptureFixture,
    after: bool,
    fault: str,
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, inbox, catalog = replay.core.qq, replay.core.inbox_store, replay.core.emoji_store
        assert qq and inbox and catalog
        raw = png("blue")
        digest = register(replay, raw)
        await ask(replay, 6701)
        trigger = inbox.find_platform_message(KEY, "6701")
        assert trigger and trigger.perception.route
        order: list[str] = []
        failures: list[str] = []
        # Core installs its own logging handlers in the temporary home.
        monkeypatch.setattr(getLogger("aureus.channels.qq"), "handlers", [caplog.handler])
        if fault == "transaction":
            with write_transaction(inbox.db_path, operation="test.fail_receipt") as db:
                db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON inbox_sent_media
                           BEGIN SELECT RAISE(ABORT, 'synthetic-private-detail'); END""")

        def observe(sent: InboxMessage) -> None:
            order.append("observed")
            assert_link(inbox, sent, raw, "sticker", position=1)
            if fault == "notification":
                raise RuntimeError("synthetic-private-detail")

        monkeypatch.setattr(qq, "_on_inbox_message", observe)
        message = replace(
            addressed(trigger, digest=digest),
            quote_source=True,
            capture_confirmation=lambda: order.append("captured"),
            confirm_after_archive=after,
            confirm_platform_delivery=order.append,
            report_delivery_failure=failures.append,
        )
        qq.show(message)
        await settle(replay)
        [(method, params)] = peer.writes
        assert method == "send_msg"
        quote, image = params["message"]
        assert quote == {"type": "reply", "data": {"id": "6701"}}
        assert_frame(image, raw, sticker=True)
        observed = [] if fault == "transaction" else ["observed"]
        assert order == (["captured", *observed, "-6001"] if after else ["-6001", *observed])
        assert not failures and catalog.browse("", 0, 10)[0].use_count == 1
        if fault != "none":
            assert "-6001" in caplog.text and "synthetic-private-detail" not in caplog.text
        if fault == "transaction":
            assert inbox.find_platform_message(KEY, "-6001") is None
            assert inbox.committed_message_id() == trigger.id
            with write_transaction(inbox.db_path, operation="test.restore_receipt") as db:
                assert db.execute("SELECT count(*) FROM inbox_sent_media").fetchone()[0] == 0
                db.execute("DROP TRIGGER fail_receipt")
            # Simulate an independent observation. The production sender never retries.
            await qq._save_delivered(
                message,
                trigger.perception.route,
                "-6001",
                params["message"],
                sent_media=(SentMedia(1, "sticker", digest),),
            )
        await qq._save_delivered(
            message,
            trigger.perception.route,
            "-6001",
            params["message"],
            sent_media=(SentMedia(1, "sticker", "0" * 64),),
        )
        sent = inbox.find_platform_message(KEY, "-6001")
        assert sent and order.count("observed") == 1 and order.count("-6001") == 1
        assert_link(inbox, sent, raw, "sticker", position=1)
        assert len(peer.writes) == 1 and catalog.browse("", 0, 10)[0].use_count == 1


@pytest.mark.parametrize("failure", ["reject", "missing", "wrong_bytes", "banned"])
async def test_unconfirmed_or_mismatched_sticker_has_no_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer, failure: str
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, inbox, catalog = replay.core.qq, replay.core.inbox_store, replay.core.emoji_store
        assert qq and inbox and catalog
        digest = register(replay, png("green"))
        if failure == "wrong_bytes":
            monkeypatch.setattr(qq, "_emoji", replace(qq._emoji, read=lambda _: png("red")))
        elif failure == "banned":
            catalog.set_status(digest, is_registered=True, is_banned=True)
        else:
            peer.failure = failure
        await ask(replay, 6801)
        trigger = inbox.find_platform_message(KEY, "6801")
        assert trigger
        accepted: list[str] = []
        failures: list[str] = []
        qq.show(
            replace(
                addressed(trigger, digest=digest),
                confirm_platform_delivery=accepted.append,
                report_delivery_failure=failures.append,
            )
        )
        await settle(replay)
        assert len(peer.writes) == int(failure in {"reject", "missing"})
        assert not accepted and len(failures) == 1
        assert catalog.browse("", 0, 10)[0].use_count == 0
        assert replay.archived.empty()
        [only] = inbox.recent_non_notice(KEY, VisibilityScope.GROUP, 10)
        assert (only.id, only.direction) == (trigger.id, "incoming")
        assert only.perception.content == trigger.perception.content
        assert not inbox.sent_media_for([only])


async def test_changed_origin_while_awaiting_receipt_cannot_bind_another_sender(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, inbox = replay.core.qq, replay.core.inbox_store
        assert qq and inbox
        peer.media["source"] = png("blue")
        await notify(replay, 6901, SENDER, [{"type": "image", "data": {"file": "source"}}])
        source = inbox.find_platform_message(KEY, "6901")
        assert source
        peer.hold = asyncio.Event()
        action = QQChatAction("resend_image", target_id="6901")
        send = asyncio.create_task(
            qq.send_native_action(replace(addressed(source), qq_action=action))
        )
        try:
            await asyncio.wait_for(peer.seen.wait(), 2)
            with write_transaction(inbox.db_path, operation="test.changed_origin") as db:
                db.execute("UPDATE inbox_messages SET sender_id='9999' WHERE id=?", (source.id,))
        finally:
            peer.hold.set()
        assert await send == "-6001"
        assert len(peer.writes) == 1 and replay.archived.empty()
        assert inbox.find_platform_message(KEY, "-6001") is None


async def test_non_image_sends_do_not_manufacture_media(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, peer: ActionPeer
) -> None:
    async with open_replay(tmp_path, monkeypatch, ManualClock(START)) as replay:
        qq, inbox = replay.core.qq, replay.core.inbox_store
        assert qq and inbox
        await replay.receive(event(7101, SENDER, "正文", group=GROUP))
        source = inbox.find_platform_message(KEY, "7101")
        assert source
        folder = replay.core.paths.chat_assets_dir / KEY.account_id / KEY.kind / KEY.recipient_id
        folder.mkdir(parents=True)
        (folder / "讲义.txt").write_text("合成资料", encoding="utf-8")
        peer.roles[str(ACCOUNT)] = "owner"
        monkeypatch.setattr(qq, "moderation", lambda _: "mute")
        await qq.desktop.send_text(KEY, "[表情]", None, None, lambda: None)
        for action in (
            QQChatAction("face", emoji_id="14"),
            QQChatAction("plus_one", target_id="7101"),
            QQChatAction("poke", target_id=str(SENDER)),
            QQChatAction("react", target_id="7101", emoji_id="76"),
            QQChatAction("send_asset", target_id="讲义.txt"),
            QQChatAction("group_ban", target_id=str(SENDER), duration_seconds=20),
        ):
            await qq.send_native_action(
                replace(
                    addressed(source),
                    qq_action=action,
                    content="正文" if action.kind == "plus_one" else "",
                )
            )
        assert [method for method, _ in peer.writes] == [
            "send_msg",
            "send_msg",
            "send_msg",
            "send_poke",
            "set_msg_emoji_like",
            "upload_group_file",
            "set_group_ban",
        ]
        rows = inbox.recent_non_notice(KEY, VisibilityScope.GROUP, 10)
        assert len(rows) == 4 and not inbox.sent_media_for(rows)
        assert [row.perception.components[0].kind for row in rows] == [
            "text",
            "face",
            "text",
            "text",
        ]
