"""同一会话的每次投递必须各自结算。"""

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.perception import Perception, QQChatAction, TrustLevel
from aureus.heartbeat.reply_outbox import PartReceipt, ReplyOutbox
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
            track_receipts=True,
            on_activity=activity,
            on_receipt=notify,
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
        track_receipts=True,
        on_receipt=receipt,
    )
    outbox.deliver_due()
    outbox.clear()
    assert not outbox.pending
    send.assert_not_called()
    discard.assert_called_once_with(record, None)
    failure.assert_called_once_with()
    receipt.assert_called_once_with(None, False)
