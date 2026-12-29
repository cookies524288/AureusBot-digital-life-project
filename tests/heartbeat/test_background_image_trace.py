"""后台图片描述轨迹的归属与安全快照。"""

from dataclasses import replace
from typing import cast

import pytest

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.round_trace import BackgroundImageStatus, BackgroundImageTrace
from aureus.timeline import VisibilityScope


def _conversation(recipient_id: str = "room-1") -> ConversationKey:
    return ConversationKey("qq", "bot-1", "group", recipient_id)


def _trace(conversation: ConversationKey, round_id: int) -> BackgroundImageTrace:
    return BackgroundImageTrace(conversation, round_id, VisibilityScope.GROUP, 1, "running")


def test_snapshot_keeps_conversation_and_origin_round() -> None:
    trace = BackgroundImageTrace(
        conversation=_conversation(),
        round_id=42,
        visibility=VisibilityScope.GROUP,
        image_count=3,
        status="completed",
        duration_ms=125,
        reason="",
    )

    assert trace.snapshot() == {
        "conversation": {
            "platform": "qq",
            "account_id": "bot-1",
            "kind": "group",
            "recipient_id": "room-1",
            "temporary_group_id": None,
        },
        "round_id": 42,
        "visibility": "group",
        "image_count": 3,
        "status": "completed",
        "duration_ms": 125,
        "reason": "",
    }
    assert trace.origin_round_id == trace.round_id == 42


def test_different_session_or_round_is_a_distinct_trace() -> None:
    assert _trace(_conversation("room-1"), 7) != _trace(_conversation("room-2"), 7)
    assert _trace(_conversation("room-1"), 7) != _trace(_conversation("room-1"), 8)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("round_id", 0),
        ("round_id", True),
        ("image_count", -1),
        ("image_count", True),
        ("duration_ms", -1),
        ("duration_ms", True),
        ("status", "unknown"),
    ],
)
def test_invalid_trace_values_fail_closed(field: str, value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        if field == "round_id":
            BackgroundImageTrace(
                _conversation(), cast(int, value), VisibilityScope.GROUP, 1, "running"
            )
        elif field == "image_count":
            BackgroundImageTrace(
                _conversation(), 1, VisibilityScope.GROUP, cast(int, value), "running"
            )
        elif field == "duration_ms":
            BackgroundImageTrace(
                _conversation(), 1, VisibilityScope.GROUP, 1, "running", cast(int, value)
            )
        else:
            BackgroundImageTrace(
                _conversation(),
                1,
                VisibilityScope.GROUP,
                1,
                cast(BackgroundImageStatus, value),
            )


def test_cancelled_trace_preserves_origin_and_reason() -> None:
    trace = BackgroundImageTrace(
        conversation=_conversation(),
        round_id=9,
        visibility=VisibilityScope.GROUP,
        image_count=0,
        status="cancelled",
        reason="会话已切换",
    )

    assert trace.snapshot()["round_id"] == trace.origin_round_id == 9
    assert trace.reason == "会话已切换"


def test_background_counts_require_a_sequence_and_reject_invalid_values() -> None:
    existing = _trace(_conversation(), 10)
    with pytest.raises(ValueError):
        replace(existing, joined_count=1)
    running = replace(existing, submission_sequence=4)
    with pytest.raises(ValueError):
        replace(running, submission_sequence=-1)
    with pytest.raises(ValueError):
        replace(running, joined_count=True)
    with pytest.raises(ValueError):
        replace(running, cache_hit_count=-1)
    with pytest.raises(ValueError):
        replace(running, inference_count=-1)
