"""同一会话的每次投递必须各自结算。"""

from datetime import UTC, datetime
from unittest.mock import Mock, call

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.perception import Perception, QQChatAction, TrustLevel
from aureus.heartbeat.reply_outbox import PartReceipt, ReplyOutbox, ReplyQuote, ReplyReceipts
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


@pytest.mark.parametrize("accepted", [True, False])
def test_duplicate_receipt_cannot_release_another_delivery(accepted: bool) -> None:
    clock = ManualClock(datetime(2026, 12, 12, tzinfo=UTC))
    target = Perception("web", "user", "你好", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
    send = Mock(return_value=True)
    wake = Mock()
    activity = Mock()
    tail = Mock()
    notify = Mock(return_value=tail)
    outbox = ReplyOutbox(clock, HeartbeatConfig(), send, Mock(), wake)
    for number in (1, 2):
        record = TimelineRecord(
            id=number,
            timestamp=clock.now(),
            actor_type=ActorType.ME,
            event_type="message",
            visibility=VisibilityScope.USER_ONLY,
        )
        outbox.enqueue(
            target,
            record,
            [f"回复{number}"],
            None,
            None,
            receipts=ReplyReceipts(track_receipts=True, on_receipt=notify),
            on_activity=activity,
        )
    first: PartReceipt = send.call_args_list[0].args[6]
    second: PartReceipt = send.call_args_list[1].args[6]
    assert second(1, accepted) is tail
    with pytest.raises(RuntimeError, match=r"回执.*重复"):
        second(1, True)
    assert outbox.has_pending(target)
    assert activity.call_count == int(accepted)
    wake.assert_called_once_with()
    notify.assert_called_once_with(1, accepted)
    assert first(1, True) is tail
    assert not outbox.pending
    with pytest.raises(RuntimeError, match=r"回执.*重复"):
        first(1, False)
    assert wake.call_count == notify.call_count == 2
    assert activity.call_count == 1 + int(accepted)


def test_invalid_mention_fails_once_without_reserving_delivery() -> None:
    clock = ManualClock(datetime(2026, 12, 12, tzinfo=UTC))
    target = Perception("qq", "user", "你好", VisibilityScope.GROUP, TrustLevel.VERIFIED_CONTACT)
    send, discard, failure, receipt = Mock(), Mock(), Mock(), Mock()
    outbox = ReplyOutbox(clock, HeartbeatConfig(), send, discard, Mock())
    record = TimelineRecord(
        id=1,
        timestamp=clock.now(),
        actor_type=ActorType.ME,
        event_type="message",
        visibility=VisibilityScope.GROUP,
        metadata={"qq_action": "at"},
    )
    assert not outbox.enqueue(
        target,
        record,
        (),
        None,
        failure,
        qq_action=QQChatAction("at", "1234"),
        receipts=ReplyReceipts(track_receipts=True, on_receipt=receipt),
    )
    outbox.deliver_due()
    outbox.clear()
    assert not outbox.pending
    send.assert_not_called()
    discard.assert_called_once_with(record, None)
    failure.assert_called_once_with()
    receipt.assert_called_once_with(None, False)


@pytest.mark.parametrize("track, wait", [(True, False), (False, True), (True, True)])
def test_tracking_and_segment_wait_are_independent(track: bool, wait: bool) -> None:
    clock = ManualClock(datetime(2026, 12, 12, tzinfo=UTC))
    target = Perception("qq", "user", "hello", VisibilityScope.GROUP, TrustLevel.VERIFIED_CONTACT)
    send, discard = Mock(return_value=True), Mock()
    notify, platform = Mock(return_value=None), Mock()
    config = HeartbeatConfig(typing_delay_enabled=False, stop_segments_on_failure=True)
    outbox = ReplyOutbox(clock, config, send, discard, Mock())
    record = TimelineRecord(
        id=1,
        timestamp=clock.now(),
        actor_type=ActorType.ME,
        event_type="message",
        visibility=VisibilityScope.GROUP,
    )
    assert outbox.enqueue(
        target,
        record,
        ("first", "second"),
        None,
        None,
        quote=ReplyQuote(requested=True),
        receipts=ReplyReceipts(
            on_receipt=notify,
            on_platform_receipt=platform,
            track_receipts=track,
            await_platform_receipt=wait,
        ),
    )
    assert send.call_count == (1 if wait else 2)
    first = send.call_args_list[0].args
    assert first[1:5] == ("first", record, True, 1)
    first[8](1, "platform-id")
    platform.assert_called_once_with(1, "platform-id")
    outbox.deliver_due()
    assert send.call_count == (1 if wait else 2)
    first[6](1, True)
    outbox.deliver_due()
    assert send.call_count == 2
    second = send.call_args_list[1].args
    assert second[1:5] == ("second", record, False, 2)
    assert outbox.has_pending(target) is track
    second[6](2, False)
    outbox.deliver_due()
    assert not outbox.pending
    assert send.call_count == 2
    assert notify.call_args_list == [call(1, True), call(2, False)]
    discard.assert_not_called()
