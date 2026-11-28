"""用合成附件和假器官验证收件箱图片说明的生成与保存。"""

from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from aureus.common import ManualClock
from aureus.common.sqlite import open_connection
from aureus.heartbeat.context import _dialogue_line, prompt_speakers
from aureus.heartbeat.inbox_media import InboxMedia
from aureus.heartbeat.inbox_store import ConversationKey, InboxImageNote, InboxStore
from aureus.heartbeat.language_runner import trimmed_learning_sample
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.memory.emoji import EmojiStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope

NOW = datetime(2026, 11, 28, tzinfo=UTC)
ROUTE = MessageRoute("1", "group", "2", "platform-image")


def _source(*, emoji: bool = False) -> Perception:
    return Perception(
        "qq",
        "sender",
        "请看图",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=ROUTE,
        attachments=(MediaReference("image", "image.png", emoji),),
    )


def _record(identifier: int) -> TimelineRecord:
    return TimelineRecord(
        id=1,
        timestamp=NOW,
        actor_type=ActorType.PERSON,
        event_type="message",
        content="请看图",
        visibility=VisibilityScope.GROUP,
        metadata={"inbox_message_id": identifier},
    )


@pytest.mark.asyncio
async def test_robot_mark_filters_learning_and_collection_until_removed(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    path = tmp_path / "test.db"
    people = PeopleDirectory(path, clock)
    people.open()
    try:
        sender = people.meet("qq", "sender")
        store = EmojiStore(path, tmp_path / "memory", clock)
        store.open()
        source = _source(emoji=True)
        record = _record(1).model_copy(
            update={
                "actor_id": "sender",
                "metadata": {
                    "channel": "qq",
                    "account_id": "1",
                    "message_type": "group",
                    "recipient_id": "2",
                    "inbox_message_id": 1,
                    "source_message_id": "platform-image",
                },
            }
        )
        buffer = BytesIO()
        Image.new("RGB", (4, 4), "blue").save(buffer, format="PNG")

        async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
            return buffer.getvalue(), "image/png"

        async def no_model(_request: OrganRequest) -> OrganResponse:
            pytest.fail("没有启用器官")

        flow = InboxMedia(no_model, store, robot_sender=people.is_robot_account)
        flow.read = read
        assert people.mark_robot(sender.id, by="planner", verified=False, reason="自称机器人")
        for marked in (True, False):
            if not marked:
                assert people.unmark_robot(sender.id, by="planner")
            [prompt] = prompt_speakers([record], people.is_robot_account)
            rendered = _dialogue_line(prompt, "主人", None)
            assert rendered.count("该用户为机器人，无需回复该消息") == int(marked)
            assert (trimmed_learning_sample(record, people.is_robot_account) is None) == marked
            await flow.enrich([record], [source], ModelPreference.PREFERRED)
            assert len(store.browse("", 0, 10)) == int(not marked)
            assert record.content == "请看图" and "robot_sender" not in record.metadata
    finally:
        people.close()


@pytest.mark.asyncio
async def test_ordinary_image_description_is_sent_with_bytes_and_saved(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("vlm", "一张合成的蓝色图片")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return b"synthetic-image", "image/png"

    flow = InboxMedia(call, inbox_store=store)
    flow.read = read
    flow.available = frozenset({"vlm"})
    [enriched] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)

    assert enriched.content.endswith("[图片识别] 一张合成的蓝色图片")
    assert len(requests) == 1
    assert requests[0].media_bytes == b"synthetic-image"
    assert requests[0].media_type == "image/png"
    saved = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert saved is not None and saved[2] == InboxImageNote("vlm", "一张合成的蓝色图片")


@pytest.mark.asyncio
async def test_unavailable_or_empty_vlm_does_not_write_a_note(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None
    calls = 0

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse("vlm", "")

    async def read(_source: Perception, _attachment: MediaReference) -> tuple[bytes, str]:
        return b"synthetic-image", "image/png"

    flow = InboxMedia(call, inbox_store=store)
    flow.read = read
    [unchanged] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)
    assert calls == 0 and unchanged.content == "请看图"
    flow.available = frozenset({"vlm"})
    [empty] = await flow.enrich([_record(message.id)], [source], ModelPreference.PREFERRED)
    assert calls == 1 and empty.content == "请看图"
    saved = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert saved is not None and saved[2] is None


def test_save_image_note_reports_mismatch_and_bad_note_json_is_missing(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    store = InboxStore(tmp_path / "inbox.db", clock)
    source = _source()
    message = store.add(source)
    assert message is not None
    assert not store.save_image_note(message.id, source, 0, InboxImageNote("document", "错误来源"))
    assert store.save_image_note(message.id, source, 0, InboxImageNote("vlm", "描述"))
    with closing(open_connection(tmp_path / "inbox.db")) as connection, connection:
        connection.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?", ("{", message.id)
        )
    corrupted = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert corrupted is not None and corrupted[2] is None
    with closing(open_connection(tmp_path / "inbox.db")) as connection, connection:
        connection.execute(
            "UPDATE inbox_messages SET image_notes = ? WHERE id = ?", ("[]", message.id)
        )
    malformed = store.get_visible_image(ConversationKey("qq", "1", "group", "2"), message.id, 0)
    assert malformed is not None and malformed[2] is None
