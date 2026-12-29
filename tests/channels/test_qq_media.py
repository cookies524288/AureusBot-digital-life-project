"""以模拟 SnowLuma 验证附件持久化、读取和识别。"""

import asyncio
import json
from base64 import b64encode
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from websockets.asyncio.server import ServerConnection, serve

from aureus.channels.onebot import decode_message, read_message_segments
from aureus.channels.qq import QQChannel, QQHeartbeatCallbacks
from aureus.common import ManualClock, QQConfig
from aureus.common.inbox_sent_media_schema import SENT_MEDIA_OBJECTS
from aureus.common.sqlite import open_connection
from aureus.heartbeat import MediaReference, MessageRoute
from aureus.heartbeat.image_description_worker import ImageDescriptionWorker
from aureus.heartbeat.inbox_media import DeferredImage, InboxMedia, describe_ordinary_image
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxMessage, InboxStore
from aureus.memory import EmojiStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import CallRejectedError
from aureus.timeline import ActorType, TimelineRecord
from tests.channels.test_qq_inbox import Receiver
from tests.channels.test_qq_runtime import ACCOUNT, GROUP, event

SPEECH = b"ID3fake-audio"


def segment(kind: str, file_id: str) -> dict[str, Any]:
    return {"type": kind, "data": {"file": file_id, "url": "http://example.invalid/bad"}}


@pytest.mark.asyncio
async def test_qq_collects_marked_emoji_and_preserves_moderation(tmp_path: Path) -> None:
    now = datetime(2026, 11, 23, tzinfo=UTC)
    clock = ManualClock(now)
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    inbox = InboxStore(tmp_path / "inbox.db", clock)
    source = decode_message(
        event(
            50,
            2100,
            "",
            message=[
                {"type": "image", "data": {"file": "one.png", "sub_type": 1}},
                {"type": "image", "data": {"file": "two.png", "sub_type": 4, "summary": "[图片]"}},
            ],
        ),
        str(ACCOUNT),
    )
    assert source is not None
    persisted = inbox.add(source)
    assert persisted is not None
    [message] = inbox.list_unread(persisted.conversation)
    assert message.perception.attachments == (
        MediaReference("image", "one.png", True),
        MediaReference("image", "two.png"),
    )

    async def read(_source: object, attachment: MediaReference) -> tuple[bytes, str]:
        image = BytesIO()
        Image.new("RGB", (1, 1), "red" if attachment.is_emoji else "blue").save(image, "PNG")
        return image.getvalue(), "image/png"

    rejected = True
    prompts = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        prompts.append(request.prompt)
        if rejected:
            raise CallRejectedError(request.organ_id, "测试拒绝")
        return OrganResponse(
            request.organ_id,
            '{"emotion_tags":["高兴"],"content_tags":["打招呼"]}',
        )

    flow = InboxMedia(recognize, store)
    flow.read = read
    flow.available = frozenset({"vlm"})
    record = TimelineRecord(
        id=1,
        timestamp=now,
        actor_type=ActorType.PERSON,
        event_type="message",
        content=source.content,
        visibility=source.visibility,
    )

    async def recognize_in_background() -> InboxImageNote | None:
        deferred: list[DeferredImage] = []
        initial = len(prompts)
        [current] = await flow.enrich(
            [record], [message.perception], ModelPreference.PREFERRED, deferred=deferred
        )
        assert current == record and len(prompts) == initial
        if not deferred:
            return None
        [recognition] = deferred
        return await recognition.recognize()

    assert await recognize_in_background() is None
    [prompt] = prompts
    assert prompt.startswith("输入类型：STATIC\n")
    [entry] = store.browse("", 0, 10)
    assert entry.collection_count == 1 and not entry.is_registered

    rejected = False
    recognized = await recognize_in_background()
    [entry] = store.browse("", 0, 10, "known")
    assert not store.candidates() and entry.review == "unreviewed"
    assert entry.description == "高兴，打招呼" and entry.collection_count == 2
    assert entry.tags == ("高兴", "打招呼")
    assert entry.grouped_tags.emotion == ("高兴",)
    assert entry.grouped_tags.content == ("打招呼",)
    assert entry.digest is not None
    assert recognized == InboxImageNote("emoji_catalog", entry.digest, exact_emoji=True)
    store.set_status(entry.digest, is_registered=False, is_banned=True)
    assert await recognize_in_background() is None
    assert not store.candidates()
    [entry] = store.browse("", 0, 10)
    assert entry.collection_count == 3 and entry.is_banned and not entry.is_registered
    assert len(prompts) == 2 and all(prompt.startswith("输入类型：STATIC\n") for prompt in prompts)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["active", "vlm_off", "banned", "removed"])
async def test_qq_legacy_emoji_uses_only_this_incoming_image(tmp_path: Path, state: str) -> None:
    now = datetime(2026, 11, 23, tzinfo=UTC)
    clock = ManualClock(now)
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    with BytesIO() as buffer:
        Image.new("RGB", (4, 4), "red").save(buffer, "PNG")
        image = buffer.getvalue()
    private_description = "另一会话中的私人说明"
    entry = store.collect(image, description=private_description, register=True)
    assert entry.digest is not None and entry.is_registered and not entry.tags
    store.record_use(entry.digest)
    if state == "banned":
        store.set_status(entry.digest, is_registered=True, is_banned=True)
    if state == "removed":
        assert store.set_removed([entry.entry_key], True)
    [before] = store.browse_page("", 0, 10, removed=state == "removed")[0]

    inbox = InboxStore(tmp_path / "inbox.db", clock)
    incoming = decode_message(
        event(
            51,
            2100,
            "",
            group=GROUP,
            message=[{"type": "image", "data": {"file": "legacy.png", "sub_type": 1}}],
        ),
        str(ACCOUNT),
    )
    assert incoming is not None
    saved = inbox.add(incoming)
    assert saved is not None
    [message] = inbox.list_unread(saved.conversation)
    source = message.perception

    async def read(received: object, attachment: MediaReference) -> tuple[bytes, str]:
        assert received is source and attachment == MediaReference("image", "legacy.png", True)
        return image, "image/png"

    calls: list[OrganRequest] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        calls.append(request)
        assert private_description not in request.prompt
        assert request.organ_id == "vlm" and request.prompt.startswith("输入类型：STATIC\n")
        assert request.context == {"task": "emoji_grouped_tags"}
        assert request.media_bytes == image and request.media_type == "image/png"
        return OrganResponse(
            request.organ_id,
            '{"emotion_tags":["惊讶"],"content_tags":["庆祝"]}',
        )

    flow = InboxMedia(recognize, store)
    flow.read = read
    if state != "vlm_off":
        flow.available = frozenset({"vlm"})
    record = TimelineRecord(
        id=1,
        timestamp=now,
        actor_type=ActorType.PERSON,
        event_type="message",
        content=source.content,
        visibility=source.visibility,
    )
    deferred: list[DeferredImage] = []
    [current] = await flow.enrich([record], [source], ModelPreference.PREFERRED, deferred=deferred)
    assert current == record and calls == []
    if state == "active":
        [recognition] = deferred
        assert await recognition.recognize() == InboxImageNote("vlm", "惊讶，庆祝")
    else:
        assert deferred == []
    assert len(calls) == int(state == "active")
    [after] = store.browse_page("", 0, 10, removed=state == "removed")[0]
    assert after == replace(before, collection_count=before.collection_count + 1)
    assert store.read_media(entry.digest) == image


@pytest.mark.asyncio
@pytest.mark.parametrize("format_name", ["GIF", "PNG"])
async def test_invalid_emoji_recognition_keeps_original_unregistered(
    tmp_path: Path, format_name: str
) -> None:
    now = datetime(2026, 11, 23, tzinfo=UTC)
    clock = ManualClock(now)
    store = EmojiStore(tmp_path / "emoji.db", tmp_path, clock)
    store.open()
    with BytesIO() as buffer:
        Image.new("RGB", (4, 4), "red").save(buffer, format_name)
        original = buffer.getvalue()
    if format_name == "GIF":
        original = original[:-1]
    source = decode_message(
        event(
            50,
            2100,
            "",
            message=[{"type": "image", "data": {"file": "broken", "sub_type": 1}}],
        ),
        str(ACCOUNT),
    )
    assert source is not None

    async def read(_source: object, _attachment: MediaReference) -> tuple[bytes, str]:
        return original, f"image/{format_name.lower()}"

    calls: list[str] = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        calls.append(request.prompt)
        return OrganResponse(request.organ_id, '标签：["惊讶"]')

    flow = InboxMedia(recognize, store)
    flow.read = read
    flow.available = frozenset({"vlm"})
    record = TimelineRecord(
        id=1,
        timestamp=now,
        actor_type=ActorType.PERSON,
        event_type="message",
        content=source.content,
        visibility=source.visibility,
    )
    deferred: list[DeferredImage] = []
    assert await flow.enrich([record], [source], ModelPreference.PREFERRED, deferred=deferred) == [
        record
    ]
    assert not calls
    [recognition] = deferred
    assert await recognition.recognize() is None
    assert len(calls) == int(format_name == "PNG")
    assert not store.candidates()
    [entry] = store.browse("", 0, 10, "unregistered")
    assert entry.digest is not None and store.read_media(entry.digest) == original
    assert entry.collection_count == 1 and not entry.description and not entry.tags


def test_qq_image_cache_name_is_a_bounded_basename_for_images_only() -> None:
    accepted = ["图片 1（副本）.JPG", "Screen Shot (1).png", "图" * 252 + ".png"]
    rejected = [
        "图" * 253 + ".png",
        "../截图.png",
        r"C:\截图.png",
        "file:///截图.png",
        "https://example.invalid/截图.png",
        "图\x00片.png",
        "图片\n1.png",
        "截图.exe",
    ]
    segments = [
        *(segment("image", name) for name in accepted + rejected),
        *(segment(kind, accepted[0]) for kind in ("file", "video", "record")),
    ]
    _, _, _, attachments, _ = read_message_segments(segments, str(ACCOUNT))
    assert attachments == tuple(MediaReference("image", name) for name in accepted)


@pytest.mark.asyncio
@pytest.mark.qq_integration
@pytest.mark.parametrize(
    "failure", ["header", "index", "size", "total_bytes", "total_chunks", "empty", "overflow"]
)
async def test_qq_reads_saved_media_on_demand(
    tmp_path: Path, failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with BytesIO() as buffer:
        Image.new("RGB", (4, 4), "blue").save(buffer, "PNG")
        image = buffer.getvalue()
    if failure == "overflow":
        monkeypatch.setattr("aureus.channels.onebot_transport._IMAGE_LIMIT", len(image))
    image_name = "截图 2026-12-21 (1).png"
    requests: list[dict[str, Any]] = []
    connected: asyncio.Queue[ServerConnection] = asyncio.Queue()
    received: asyncio.Queue[InboxMessage] = asyncio.Queue()

    async def handle(remote: ServerConnection) -> None:
        async for frame in remote:
            request = json.loads(frame)
            action = request["action"]
            envelope = {"status": "ok", "retcode": 0, "echo": request["echo"]}
            if action == "get_login_info":
                await remote.send(json.dumps({**envelope, "data": {"user_id": ACCOUNT}}))
                connected.put_nowait(remote)
                continue
            if action == "get_group_info":
                await remote.send(
                    json.dumps(
                        {
                            **envelope,
                            "data": {
                                "group_id": GROUP,
                                "group_name": "测试群",
                            },
                        }
                    )
                )
                continue
            requests.append(request)
            if action == "get_record":
                encoded = b64encode(SPEECH).decode()
                await remote.send(json.dumps({**envelope, "data": {"base64": encoded}}))
                continue
            assert action == "download_file_image_stream"
            broken = request["params"]["file_id"] == "broken.png"
            payload = image + b"!" if broken and failure == "overflow" else image
            parts = (payload[:9], payload[9:])
            packets = [
                {"type": "stream", "data_type": "file_info", "file_size": len(image)},
                *[
                    {
                        "type": "stream",
                        "data_type": "file_chunk",
                        "index": index,
                        "data": b64encode(data).decode(),
                        "size": len(data),
                    }
                    for index, data in enumerate(parts)
                ],
                {
                    "type": "response",
                    "data_type": "file_complete",
                    "total_bytes": len(payload),
                    "total_chunks": len(parts),
                },
            ]
            if failure not in ("header", "index"):
                # SnowLuma reports zero before reading a source of unknown length.
                packets[0]["file_size"] = 0
            if broken:
                if failure == "header":
                    packets[0]["file_size"] = len(image) + 1
                elif failure == "index":
                    packets[1]["index"] = 5
                elif failure == "size":
                    packets[1]["size"] = 1
                elif failure == "empty":
                    packets = [packets[0], {**packets[-1], "total_bytes": 0, "total_chunks": 0}]
                elif failure in ("total_bytes", "total_chunks"):
                    packets[-1][failure] = 1
            for packet in packets:
                await remote.send(
                    json.dumps({**envelope, "stream": "stream-action", "data": packet})
                )

    now = datetime(2026, 11, 23, tzinfo=UTC)
    clock = ManualClock(now)
    path = tmp_path / "inbox.db"
    store = InboxStore(path, clock)
    sent_to_organs = []

    async def recognize(request: OrganRequest) -> OrganResponse:
        sent_to_organs.append((request.organ_id, request.media_bytes, request.media_type))
        if request.organ_id == "vlm":
            assert request.prompt.startswith("请用中文详细描述这张图片的内容。")
            assert request.prompt.endswith("最多100字，请注意不要分点，就输出一段文本")
        else:
            assert request.prompt == ""
        text = {"vlm": "图片里的字", "voice": "语音里的话"}[request.organ_id]
        return OrganResponse(request.organ_id, text)

    async def describe(_source: object, _attachment: MediaReference, data: bytes, mime: str) -> str:
        return await describe_ordinary_image(recognize, data, mime)

    async with asyncio.timeout(5), serve(handle, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        config = QQConfig(enabled=True, account_id=str(ACCOUNT), endpoint=f"ws://127.0.0.1:{port}")
        async with QQChannel(
            config,
            None,
            Receiver(),
            lambda _account: False,
            inbox_store=store,
            callbacks=QQHeartbeatCallbacks(on_inbox_message=received.put_nowait),
        ) as channel:
            remote = await connected.get()
            await remote.send(
                json.dumps(
                    event(
                        45,
                        2100,
                        "",
                        group=GROUP,
                        message=[segment("image", image_name)],
                    )
                )
            )
            await remote.send(
                json.dumps(
                    event(
                        46,
                        2100,
                        "",
                        group=GROUP,
                        message=[
                            {"type": "text", "data": {"text": "原文"}},
                            segment("image", "broken.png"),
                            segment("image", "http://example.invalid/bad"),
                            segment("record", "voice.amr"),
                        ],
                    )
                )
            )
            pure, mixed = await received.get(), await received.get()
            assert requests == []
            reopened = InboxStore(path, clock)
            sources = [item.perception for item in reopened.list_unread(pure.conversation)]
            assert sources[0].route == MessageRoute(str(ACCOUNT), "group", str(GROUP), "45")
            assert sources[0].content == "[图片]"
            assert sources[0].attachments == (MediaReference("image", image_name),)
            assert sources[1] == mixed.perception
            assert sources[1].attachments == (
                MediaReference("image", "broken.png"),
                MediaReference("record", "voice.amr"),
            )
            records = [
                TimelineRecord(
                    id=index,
                    timestamp=now,
                    actor_type=ActorType.PERSON,
                    event_type="message",
                    content=source.content,
                    visibility=source.visibility,
                    metadata={"inbox_message_id": original.id},
                )
                for index, (source, original) in enumerate(
                    zip(sources, (pure, mixed), strict=True), 1
                )
            ]
            flow = InboxMedia(recognize, inbox_store=reopened)
            flow.read = channel.read_inbox_attachment
            flow.available = frozenset({"vlm", "voice"})
            enriched = await flow.enrich(records, sources, ModelPreference.PREFERRED)
            assert [request["params"]["file_id"] for request in requests] == ["voice.amr"]
            pending = reopened.get_visible_image(pure.conversation, pure.id, 0)
            assert pending is not None and pending[2] is None

            worker = ImageDescriptionWorker(
                reopened, channel.read_inbox_attachment, describe=describe
            )
            worker.start(pure.conversation, pure.perception.visibility, 1, (), records, sources)
            await worker.wait()
            ordinary = reopened.get_visible_image(pure.conversation, pure.id, 0)
            missing = reopened.get_visible_image(mixed.conversation, mixed.id, 0)
            assert ordinary == (*pending[:2], InboxImageNote("vlm_direct", "图片里的字"))
            assert missing is not None and missing[2] is None
    assert [record.content for record in enriched] == [
        "[图片]",
        "原文\n[语音转写] 语音里的话",
    ]
    assert [record.content for record in records] == ["[图片]", "原文"]
    assert sent_to_organs == [("voice", SPEECH, "audio/mpeg"), ("vlm", image, "image/png")]
    assert [request["params"]["file_id"] for request in requests] == [
        "voice.amr",
        "broken.png",
        image_name,
    ]
    assert requests[0]["params"] == {"file_id": "voice.amr", "out_format": "mp3"}


def test_previous_inbox_schema_keeps_text_messages(tmp_path: Path) -> None:
    path = tmp_path / "inbox.db"
    clock = ManualClock(datetime(2026, 11, 23, tzinfo=UTC))
    store = InboxStore(path, clock)
    perception = decode_message(event(99, 2100, "旧正文", group=GROUP), str(ACCOUNT))
    assert perception is not None
    assert store.add(perception) is not None
    with closing(open_connection(path)) as connection, connection:
        for kind, name in reversed(SENT_MEDIA_OBJECTS):
            connection.execute(f"DROP {kind} {name}")
        connection.execute("DROP TRIGGER inbox_image_notes_changed")
        connection.execute("DROP TRIGGER inbox_media_changed")
        connection.execute("ALTER TABLE inbox_messages DROP COLUMN image_notes")
        connection.execute("ALTER TABLE inbox_messages DROP COLUMN attachments")
    conversation = ConversationKey.from_perception(perception)
    [entry] = InboxStore(path, clock).list_unread(conversation)
    assert entry.perception == perception
