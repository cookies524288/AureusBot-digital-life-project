"""社交电量和昼夜活力的时间函数测试（D338）。"""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
from math import cos, pi

import pytest

from aureus.body.signals import compute_circadian_vitality, compute_social_battery
from aureus.common import BodyConfig, ManualClock

START = datetime(2026, 12, 7, tzinfo=UTC)


def test_social_battery_consumes_per_conversation_kind_and_recovers() -> None:
    clock = ManualClock(START)
    config = BodyConfig()
    deliveries = [(START, False), (START, True)]
    assert compute_social_battery(deliveries, clock.now(), config).level == pytest.approx(0.905)
    clock.advance(timedelta(hours=2))
    day = compute_social_battery(deliveries, clock.now(), config)
    night = compute_social_battery(deliveries, clock.now(), config, night=True)
    assert day.recent_cost == pytest.approx(0.095 / 2)
    assert night.recent_cost == pytest.approx(0.095 / 4)
    clock.advance(timedelta(hours=11))
    assert compute_social_battery(deliveries, clock.now(), config).level == 1


def test_social_battery_low_and_disabled() -> None:
    deliveries = [(START, False)] * 14
    assert compute_social_battery(deliveries, START, BodyConfig()).low
    reading = compute_social_battery(deliveries, START, BodyConfig(social_battery_enabled=False))
    assert not reading.enabled and reading.level == 1 and not reading.low


def test_circadian_curve_wraps_smoothly_at_midnight_and_uses_configured_extrema() -> None:
    config = BodyConfig(circadian_peak_hour=20.0, circadian_trough_hour=3.0, circadian_floor=0.3)
    clock = ManualClock(START)
    values = []
    for _ in range(24 * 60 + 1):
        values.append(compute_circadian_vitality(clock.now(), config).vitality)
        clock.advance(timedelta(minutes=1))
    assert values[0] == values[-1]
    assert (
        max(abs(first - second) for first, second in pairwise(values)) < 0.01
    )
    assert min(values) == values[3 * 60] == 0.3
    assert max(values) == values[20 * 60] == 1
    unadjusted = 0.3 + 0.7 * (1 - cos(pi * (14 - 3) / (20 - 3))) / 2
    assert 0.06 < unadjusted - values[14 * 60] < 0.12


def test_circadian_disabled_is_neutral() -> None:
    reading = compute_circadian_vitality(START, BodyConfig(circadian_enabled=False))
    assert not reading.enabled and reading.vitality == 1
