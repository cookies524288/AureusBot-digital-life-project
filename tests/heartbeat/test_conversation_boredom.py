from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.common import HeartbeatConfig
from aureus.heartbeat.boredom import ConversationBoredomTracker, compute_boredom
from aureus.heartbeat.inbox_store import ConversationKey

START = datetime(2026, 11, 30, tzinfo=UTC)
GROUP = ConversationKey("qq", "synthetic", "group", "group-1")
PRIVATE = ConversationKey("qq", "synthetic", "private", "user-1")


@pytest.mark.parametrize(
    ("stay_seconds", "expected"), [(0, 0.0), (300, 0.5), (600, 1.0), (900, 1.0), (-5, 0.0)]
)
def test_time_score_saturates_and_clamps_backwards_clock(
    stay_seconds: float, expected: float
) -> None:
    reading = compute_boredom(stay_seconds, (), HeartbeatConfig())
    assert reading.time_score == expected
    assert reading.stay_seconds == max(0.0, stay_seconds)


@pytest.mark.parametrize(
    ("samples", "cold_count", "sample_count", "ratio"),
    [
        ([], 0, 0, 0.0),
        ([True], 1, 1, 0.0),
        ([True, False], 1, 2, 0.5),
        ([False, True, True, False, True, False], 3, 5, 0.6),
    ],
)
def test_cold_ratio_uses_minimum_and_recent_reply_window(
    samples: list[bool], cold_count: int, sample_count: int, ratio: float
) -> None:
    reading = compute_boredom(0, samples, HeartbeatConfig())
    assert (reading.cold_count, reading.sample_count, reading.cold_ratio) == (
        cold_count,
        sample_count,
        ratio,
    )


def test_formula_threshold_and_prompt_hint() -> None:
    config = HeartbeatConfig()
    reading = compute_boredom(600, [True, True], config)
    assert reading.level == 1.0
    assert reading.high
    assert "会话无聊值" in reading.prompt_text()
    assert "stay_in_conversation=false" in reading.prompt_text()
    low = compute_boredom(0, [False, False], config)
    assert not low.high
    assert "stay_in_conversation=false" not in low.prompt_text()


def test_reply_samples_direct_contact_and_group_scope() -> None:
    tracker = ConversationBoredomTracker(HeartbeatConfig())
    tracker.enter(GROUP, START)
    tracker.record_reply("yes")
    tracker.record_reply("no")
    tracker.record_reply("uncertain")
    tracker.record_reply(None)
    assert tracker.reading(START).cold_count == 2
    assert tracker.reading(START).sample_count == 3
    tracker.note_direct_contact()
    reading = tracker.reading(START)
    assert (reading.cold_count, reading.sample_count, reading.stay_seconds) == (1, 3, 0)
    tracker.enter(PRIVATE, START)
    tracker.record_reply("no")
    assert tracker.reading(START).prompt_text() == ""


def test_switching_and_leaving_reset_in_memory_tracker() -> None:
    tracker = ConversationBoredomTracker(HeartbeatConfig())
    tracker.enter(GROUP, START)
    tracker.record_reply("no")
    tracker.enter(GROUP, START + timedelta(minutes=1))
    assert tracker.reading(START + timedelta(minutes=1)).sample_count == 0
    tracker.leave()
    assert tracker.conversation is None
    assert tracker.reading(START + timedelta(minutes=2)).prompt_text() == ""


def test_disabled_config_keeps_prompt_absent() -> None:
    config = HeartbeatConfig(conversation_boredom_enabled=False)
    tracker = ConversationBoredomTracker(config)
    tracker.enter(GROUP, START)
    tracker.record_reply("no")
    assert tracker.prompt_text(START + timedelta(hours=1)) == ""


def test_boredom_config_defaults_and_ranges() -> None:
    config = HeartbeatConfig()
    assert (
        config.conversation_boredom_enabled,
        config.conversation_boredom_window_seconds,
        config.conversation_boredom_reply_window,
        config.conversation_boredom_min_samples,
        config.conversation_boredom_high_at,
    ) == (True, 600, 5, 2, 0.6)
    invalid_values: tuple[dict[str, Any], ...] = (
        {"conversation_boredom_window_seconds": 59},
        {"conversation_boredom_window_seconds": 3601},
        {"conversation_boredom_reply_window": 1},
        {"conversation_boredom_reply_window": 21},
        {"conversation_boredom_min_samples": 1},
        {"conversation_boredom_min_samples": 6},
        {
            "conversation_boredom_reply_window": 4,
            "conversation_boredom_min_samples": 5,
        },
        {"conversation_boredom_high_at": -0.1},
        {"conversation_boredom_high_at": 1.1},
        {"conversation_boredom_enabled": 1},
        {"conversation_boredom_window_seconds": "600"},
    )
    for values in invalid_values:
        with pytest.raises(ValueError):
            HeartbeatConfig(**values)


def test_example_boredom_config_matches_defaults() -> None:
    lines = (
        (Path(__file__).parents[2] / "config" / "aureus.example.toml")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    expected = {
        "conversation_boredom_enabled": "true",
        "conversation_boredom_window_seconds": "600",
        "conversation_boredom_reply_window": "5",
        "conversation_boredom_min_samples": "2",
        "conversation_boredom_high_at": "0.6",
    }
    for key, value in expected.items():
        assert f"# {key} = {value}" in lines
