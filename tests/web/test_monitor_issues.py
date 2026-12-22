"""只读问题聚合接口：真实登录依赖，所有数据由本测试构造。"""

from datetime import UTC, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import BudgetCalendar
from aureus.safety import Ledger
from aureus.timeline import ActorType
from aureus.web.app_context import WebStoreDeps
from tests.safety.test_ledger import make_attempt
from tests.web.app_builder import build_web_app
from tests.web.test_log_digest import line
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def test_monitor_uses_login_and_reports_unconfigured_dependencies(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    try:
        with rig.client() as client:
            route = "/api/monitor/issues"
            assert client.get(route).status_code == 401
            login(client)
            assert client.get(route).status_code == 403
            set_password(rig)
            login(client, GOOD)
            assert client.get(route).json()["enabled"] is False
    finally:
        rig.close()


def test_monitor_aggregates_only_safe_summaries(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    ledger = Ledger(tmp_path / "aureus.db", rig.clock, calendar=BudgetCalendar(UTC))
    ledger.open()
    try:
        set_password(rig)
        app = build_web_app(
            config=rig.config,
            auth=rig.auth,
            channel=WebChannel(FakeHeartbeat()),
            clock=rig.clock,
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
                ledger=ledger,
                log_dir=tmp_path,
            ),
        )
        attempt = make_attempt(
            succeeded=False, failure_reason="timeout PRIVATE with key", model="PRIVATE model"
        )
        first_attempt = rig.clock.now()
        ledger.record("planner", [attempt, attempt, make_attempt()])
        rig.timeline.append(
            "reply_delivery_failed",
            "PRIVATE chat",
            ActorType.SYSTEM,
            metadata={"channel": "PRIVATE channel", "reason": "PRIVATE reason"},
        )
        (tmp_path / "aureus.log").write_text(
            line("connection to PRIVATE sender 123"), encoding="utf-8"
        )
        rig.clock.advance(timedelta(minutes=1))
        last_attempt = rig.clock.now()
        ledger.record(
            "planner", [attempt, make_attempt(succeeded=False, failure_reason="authentication")]
        )
        with TestClient(app) as client:
            login(client, GOOD)
            endpoint = "/api/monitor/issues"
            response = client.get(endpoint)
            assert response.status_code == 200, response.text
            assert (
                "PRIVATE" not in response.text and "123" not in response.json()["items"][0]["title"]
            )
            result = response.json()
            assert result["window"] == {
                "hours": 24,
                "from": (last_attempt - timedelta(hours=24)).isoformat(),
                "to": last_attempt.isoformat(),
            }
            assert result["enabled"] and result["log_readable"] and not result["truncated"]
            items = result["items"]
            assert len(items) == 4 and all(row["samples"] == [] for row in items)
            repeated = next(row for row in items if row["count"] == 3)
            assert repeated["first_seen"] == first_attempt.isoformat()
            assert repeated["last_seen"] == last_attempt.isoformat()
            assert repeated["category"] == "请求超时"
            only = client.get(endpoint, params={"level": "error", "source": "channel"}).json()[
                "items"
            ]
            assert [row["title"] for row in only] == ["回复投递失败"]
            assert client.get(endpoint, params={"limit": 1}).json()["truncated"]
            rig.clock.advance(timedelta(hours=2))
            assert client.get(endpoint, params={"hours": 1}).json()["items"] == []
            assert client.get(endpoint, params={"hours": 2}).status_code == 422
            assert client.post(endpoint).status_code == 405
    finally:
        ledger.close()
        rig.close()
