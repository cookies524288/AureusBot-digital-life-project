"""疲劳、压力、睡眠的纯计算和 Body 读数的测试：1.4 的验收（docs/08-roadmap.md）。"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from aureus.body import Body, compute_fatigue, compute_sleep, compute_stress
from aureus.common import BodyConfig, BudgetCalendar, ManualClock
from aureus.organs import CallAttempt
from aureus.organs.llm_adapter import CALL_CANCELLED_REASON
from aureus.safety import Ledger
from aureus.timeline import ActorType, TimelineDatabase

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
CALENDAR = BudgetCalendar(UTC)
DEFAULTS = BodyConfig()


# ---------- 疲劳 ----------


def fresh_rounds(count: int, at: datetime = START) -> list[datetime]:
    """同一时刻送达的若干轮回复，每轮 3 点。"""
    return [at] * count


def test_fatigue_stays_at_zero_within_the_free_warmup_quota() -> None:
    for count in (0, 1):
        reading = compute_fatigue(fresh_rounds(count), START, DEFAULTS)
        assert (reading.level, reading.effective_calls, reading.high) == (0.0, 3 * count, False)


def test_fatigue_starts_rising_after_the_free_quota() -> None:
    reading = compute_fatigue(fresh_rounds(2), START, DEFAULTS)
    assert reading.effective_calls == pytest.approx(6)
    assert reading.level == pytest.approx(2 / 12)
    assert not reading.high


def test_fatigue_scales_with_effective_load_and_caps_at_one() -> None:
    assert compute_fatigue(fresh_rounds(3), START, DEFAULTS).level == pytest.approx(5 / 12)
    assert compute_fatigue(fresh_rounds(6), START, DEFAULTS).level == 1.0


def test_fatigue_crosses_high_threshold_at_four_fresh_rounds() -> None:
    just_below = compute_fatigue(fresh_rounds(3), START, DEFAULTS)
    at_threshold = compute_fatigue(fresh_rounds(4), START, DEFAULTS)
    assert (just_below.high, at_threshold.high) == (False, True)
    assert (at_threshold.calls_in_window, at_threshold.effective_calls) == (4, 12.0)


def test_call_weight_halves_every_half_life() -> None:
    at_eight = compute_fatigue(fresh_rounds(4), START + timedelta(minutes=8), DEFAULTS)
    assert at_eight.effective_calls == pytest.approx(6)
    assert at_eight.level == pytest.approx(2 / 12)

    at_sixteen = compute_fatigue(fresh_rounds(4), START + timedelta(minutes=16), DEFAULTS)
    assert at_sixteen.effective_calls == pytest.approx(3)
    assert (at_sixteen.level, at_sixteen.high) == (0.0, False)


def test_fatigue_uses_each_call_time_and_ignores_calls_outside_the_window() -> None:
    call_times = [
        START,
        START - timedelta(minutes=8),
        START - timedelta(minutes=16),
        START - timedelta(minutes=31),  # 窗口外
    ]
    reading = compute_fatigue(call_times, START, DEFAULTS)
    assert reading.calls_in_window == 3
    assert reading.effective_calls == pytest.approx(3 * (1 + 0.5 + 0.25))
    assert reading.level == pytest.approx(1.25 / 12)


def test_calls_just_at_the_window_boundary_still_count() -> None:
    reading = compute_fatigue([START - timedelta(minutes=30)], START, DEFAULTS)
    assert reading.calls_in_window == 1
    assert reading.effective_calls == pytest.approx(3 * 0.5 ** (30 / 8))


def test_future_calls_are_treated_as_fresh_and_never_negative_or_nan() -> None:
    reading = compute_fatigue(fresh_rounds(2, at=START + timedelta(minutes=10)), START, DEFAULTS)
    assert reading.calls_in_window == 2
    assert reading.effective_calls == pytest.approx(6)
    assert reading.level == pytest.approx(2 / 12)


def test_free_quota_can_exceed_the_full_scale() -> None:
    # 允许配置，行为是「更晚才开始疲劳」，不会偷偷夹到 full。
    config = BodyConfig(fatigue_free_calls=60, fatigue_full_calls=60)
    assert compute_fatigue(fresh_rounds(20), START, config).level == 0.0
    assert compute_fatigue(fresh_rounds(21), START, config).level == pytest.approx(3 / 60)


def test_disabled_fatigue_reads_zero_and_never_high() -> None:
    reading = compute_fatigue(fresh_rounds(1000), START, BodyConfig(fatigue_enabled=False))
    assert (reading.enabled, reading.level, reading.calls_in_window) == (False, 0.0, 0)
    assert reading.high is False


# ---------- 压力 ----------


def test_one_failure_among_few_calls_is_not_full_stress() -> None:
    # 分母至少是窗口大小，第一次调用就失败不能直接算成 100%。
    reading = compute_stress([(False, "超时")], DEFAULTS)
    assert reading.failure_rate == pytest.approx(1 / 20)
    assert not reading.high


def test_stress_is_the_failure_rate() -> None:
    outcomes = [(False, "超时")] * 2 + [(True, None)] * 18  # 失败率 10%
    reading = compute_stress(outcomes, DEFAULTS)
    assert reading.level == pytest.approx(0.1)
    assert not reading.high

    failures = [(False, "超时")] * 12 + [(True, None)] * 8  # 失败率 60%
    assert compute_stress(failures, DEFAULTS).level == pytest.approx(0.6)
    assert compute_stress(failures, DEFAULTS).high


def test_stress_only_looks_at_the_latest_window() -> None:
    # 新的在前：最近 20 次全成功，更早的失败不再算。
    outcomes = [(True, None)] * 20 + [(False, "旧的失败")] * 30
    reading = compute_stress(outcomes, DEFAULTS)
    assert (reading.failed_calls, reading.sampled_calls, reading.level) == (0, 20, 0.0)


def test_failure_reasons_are_distinct_newest_first_and_capped() -> None:
    outcomes = [(False, "超时"), (False, "超时"), (False, None), (False, "限流"), (False, "断网")]
    reading = compute_stress(outcomes, DEFAULTS)
    assert reading.recent_failure_reasons == ("超时", "原因没有记录", "限流")


def test_disabled_stress_returns_an_invalid_reading() -> None:
    reading = compute_stress([(False, "超时")] * 20, BodyConfig(stress_enabled=False))
    assert (reading.enabled, reading.level, reading.high) == (False, 0.0, False)


# ---------- 睡眠 ----------


@pytest.mark.parametrize(
    ("hour", "night"),
    [(0, False), (1, True), (6, True), (7, False), (12, False)],
)
def test_default_night_window(hour: int, night: bool) -> None:
    assert compute_sleep(hour, DEFAULTS).night is night


@pytest.mark.parametrize(
    ("hour", "night"),
    [(22, False), (23, True), (0, True), (6, True), (7, False)],
)
def test_night_window_can_cross_midnight(hour: int, night: bool) -> None:
    config = BodyConfig(night_start_hour=23, night_end_hour=7)
    assert compute_sleep(hour, config).night is night


def test_disabled_sleep_is_never_night() -> None:
    reading = compute_sleep(3, BodyConfig(sleep_enabled=False))
    assert (reading.enabled, reading.night) == (False, False)


def test_night_window_cannot_be_empty() -> None:
    with pytest.raises(ValidationError, match="夜间时段"):
        BodyConfig(night_start_hour=4, night_end_hour=4)


# ---------- Body 从账本和时钟读 ----------


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
def ledger(tmp_path: Path, clock: ManualClock) -> Iterator[Ledger]:
    opened = Ledger(tmp_path / "aureus.db", clock, calendar=CALENDAR)
    opened.open()
    yield opened
    opened.close()


@pytest.fixture
def timeline(tmp_path: Path, clock: ManualClock) -> Iterator[TimelineDatabase]:
    opened = TimelineDatabase(tmp_path / "aureus.db", clock)
    opened.open()
    yield opened
    opened.close()


def make_body(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase, **config: object
) -> Body:
    body_config = BodyConfig.model_validate(config)
    return Body(body_config, None, ledger, clock, CALENDAR, timeline=timeline)


def deliver(timeline: TimelineDatabase, reply_id: int) -> None:
    timeline.append("reply_delivered", "合成回执", ActorType.ME, metadata={"reply_id": reply_id})


def record_call(ledger: Ledger, *, succeeded: bool = True, reason: str | None = None) -> None:
    attempt = CallAttempt(
        model="m", provider="p", prompt_tokens=10, completion_tokens=5,
        succeeded=succeeded, failure_reason=reason,
    )  # fmt: skip
    ledger.record("replyer", [attempt])


def test_fatigue_counts_only_rounds_inside_the_window(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    deliver(timeline, 1)
    clock.advance(timedelta(minutes=20))
    deliver(timeline, 2)
    body = make_body(ledger, clock, timeline)

    clock.advance(timedelta(minutes=15))  # 12:35：窗口是 12:05 之后
    reading = body.read_fatigue()
    assert reading.calls_in_window == 1
    assert reading.effective_calls == pytest.approx(3 * 0.5 ** (15 / 8))
    clock.advance(timedelta(minutes=30))  # 13:05：全都出窗口了
    reading = body.read_fatigue()
    assert (reading.calls_in_window, reading.effective_calls) == (0, 0.0)


def test_fatigue_uses_only_latest_successful_delivery_in_a_round(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    deliver(timeline, 1)
    clock.advance(timedelta(minutes=8))
    deliver(timeline, 1)
    record_call(ledger, succeeded=False, reason="503")
    record_call(ledger)
    timeline.append("reply_delivery_failed", "发送失败", ActorType.SYSTEM, metadata={"reply_id": 2})
    timeline.append(
        "reply_delivered", "附属回应", ActorType.ME, metadata={"social_action": "reaction"}
    )
    body = make_body(ledger, clock, timeline)
    reading = body.read_fatigue()
    assert (reading.calls_in_window, reading.effective_calls) == (1, 3.0)
    assert (reading.level, reading.high) == (0.0, False)


def test_stress_reads_recent_outcomes_from_the_ledger(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    for _ in range(10):
        record_call(ledger)
    for _ in range(4):
        record_call(ledger, succeeded=False, reason="模型服务 503")
    body = make_body(ledger, clock, timeline)

    reading = body.read_stress()

    assert (reading.sampled_calls, reading.failed_calls) == (14, 4)
    assert reading.failure_rate == pytest.approx(4 / 20)
    assert reading.recent_failure_reasons == ("模型服务 503",)


def test_cancelled_calls_do_not_raise_stress(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    # D152：取消的调用照常记账（可能已经花了 token），但不算失败，也不进失败原因。
    for _ in range(10):
        record_call(ledger)
    for _ in range(5):
        record_call(ledger, succeeded=True, reason=CALL_CANCELLED_REASON)
    body = make_body(ledger, clock, timeline)

    reading = body.read_stress()

    assert (reading.sampled_calls, reading.failed_calls) == (15, 0)
    assert reading.level == 0.0
    assert reading.recent_failure_reasons == ()


def test_night_uses_the_calendar_time_zone(ledger: Ledger, timeline: TimelineDatabase) -> None:
    # UTC 20:00 在上海是次日凌晨 4 点（夜间），在 UTC 是晚上 8 点（不是夜间）。
    clock = ManualClock(datetime(2026, 11, 10, 20, 0, tzinfo=UTC))
    shanghai = Body(
        BodyConfig(),
        None,
        ledger,
        clock,
        BudgetCalendar(ZoneInfo("Asia/Shanghai")),
        timeline=timeline,
    )
    utc = Body(BodyConfig(), None, ledger, clock, CALENDAR, timeline=timeline)
    assert (shanghai.read_sleep().night, utc.read_sleep().night) == (True, False)


def test_disabled_signals_do_not_touch_stores(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    body = make_body(ledger, clock, timeline, fatigue_enabled=False, stress_enabled=False)
    ledger.close()  # 账本关了：读它会抛异常
    timeline.close()

    reading = body.read()

    assert not reading.fatigue.enabled
    assert not reading.stress.enabled


def test_read_bundles_all_four_signals(
    ledger: Ledger, clock: ManualClock, timeline: TimelineDatabase
) -> None:
    record_call(ledger)
    deliver(timeline, 1)
    reading = make_body(ledger, clock, timeline).read()
    assert reading.fatigue.calls_in_window == 1
    assert reading.stress.failed_calls == 0
    assert reading.energy.tier.value == "不限"
    assert reading.sleep.night is False
