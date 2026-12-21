"""D156：同一可见窗口的普通消息距离与引用决策，不接通道。"""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from aureus.common import HeartbeatConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.quote_distance import (
    QuoteDistance,
    QuoteMode,
    measure_quote_distance,
    should_quote,
)

_NOW = datetime(2026, 1, 1, tzinfo=UTC)
_GROUP = ConversationKey("qq", "bot", "group", "room")


@pytest.mark.parametrize(
    "field,value",
    [
        ("quote_auto_enabled", 1),
        ("quote_distance_threshold", 0),
        ("quote_distance_threshold", 101),
        ("quote_distance_threshold", True),
        ("quote_max_age_seconds", -1),
        ("quote_max_age_seconds", 86401),
    ],
)
def test_quote_config_rejects_out_of_range_or_non_strict_values(field, value):
    with pytest.raises(ValidationError):
        HeartbeatConfig.model_validate({field: value})


def test_distance_counts_distinct_later_messages_not_global_id_gap() -> None:
    distance = measure_quote_distance(
        12, [51, 2, 12, 89, 12, 51], target_time=_NOW - timedelta(seconds=3.5), now=_NOW
    )
    assert distance == QuoteDistance(2, 3.5, 4)


@pytest.mark.parametrize("target", [1, None])
def test_outside_or_unlocated_target_has_unknown_distance(target: int | None) -> None:
    measured = measure_quote_distance(target, [3, 4], target_time=None, now=_NOW)
    assert measured == QuoteDistance(None, None, 2)
    assert should_quote("auto", measured, can_quote=True, conversation=None)


@pytest.mark.parametrize(
    ("later", "seconds", "expected"),
    [(0, 0, False), (7, 119.9, False), (8, 0, True), (0, 120, True)],
)
def test_auto_threshold_boundaries(later: int, seconds: float, expected: bool) -> None:
    measured = measure_quote_distance(
        1, range(1, later + 2), target_time=_NOW - timedelta(seconds=seconds), now=_NOW
    )
    assert should_quote("auto", measured, can_quote=True, conversation=_GROUP) is expected


def test_zero_age_threshold_disables_age_only() -> None:
    assert not should_quote(
        "auto", QuoteDistance(0, 900, 1), can_quote=True, conversation=_GROUP, max_age=0
    )
    assert should_quote(
        "auto",
        QuoteDistance(1, None, 2),
        can_quote=True,
        conversation=_GROUP,
        threshold=1,
        max_age=0,
    )
    assert should_quote(
        "auto", QuoteDistance(None, None, 0), can_quote=True, conversation=_GROUP, max_age=0
    )


@pytest.mark.parametrize(("newer", "expected"), [(1, False), (2, True), (None, True)])
def test_private_qq_auto_keeps_configured_distance_and_missing_target(
    newer: int | None, expected: bool
) -> None:
    key = ConversationKey("qq", "bot", "private", "person")
    distance = QuoteDistance(newer, 900, 3)
    assert should_quote("auto", distance, can_quote=True, conversation=key, threshold=2) is expected
    other = ConversationKey("web", "bot", "private", "person")
    assert should_quote("auto", distance, can_quote=True, conversation=other, threshold=2)


@pytest.mark.parametrize("mode", ["never", "always", "auto"])
def test_capability_has_final_say(mode: QuoteMode) -> None:
    assert not should_quote(mode, QuoteDistance(None, 400, 5), can_quote=False, conversation=None)


def test_explicit_modes_override_only_automatic_rules() -> None:
    assert not should_quote(
        "auto", QuoteDistance(None, 400, 5), can_quote=True, conversation=None, enabled=False
    )
    assert not should_quote("never", QuoteDistance(20, 400, 25), can_quote=True, conversation=None)
    assert should_quote(
        "always", QuoteDistance(0, 0, 1), can_quote=True, conversation=None, enabled=False
    )
