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
