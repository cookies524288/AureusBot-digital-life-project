"""3.76 live-round API只暴露安全快照。"""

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
