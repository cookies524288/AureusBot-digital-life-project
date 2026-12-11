"""主动联系的十一道把关、真实原因和退避测试（D76）。"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from aureus.body import EnergyTier
from aureus.common import InitiativeConfig
from aureus.heartbeat.initiative import InitiativeState, daily_limit, decide, next_interval

NOW = datetime(2026, 11, 20, 12, tzinfo=UTC)
CONFIG = InitiativeConfig(enabled=True)


def arguments(**changes: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "now": NOW,
        "config": CONFIG,
        "state": InitiativeState(),
        "due_items": ("提醒开会",),
        "effective_tier": EnergyTier.NORMAL,
        "night": False,
        "halted": False,
        "busy": False,
        "cautious": False,
        "has_channel": True,
    }
    return values | changes


@pytest.mark.parametrize(
    "changes",
    [
        {"config": InitiativeConfig()},
        {"halted": True},
        {"busy": True},
        {"night": True},
        {"effective_tier": EnergyTier.SAVING},
        {"has_channel": False},
        {"state": InitiativeState(unanswered_streak=3)},
        {"state": InitiativeState(pending_since=NOW)},
        {"state": InitiativeState(contacts_today=6)},
        {"state": InitiativeState(last_considered_at=NOW - timedelta(minutes=59))},
        {"due_items": ()},
    ],
)
def test_each_of_the_eleven_gates_blocks(changes: dict[str, Any]) -> None:
    decision = decide(**arguments(**changes))
    assert not decision.allowed
    assert decision.blocked_by
    assert not decision.reasons


def test_first_failed_gate_is_reported() -> None:
    decision = decide(**arguments(config=InitiativeConfig(), halted=True, busy=True))
    assert decision.blocked_by == "主动联系已关闭"


@pytest.mark.parametrize("tier", [None, EnergyTier.NORMAL, EnergyTier.UNLIMITED])
def test_due_item_is_a_real_reason(tier: EnergyTier | None) -> None:
    decision = decide(**arguments(effective_tier=tier))
    assert decision.allowed and not decision.blocked_by
    assert decision.reasons == ("答应的事到期了：提醒开会",)


def test_due_commitment_alone_is_enough() -> None:
    decision = decide(**arguments(due_items=["#3 提醒他开会"]))
    assert decision.allowed
    assert decision.reasons == ("答应的事到期了：#3 提醒他开会",)


def test_all_reasons_are_kept_in_order() -> None:
    decision = decide(
        **arguments(thread_reasons=("约好再聊的电影",), due_items=["#3 开会"])
    )
    assert decision.reasons == ("答应的事到期了：#3 开会", "约好再聊的电影")


@pytest.mark.parametrize(("streak", "hours"), [(0, 1), (1, 2), (2, 4), (1000000, 48)])
def test_intervals_double_and_cap(streak: int, hours: int) -> None:
    assert next_interval(streak, CONFIG) == timedelta(hours=hours)


def test_interval_boundary_and_clock_rollback() -> None:
    assert decide(
        **arguments(state=InitiativeState(last_considered_at=NOW - timedelta(hours=1)))
    ).allowed
    assert not decide(
        **arguments(state=InitiativeState(last_considered_at=NOW + timedelta(hours=1)))
    ).allowed


@pytest.mark.parametrize(("maximum", "expected"), [(2, 1), (1, 1), (5, 2)])
def test_caution_halves_daily_limit(maximum: int, expected: int) -> None:
    config = InitiativeConfig(max_per_day=maximum)
    assert daily_limit(config, cautious=True) == expected
    assert daily_limit(config, cautious=False) == maximum
