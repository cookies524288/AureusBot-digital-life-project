"""使用假时钟验证补发表情策略的确定性门槛。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from aureus.heartbeat.emoji_followups import FollowupContext, FollowupPolicy
from aureus.heartbeat.inbox_store import ConversationKey

NOW = datetime(2026, 11, 28, tzinfo=UTC)
CONVERSATION = ConversationKey("qq", "bot", "group", "123")
POLICY = FollowupPolicy(True, 0.2, 4, 180, 90, 15)


def context(**changes: object) -> FollowupContext:
    return replace(
        FollowupContext(
            conversation=CONVERSATION,
            text_segments=1,
            meant_emoji=False,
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


def test_followup_policy_rejects_disabled_zero_probability_and_empty_text() -> None:
    assert not FollowupPolicy(False, 0.2, 4, 180, 90, 15).consider(context())
    assert not FollowupPolicy(True, 0, 4, 180, 90, 15).consider(context())
    assert not POLICY.consider(context(text_segments=0))


def test_followup_policy_rejects_planned_or_recent_emoji() -> None:
    assert not POLICY.consider(context(meant_emoji=True))
    assert not POLICY.consider(context(had_emoji=True))
    assert not POLICY.consider(context(last_emoji_at=NOW - timedelta(seconds=179)))
    assert POLICY.consider(context(last_emoji_at=NOW - timedelta(seconds=180)))


def test_followup_policy_requires_quiet_and_open_round() -> None:
    assert not POLICY.consider(context(last_outbound_at=NOW - timedelta(seconds=3)))
    assert not POLICY.consider(context(round_deadline=NOW))
