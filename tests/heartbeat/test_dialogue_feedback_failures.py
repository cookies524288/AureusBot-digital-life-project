"""Exercise the heartbeat's deferred sticker receipts and per-record settlement."""

import asyncio
import sqlite3
from datetime import timedelta

import pytest

from aureus.common import HormonesConfig
from aureus.common.sqlite import write_transaction
from aureus.feedback import Outcome
from aureus.feedback.store import STICKER_FOLLOWUP
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.events import EVENT_HORMONE_TRIGGERED, EVENT_MESSAGE, EVENT_REPLY_DELIVERED
from aureus.heartbeat.feedback_hormones import FeedbackHormones
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.reply_outbox import EmojiReplyPart
from aureus.hormones import HormoneKind, Hormones
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_agenda_flow import Env
from tests.heartbeat.test_agenda_flow import env as env
from tests.heartbeat.test_judging_flow import CHANNEL, Rig

pytestmark = pytest.mark.asyncio


def confirm_sticker(rig: Rig) -> None:
    target = Perception(
        "qq",
        "private-peer",
        "private-content",
        VisibilityScope.PRIVATE,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "private", "private-peer", "123"),
    )
    record = rig.timeline.append(
        EVENT_MESSAGE, "", ActorType.ME, metadata={"channel": "qq", "nontext_reply": True}
    )
    assert rig.heartbeat._send_reply_part(
        target, EmojiReplyPart("a" * 64), record, quote_source=False, segment=None, can_deliver=None
    )
    sent = rig.sent[-1]
    assert sent.confirm_platform_delivery is not None
    sent.confirm_platform_delivery(str(record.id))


async def test_sticker_insert_failure_keeps_delivery_and_next_exchange(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    rig, _, feedback = env.build([])
    rig.heartbeat.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    with write_transaction(env.tmp_path / "aureus.db", operation="test.feedback_insert") as db:
        db.execute("""
            CREATE TRIGGER reject_insert BEFORE INSERT ON feedback_records
            BEGIN SELECT RAISE(ABORT, 'synthetic INSERT failure'); END
        """)
    confirm_sticker(rig)
    assert not rig.records(EVENT_REPLY_DELIVERED)
    await rig.heartbeat.beat()
    assert len(rig.records(EVENT_REPLY_DELIVERED)) == 1
    [anchor] = rig.records("dialogue_feedback_delivered")
    assert feedback.find_by_source(STICKER_FOLLOWUP, anchor.id) is None
    assert "synthetic INSERT failure" in caplog.text and STICKER_FOLLOWUP in caplog.text
    assert "private-peer" not in caplog.text and "private-content" not in caplog.text
    await rig.exchange("Next message")
    assert rig.sent[-1].channel == CHANNEL and rig.sent[-1].content == "好的。"
    assert not feedback.pending_dialogue() and not rig.records(EVENT_HORMONE_TRIGGERED)


async def test_sticker_update_failure_preserves_other_hormone_inputs_once(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    rig, _, feedback = env.build([])
    rig.heartbeat.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    dialogue = rig.heartbeat._dialogue_feedback
    assert dialogue is not None
    hormones = Hormones(HormonesConfig(enabled=True, surprise_gap=0.9))
    dialogue._feedback_hormones = FeedbackHormones(hormones, None, rig.timeline, env.clock)
    for _ in range(3):
        confirm_sticker(rig)
    await rig.heartbeat.beat()
    first, blocked, last = feedback.pending_dialogue()
    with write_transaction(env.tmp_path / "aureus.db", operation="test.feedback_update") as db:
        db.execute(f"""
            CREATE TRIGGER reject_update BEFORE UPDATE ON feedback_records
            WHEN OLD.id = {blocked.id}
            BEGIN SELECT RAISE(ABORT, 'synthetic UPDATE failure'); END
        """)
    window = feedback.dialogue_window_seconds
    assert window is not None
    env.clock.advance(timedelta(seconds=window))
    await rig.heartbeat.beat()
    assert "synthetic UPDATE failure" in caplog.text and STICKER_FOLLOWUP in caplog.text
    assert "private-peer" not in caplog.text and "private-content" not in caplog.text
    assert feedback.pending_dialogue() == [blocked]
    for item in (first, last):
        result = feedback.get(item.id)
        assert result is not None and result.outcome is Outcome.FAILURE
    assert hormones.level(HormoneKind.HURT, env.clock.now()) > 0
    await rig.exchange("Next message")
    assert rig.sent[-1].channel == CHANNEL and rig.sent[-1].content == "好的。"
    assert feedback.pending_dialogue() == [blocked]
    triggers = rig.records(EVENT_HORMONE_TRIGGERED)
    assert [event.metadata["feedback_id"] for event in triggers] == [first.id, last.id]


async def test_sticker_anchor_timeline_failure_propagates(env: Env) -> None:
    rig, _, feedback = env.build([])
    rig.heartbeat.attach_channel("qq", rig.sent.append, confirms_delivery=True)
    with write_transaction(env.tmp_path / "aureus.db", operation="test.anchor") as db:
        db.execute("""
            CREATE TRIGGER reject_anchor BEFORE INSERT ON timeline
            WHEN NEW.event_type = 'dialogue_feedback_delivered'
            BEGIN SELECT RAISE(ABORT, 'critical anchor failure'); END
        """)
    confirm_sticker(rig)
    with pytest.raises(sqlite3.IntegrityError, match="critical anchor failure"):
        await rig.heartbeat.beat()
    assert not feedback.pending_dialogue()


async def test_sticker_feedback_cancellation_propagates(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, _, feedback = env.build([])
    rig.heartbeat.attach_channel("qq", rig.sent.append, confirms_delivery=True)

    def cancel(*args: object) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(feedback, "record_expectation", cancel)
    confirm_sticker(rig)
    with pytest.raises(asyncio.CancelledError):
        await rig.heartbeat.beat()
    assert not feedback.pending_dialogue()
