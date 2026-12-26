"""3.76 live-round API只暴露安全快照。"""

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

from aureus.heartbeat import BackgroundImageTrace, round_timing
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.round_trace import SuggestionSnapshot
from aureus.timeline import VisibilityScope
from tests.heartbeat.test_main_loop import Factory
from tests.heartbeat.test_thought_deadline import factory as factory
from tests.web.test_timeline_api import CountingBridge, Rig


def foreground(route: dict[str, str | None]) -> dict[str, object]:
    return {
        "id": 17,
        "conversation": route,
        "started_at": None,
        "calls": [],
        "tools": [],
        "suggestion": None,
        "stage_timings": {"inbox_wait_ms": 1, "debounce_ms": 0, "channel_wait_ms": 0},
        "total_first_token_ms": None,
        "total_end_to_end_ms": None,
    }


@pytest.mark.parametrize("sequence", [0, 19])
def test_live_round_preserves_heartbeat_snapshots(
    tmp_path: Path, factory: Factory, monkeypatch: pytest.MonkeyPatch, sequence: int
) -> None:
    heartbeat = factory.make().heartbeat
    route = ConversationKey("qq", "account-1", "private", "member", "temporary-group")
    now = 1.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    timing = round_timing.RoundTiming(0, debounce_until=0.2, channel_wait_ms=30)
    trace = _RoundTrace(17, started_at=factory.clock.now(), timing=timing)
    monkeypatch.setattr(heartbeat, "_thought", SimpleNamespace(round_trace=trace))
    monkeypatch.setattr(heartbeat, "_thought_conversation", lambda thought: route)
    rig = Rig(tmp_path, allows=lambda _key: True)
    try:
        monkeypatch.setattr(rig.heartbeat, "live_round_snapshot", heartbeat.live_round_snapshot)
        monkeypatch.setattr(
            rig.heartbeat,
            "live_background_image_snapshot",
            heartbeat.live_background_image_snapshot,
        )
        rig.log_in()
        path = "/api/live-round"
        params = {"conversation": json.dumps(asdict(route))}
        call = timing.begin_call("planner", "规划")
        attempt = round_timing.MediaAttemptTiming("合成路线", False)
        if sequence:
            call.media_attempts.append(attempt)
            attempt.begin_wait()
        tool = timing.begin_tool("query_memory")
        timing.skip_tool("reply", "未执行")
        timing.reject_before_call("judge", "判断", "合成限制")
        now += 0.25
        early = heartbeat.live_round_snapshot()
        assert early is not None and early["suggestion"] is None
        assert early["calls"][1]["duration_ms"] is None
        assert early["tools"][0]["duration_ms"] == 250
        if sequence:
            [waiting] = early["calls"][0]["media_attempts"]
            assert waiting["wait_outcome"] == "waiting" and waiting["media_wait_ms"] == 250
            assert not waiting["dispatched"] and "images_sent" not in waiting
        else:
            assert "media_wait_ms" not in early["stage_timings"]
            assert "media_attempts" not in early["calls"][0]
        assert rig.client.get(path).json() == {"active": True, "round": early}

        if sequence:
            attempt.record_wait("ready", 250, "")
            attempt.record_origins(["direct", "exact"])
            attempt.dispatch(0)
            now += 0.125
            attempt.finish("completed")
        timing.finish_call(call, model="合成模型")
        timing.finish_tool(tool, status="failed", reason="合成故障")
        for stage in get_args(round_timing.Phase.__value__):
            with timing.phase(stage):
                now += 0.1
        timing.observe_delivery(1, 1)
        trace.suggestion = SuggestionSnapshot(True, "确认", "合成原因", "合成独白", "短")
        if sequence:
            trace.image_submission_sequence = sequence
        background = BackgroundImageTrace(
            route,
            17,
            VisibilityScope.PRIVATE,
            2,
            "running",
            submission_sequence=sequence,
            joined_count=1 if sequence else 0,
            inference_count=1 if sequence else 0,
        )
        heartbeat._record_background_images(background)
        current = heartbeat.live_round_snapshot(route)
        assert current is not None and current["total_end_to_end_ms"] is not None
        if sequence:
            assert current["stage_timings"]["media_wait_ms"] == 250
            assert current["calls"][0]["media_attempts"][0]["provider_ms"] == 125
        expected = {**current, "background_images": background.snapshot()}
        for query in ({}, params):
            response = rig.client.get(path, params=query)
            assert response.headers["content-type"] == "application/json"
            assert response.json() == {"active": True, "round": expected}
        other = {**asdict(route), "temporary_group_id": "other"}
        assert rig.client.get(path, params={"conversation": json.dumps(other)}).json() == {
            "active": False,
            "round": None,
        }
        assert rig.client.get(path, params={"conversation": "invalid"}).status_code == 422
    finally:
        rig.close()


def test_live_round_requires_login_and_returns_inactive(tmp_path) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get("/api/live-round").status_code == 401
        rig.log_in()
        assert rig.client.get("/api/live-round").json() == {"active": False, "round": None}
    finally:
        rig.close()


def test_background_counts_require_matching_submission_and_preserve_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = ConversationKey("qq", "bot", "private", "contact", "first")
    bridge = CountingBridge()
    rig = Rig(tmp_path, allows=lambda route: route == key, bridge=bridge)
    try:
        rig.log_in()
        path = "/api/live-round"
        snapshot = foreground(asdict(key))
        trace = BackgroundImageTrace(
            key,
            17,
            VisibilityScope.PRIVATE,
            3,
            "running",
            submission_sequence=4,
            joined_count=2,
            cache_hit_count=1,
        ).snapshot()
        assert trace["inference_count"] == 0
        monkeypatch.setattr(rig.heartbeat, "live_round_snapshot", lambda _key: snapshot)
        monkeypatch.setattr(
            rig.heartbeat,
            "live_background_image_snapshot",
            lambda _key: {**trace, "digest": "internal", "source_inbox_id": 271},
        )
        for attempt in (None, 3, 5, 4):
            if attempt is not None:
                snapshot["image_submission_sequence"] = attempt
            reads = len(bridge.reads)
            response = rig.client.get(path, params={"conversation": json.dumps(asdict(key))})
            assert len(bridge.reads) == reads + 1
            assert response.headers["Cache-Control"] == "no-store"
            expected = {**snapshot, "background_images": trace} if attempt == 4 else snapshot
            assert response.json() == {"active": True, "round": expected}
        monkeypatch.setattr(rig.heartbeat, "live_round_snapshot", lambda _key: None)
        result = rig.client.get(path).json()["round"]
        assert result["background_only"] and result["background_images"] == trace
        assert result["image_submission_sequence"] == 4
        trace.update(status="completed")
        assert rig.client.get(path).json() == {"active": False, "round": None}
    finally:
        rig.close()


@pytest.mark.parametrize("expired", [False, True])
def test_live_round_rechecks_session_and_scope_after_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expired: bool
) -> None:
    key = ConversationKey("qq", "bot", "private", "contact", "first")
    allowed = {key}
    rig = Rig(tmp_path, allows=allowed.__contains__)
    try:
        rig.log_in()

        def revoke(_key: ConversationKey) -> dict[str, object]:
            if expired:
                rig.sessions.revoke_all()
            else:
                allowed.clear()
            return BackgroundImageTrace(key, 17, VisibilityScope.PRIVATE, 2, "running").snapshot()

        monkeypatch.setattr(
            rig.heartbeat, "live_round_snapshot", lambda _key: foreground(asdict(key))
        )
        monkeypatch.setattr(rig.heartbeat, "live_background_image_snapshot", revoke)
        response = rig.client.get(
            "/api/live-round", params={"conversation": json.dumps(asdict(key))}
        )
        assert response.status_code == (401 if expired else 404)
        assert response.headers["Cache-Control"] == "no-store"
        assert "round" not in response.text and "contact" not in response.text
    finally:
        rig.close()


def test_live_round_without_filter_authorizes_snapshot_conversation(tmp_path) -> None:
    snapshot_conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    rig = Rig(tmp_path, allows=lambda key: key.recipient_id == "group-1")
    try:
        snapshot = foreground(snapshot_conversation)
        rig.heartbeat.live_round_snapshot = lambda conversation=None: snapshot
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json() == {"active": True, "round": rig.heartbeat.live_round_snapshot()}
    finally:
        rig.close()


def test_live_round_returns_monologue_for_authorized_route(tmp_path: Path) -> None:
    authorized = True
    route = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    suggestion = {
        "should_reply": True,
        "intent": "确认",
        "reason": "合成原因",
        "length": None,
        "monologue": "我想先确认收到，再问下一步。",
    }
    rig = Rig(tmp_path, allows=lambda key: authorized and key.recipient_id == "group-1")
    try:
        snapshot = {**foreground(route), "suggestion": suggestion}
        rig.heartbeat.live_round_snapshot = lambda conversation=None: snapshot
        path = "/api/live-round"
        params = {"conversation": json.dumps(route)}
        assert rig.client.get(path, params=params).status_code == 401
        rig.log_in()
        result = rig.client.get(path, params=params).raise_for_status().json()
        assert result["active"] is True and result["round"]["suggestion"] == suggestion

        authorized = False
        assert rig.client.get(path, params=params).status_code == 404
        assert rig.client.get(path).json() == {"active": False, "round": None}
    finally:
        rig.close()


def test_live_round_without_filter_hides_unauthorized_snapshot_conversation(tmp_path) -> None:
    snapshot_conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "revoked-group",
        "temporary_group_id": None,
    }
    rig = Rig(tmp_path, allows=lambda _key: False)
    try:
        rig.heartbeat.live_round_snapshot = lambda conversation=None: {
            "id": 17,
            "conversation": snapshot_conversation,
            "calls": [{"organ": "planner", "model": "private"}],
            "tools": [],
        }
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json() == {"active": False, "round": None}
    finally:
        rig.close()


def test_live_round_without_filter_hides_platform_snapshot_without_scope_checker(tmp_path) -> None:
    snapshot_conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    rig = Rig(tmp_path, scope_checker=False)
    try:
        rig.heartbeat.live_round_snapshot = lambda conversation=None: {
            "id": 17,
            "conversation": snapshot_conversation,
            "calls": [],
            "tools": [],
        }
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json() == {"active": False, "round": None}
    finally:
        rig.close()


def test_live_round_returns_only_running_background_for_requested_conversation(tmp_path) -> None:
    conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    background = {
        "conversation": conversation,
        "round_id": 17,
        "visibility": "group",
        "image_count": 2,
        "status": "running",
        "duration_ms": 30,
        "reason": "",
    }
    rig = Rig(tmp_path, allows=lambda key: key.recipient_id == "group-1")
    try:
        rig.heartbeat.live_round_snapshot = lambda conversation=None: None
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: (
            background if conversation is None or conversation.recipient_id == "group-1" else None
        )
        rig.log_in()

        response = rig.client.get(
            "/api/live-round", params={"conversation": json.dumps(conversation)}
        )

        assert response.status_code == 200
        snapshot = response.json()["round"]
        assert response.json()["active"] is True
        assert snapshot["id"] == background["round_id"]
        assert snapshot["background_images"] == background
        assert snapshot["calls"] == snapshot["tools"] == []
        assert snapshot["suggestion"] is None
        assert snapshot == {
            "id": 17,
            "started_at": None,
            "conversation": conversation,
            "calls": [],
            "tools": [],
            "suggestion": None,
            "stage_timings": {},
            "total_first_token_ms": None,
            "background_only": True,
            "background_images": background,
        }
    finally:
        rig.close()


def test_overview_reports_running_background_only_for_authorized_route(tmp_path) -> None:
    visible = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    rig = Rig(tmp_path, allows=lambda key: key.recipient_id == "group-1")
    try:
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: {
            "conversation": visible,
            "round_id": 17,
            "visibility": "group",
            "image_count": 1,
            "status": "running",
            "duration_ms": 20,
            "reason": "",
        }
        rig.log_in()
        response = rig.client.get("/api/overview")
        assert response.status_code == 200
        assert response.json()["background_images_running"] is True

        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: {
            "conversation": {**visible, "recipient_id": "private-group"},
            "round_id": 17,
            "visibility": "group",
            "image_count": 1,
            "status": "running",
            "duration_ms": 20,
            "reason": "",
        }
        response = rig.client.get("/api/overview")
        assert "background_images_running" not in response.json()
    finally:
        rig.close()


@pytest.mark.parametrize("other_allowed", [True, False])
def test_live_round_does_not_merge_background_trace_from_another_route(
    tmp_path: Path, other_allowed: bool
) -> None:
    active_conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    other_conversation = {**active_conversation, "recipient_id": "secret-group"}
    rig = Rig(tmp_path, allows=lambda key: other_allowed or key.recipient_id == "group-1")
    try:
        snapshot = foreground(active_conversation)
        snapshot["image_submission_sequence"] = 4
        rig.heartbeat.live_round_snapshot = lambda conversation=None: snapshot
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: {
            "conversation": other_conversation,
            "submission_sequence": 4,
            "round_id": 17,
            "visibility": "group",
            "image_count": 2,
            "status": "running",
            "duration_ms": 30,
            "reason": "private route",
        }
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json()["round"] == snapshot
        assert "background_images" not in response.json()["round"]
    finally:
        rig.close()


def test_live_round_does_not_merge_background_trace_from_another_round(tmp_path) -> None:
    conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    rig = Rig(tmp_path, allows=lambda _key: True)
    try:
        snapshot = foreground(conversation)
        background = {
            "conversation": conversation,
            "round_id": 16,
            "visibility": "group",
            "image_count": 1,
            "status": "running",
            "duration_ms": 20,
            "reason": "",
        }
        rig.heartbeat.live_round_snapshot = lambda conversation=None: snapshot
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: background
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json()["round"] == snapshot
        assert "background_images" not in response.json()["round"]
    finally:
        rig.close()


def test_live_round_hides_background_when_its_conversation_is_not_authorized(tmp_path) -> None:
    visible = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    private = {**visible, "recipient_id": "secret-group"}
    rig = Rig(tmp_path, allows=lambda key: key.recipient_id == "group-1")
    try:
        rig.heartbeat.live_round_snapshot = lambda conversation=None: None
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: {
            "conversation": private,
            "round_id": 17,
            "visibility": "group",
            "image_count": 1,
            "status": "running",
            "duration_ms": 20,
            "reason": "private trace",
        }
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json() == {"active": False, "round": None}
    finally:
        rig.close()
