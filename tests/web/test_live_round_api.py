"""3.76 live-round API只暴露安全快照。"""

import json
from pathlib import Path

from tests.web.test_timeline_api import Rig


def test_live_round_requires_login_and_returns_inactive(tmp_path) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get("/api/live-round").status_code == 401
        rig.log_in()
        assert rig.client.get("/api/live-round").json() == {"active": False, "round": None}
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
        rig.heartbeat.live_round_snapshot = lambda conversation=None: {
            "id": 17,
            "conversation": snapshot_conversation,
            "calls": [],
            "tools": [],
        }
        rig.log_in()

        response = rig.client.get("/api/live-round")

        assert response.status_code == 200
        assert response.json() == {"active": True, "round": rig.heartbeat.live_round_snapshot()}
    finally:
        rig.close()


def test_live_round_returns_safe_suggestion_for_authorized_route(tmp_path: Path) -> None:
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
        "intent": "确认收到",
        "reason": "对方在等确认",
        "reply_reference": "先确认收到\n再问下一步",
        "length": "短",
    }
    rig = Rig(tmp_path, allows=lambda key: authorized and key.recipient_id == "group-1")
    try:
        rig.heartbeat.live_round_snapshot = lambda conversation=None: {
            "id": 17,
            "conversation": route,
            "calls": [],
            "tools": [],
            "suggestion": suggestion,
        }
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


def test_live_round_does_not_merge_background_trace_from_another_route(tmp_path) -> None:
    active_conversation = {
        "platform": "qq",
        "account_id": "account-1",
        "kind": "group",
        "recipient_id": "group-1",
        "temporary_group_id": None,
    }
    other_conversation = {**active_conversation, "recipient_id": "secret-group"}
    rig = Rig(tmp_path, allows=lambda key: key.recipient_id == "group-1")
    try:
        snapshot = {
            "id": 17,
            "conversation": active_conversation,
            "calls": [],
            "tools": [],
        }
        rig.heartbeat.live_round_snapshot = lambda conversation=None: snapshot
        rig.heartbeat.live_background_image_snapshot = lambda conversation=None: {
            "conversation": other_conversation,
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
        snapshot = {"id": 17, "conversation": conversation, "calls": [], "tools": []}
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
