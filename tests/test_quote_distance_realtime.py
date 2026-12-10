"""D360：冻结回复材料后，收件箱的新消息与时钟仍影响首段引用。"""

from datetime import timedelta

import pytest

from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.delivery_options import ReplyDeliveryOptions
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.planning import Plan
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from tests.test_inbox_native_viewport import message
from tests.test_inbox_native_viewport import room as room


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected", [("auto", True), ("never", False), ("always", True)])
async def test_first_text_rechecks_distance_after_before_text_emoji(room, mode, expected):
    heart, store, _, _, _ = room
    sent = []

    def sink(part):
        sent.append(part)
        if part.emoji_digest:
            for i in range(1, 9):
                assert store.add(message(i))

    heart.detach_channel("qq")
    heart.attach_channel("qq", sink, can_quote=lambda _: True)
    source = store.add(message(0))
    assert source
    record = inbox_message_to_record(source)
    job = await heart._reply_job((_Heard(source.perception, record, False),))
    plan = Plan(True, "回应", None, "", quote_mode=mode)
    first = heart._conversation.delivery.quote_decision(job, plan)
    assert first is (mode == "always")
    heart._deliver_reply(
        source.perception,
        record,
        ["文字"],
        options=ReplyDeliveryOptions(
            quote_source=first,
            quote_mode=mode,
            inbox_message_id=source.id,
            emoji=EmojiReplyPart("fake", before_text=True),
        ),
    )
    assert [(part.reply_segment, part.quote_source) for part in sent] == [
        (None, False),
        (1, expected),
    ]
    assert heart._conversation.delivery.quote_decision(job, plan) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize("use_source_timestamp", [False, True])
async def test_auto_quote_uses_original_age(room, use_source_timestamp):
    heart, store, clock, _, _ = room
    heart.detach_channel("qq")
    heart.attach_channel("qq", lambda _: None, can_quote=lambda _: True)
    previous = clock.now() - timedelta(seconds=120)
    source = store.add(message(1, int(previous.timestamp()) if use_source_timestamp else None))
    assert source
    if not use_source_timestamp:
        clock.advance(timedelta(seconds=120))
    record = inbox_message_to_record(source)
    job = await heart._reply_job((_Heard(source.perception, record, False),))
    assert heart._conversation.delivery.quote_decision(job, Plan(True, "回应", None, ""))
