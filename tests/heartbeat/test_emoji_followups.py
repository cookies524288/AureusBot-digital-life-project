"""使用假时钟验证补发表情策略的确定性门槛。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from aureus.common import HeartbeatConfig
from aureus.heartbeat.emoji_followups import FollowupContext, FollowupPolicy
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.qq_social import QQSocialReceipts

NOW = datetime(2026, 11, 28, tzinfo=UTC)
CONVERSATION = ConversationKey("qq", "bot", "group", "123")
POLICY = FollowupPolicy(True, 4, 60, 90, 15)


def context(**changes: object) -> FollowupContext:
    return replace(
        FollowupContext(
            conversation=CONVERSATION,
            text_segments=1,
            had_emoji=False,
            last_emoji_at=None,
            last_outbound_at=NOW - timedelta(seconds=4),
            round_deadline=NOW + timedelta(seconds=90),
            now=NOW,
        ),
        **changes,
    )


def test_followup_policy_passes_all_boundaries() -> None:
    assert POLICY.consider(context())


def test_followup_policy_rejects_disabled_and_empty_text() -> None:
    assert not replace(POLICY, enabled=False).consider(context())
    assert not POLICY.consider(context(text_segments=0))


def test_followup_skipped_when_emoji_already_sent() -> None:
    assert not POLICY.consider(context(had_emoji=True))
    assert not POLICY.consider(context(last_emoji_at=NOW - timedelta(seconds=59)))
    assert POLICY.consider(context(last_emoji_at=NOW - timedelta(seconds=60)))


def test_followup_policy_requires_quiet_and_open_round() -> None:
    assert not POLICY.consider(context(last_outbound_at=NOW - timedelta(seconds=3)))
    assert not POLICY.consider(context(round_deadline=NOW))


def test_live_duel_cooldown_extends_shared_followup_receipt() -> None:
    config = HeartbeatConfig(qq_emoji_followup_cooldown_seconds=60)
    receipts = QQSocialReceipts(config)
    receipts.note(CONVERSATION, NOW, emoji=True, action="followup")
    config.__setstate__(HeartbeatConfig(qq_emoji_duel_cooldown_seconds=3600).__getstate__())
    receipts.prune(NOW + timedelta(minutes=30))
    assert receipts.get(CONVERSATION).image_cooldown_at == NOW
    receipts.prune(NOW + timedelta(minutes=61))
    assert receipts.get(CONVERSATION).image_cooldown_at is None
