"""会话厌倦值的群聊、私聊和旧配置兼容测试（D338）。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.common import AureusPaths, HeartbeatConfig, ManualClock, load_runtime_config
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.weariness import ConversationWearinessTracker, compute_weariness
from aureus.web.config_files import ConfigService

START = datetime(2026, 12, 7, tzinfo=UTC)
GROUP = ConversationKey("qq", "synthetic", "group", "group-1")
PRIVATE = ConversationKey("qq", "synthetic", "private", "user-1")
OTHER = ConversationKey("qq", "synthetic", "private", "user-2")


def test_group_weariness_weights_residence_cold_and_density() -> None:
    reading = compute_weariness(
        HeartbeatConfig(),
        "group",
        stay_seconds=600,
        turn_ages_seconds=[0] * 18,
        cold_samples=[True, False],
    )
    assert reading.level == pytest.approx(0.8)
    assert reading.stay_seconds == 600
    assert reading.cold_ratio == 0.5
    assert reading.recent_turns == 18
    assert reading.high
    assert "stay_in_conversation=false" in reading.prompt_text()
    assert compute_weariness(HeartbeatConfig(), "group", cold_samples=[True]).cold_ratio == 0


def test_private_weariness_decays_and_keeps_conversations_separate() -> None:
    clock = ManualClock(START)
    tracker = ConversationWearinessTracker(HeartbeatConfig())
    for _ in range(18):
        tracker.record_reply(PRIVATE, clock.now())
    reading = tracker.reading(clock.now(), PRIVATE)
    assert reading.high and reading.level == 1 and reading.cold_ratio is None
    assert "私聊互动饱和度" in reading.prompt_text()
    assert tracker.reading(clock.now(), OTHER).level == 0
    clock.advance(timedelta(minutes=10))
    assert tracker.reading(clock.now(), PRIVATE).level == 0.5
    clock.advance(timedelta(minutes=21))
    assert tracker.reading(clock.now(), PRIVATE).recent_turns == 0


def test_current_group_cold_samples_reset_at_residence_boundary() -> None:
    tracker = ConversationWearinessTracker(HeartbeatConfig())
    tracker.enter(GROUP, START)
    tracker.record_reply(GROUP, START, cold_sample="uncertain")
    tracker.record_reply(GROUP, START, cold_sample="no")
    assert tracker.reading(START).cold_ratio == 1
    tracker.note_direct_contact()
    assert tracker.reading(START).cold_ratio == 0.5
    tracker.leave()
    tracker.enter(GROUP, START)
    assert tracker.reading(START).sample_count == 0
    assert tracker.reading(START).recent_turns == 2


@pytest.mark.parametrize(
    "config",
    [HeartbeatConfig(conversation_weariness_enabled=False), HeartbeatConfig(roleplay_mode=True)],
)
def test_disabled_and_roleplay_skip_tracking(config: HeartbeatConfig) -> None:
    tracker = ConversationWearinessTracker(config)
    tracker.enter(GROUP, START)
    tracker.record_reply(PRIVATE, START)
    assert not tracker.reading(START, PRIVATE).enabled
    assert tracker.reading(START, PRIVATE).prompt_text() == ""
    assert tracker.conversation is None


def test_files_load_legacy_keys_with_explicit_new_values_taking_priority(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    paths.config_dir.mkdir()
    paths.runtime_config_file.write_text(
        "[heartbeat]\n"
        "conversation_boredom_enabled = false\n"
        "conversation_boredom_window_seconds = 900\n"
        "conversation_boredom_reply_window = 9\n"
        "conversation_boredom_min_samples = 3\n"
        "conversation_boredom_high_at = 0.8\n"
        "conversation_weariness_window_seconds = 1200\n",
        encoding="utf-8",
    )
    config = load_runtime_config(paths).heartbeat
    assert not config.conversation_weariness_enabled
    assert config.conversation_weariness_window_seconds == 1200
    assert config.conversation_weariness_reply_window == 9
    assert config.conversation_weariness_min_samples == 3
    assert config.conversation_weariness_high_at == 0.8
    restored, changed = ConfigService(paths).restore_runtime(
        "heartbeat.conversation_weariness_window_seconds"
    )
    assert restored == 600 and changed
    assert load_runtime_config(paths).heartbeat.conversation_weariness_window_seconds == 600
