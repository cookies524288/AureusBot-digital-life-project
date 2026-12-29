"""3.278 T7. Only the same closed, non-identifying trace may reach either UI."""

from dataclasses import asdict
from pathlib import Path

import pytest

from aureus.heartbeat.conversation_recall_status import RecallStatus, source_id
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.round_timing import RoundTiming
from aureus.memory.image_search import ImageSearchResult
from aureus.timeline import ActorType
from aureus.web.live_round_contracts import public_image_recall
from tests.web.test_timeline_api import Rig


def _snapshot() -> dict[str, object]:
    timing = RoundTiming(0)
    status = RecallStatus()
    timing.image_recall = status
    assert not timing.image_snapshot()
    status.observe_images(ImageSearchResult("waiting"))
    assert timing.image_snapshot()
    result = ImageSearchResult(
        "ok",
        queries=2,
        exact_candidates=1,
        visual_candidates=2,
        targets=3,
        visual_status="ready",
        excluded=(("current_turn", 1),),
        elapsed_ms=35,
        reused=1,
        late=True,
    )
    status.observe_images(result)
    status.observe_images(result)
    status.image_planner = (source_id("private"), source_id("second"))
    status.image_replyer = (source_id("second"),)
    status.image_planner_chars, status.image_replyer_chars = 203, 98
    status.image_fit_ms = 4
    snapshot = timing.image_snapshot()["image_recall"]
    assert isinstance(snapshot, dict)
    assert snapshot["queries"] == 2 and snapshot["reused"] == 1
    assert snapshot["late"] is True and snapshot["attempts"] == 0
    assert snapshot["excluded"] == [{"reason": "current_turn", "count": 1}]
    assert snapshot["planner"] == list(status.image_planner)
    assert snapshot["replyer"] == list(status.image_replyer)
    assert snapshot["elapsed_ms"] == 35 and snapshot["fit_ms"] == 4
    assert "private" not in str(snapshot)
    return snapshot


@pytest.mark.parametrize(
    "invalid",
    [
        {"status": "private"},
        {"queries": True},
        {"visual_candidates": -1},
        {"planner": ["private"]},
        {"replyer": ["a" * 64]},
        {"excluded": [{"reason": "private", "count": 1}]},
    ],
)
def test_no_untyped_diagnostic_strings(invalid: dict[str, object]) -> None:
    public = _snapshot()
    assert public_image_recall({**public, **invalid}) is None
    assert public_image_recall({**public, "original": "private"}) == public


def test_live_and_historical_image_recall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    route = ConversationKey("qq", "10", "group", "20")
    allowed = True
    rig = Rig(tmp_path, allows=lambda key: allowed and key == route)
    public = _snapshot()
    raw = {**public, "original": "private", "source_id": 42, "path": "private"}
    snapshot = {
        "id": 5,
        "started_at": None,
        "conversation": asdict(route),
        "calls": [],
        "tools": [],
        "suggestion": None,
        "stage_timings": {},
        "total_first_token_ms": None,
        "image_recall": raw,
    }
    monkeypatch.setattr(rig.heartbeat, "live_round_snapshot", lambda _: snapshot)
    try:
        rig.log_in()
        live = rig.client.get("/api/live-round")
        assert live.is_success and live.json()["round"]["image_recall"] == public
        invalid = {**raw, "planner": ["private"]}
        snapshot["image_recall"] = invalid
        assert "image_recall" not in rig.client.get("/api/live-round").json()["round"]
        allowed = False
        assert rig.client.get("/api/live-round").json()["round"] is None
        normal, broken, legacy = [
            rig.timeline.append("message", "离线轮次", ActorType.ME, metadata=metadata)
            for metadata in ({"image_recall": raw}, {"image_recall": invalid}, {})
        ]
        records = {
            item["id"]: item["metadata"]
            for item in rig.client.get("/api/timeline").json()["records"]
        }
        assert records[normal.id]["image_recall"] == public
        assert "image_recall" not in records[broken.id] and "image_recall" not in records[legacy.id]
    finally:
        rig.close()
