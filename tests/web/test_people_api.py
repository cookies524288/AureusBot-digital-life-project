"""临时人物库验证维护者人际接口与实际特别关心事件。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from aureus.channels import WebChannel
from aureus.common.sqlite import open_connection
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.timeline import TimelineQuery
from aureus.web.server import create_app
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def test_people_routes_authentication_groups_and_special_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path)
    path = tmp_path / "aureus.db"
    people = PeopleDirectory(path, rig.clock)
    people.open()
    try:
        owner = people.ensure_user("主人", [("test", "local")])
        robot = people.meet("qq", "bot")
        contact = people.meet("qq", "human")
        people.mark_robot(robot.id, by="maintainer", verified=True, reason="不应输出的调试原因")
        attention = InboxAttention(
            InboxStore(path, rig.clock),
            rig.timeline,
            people,
            [],
            enabled=True,
            read_limit=20,
            clock=rig.clock,
            residence_seconds=0,
            mention_pull_enabled=True,
        )
        rig.app = create_app(
            config=rig.config,
            auth=rig.auth,
            sessions=rig.sessions,
            channel=WebChannel(FakeHeartbeat()),
            timeline=rig.timeline,
            resource_people=people,
            people_attention=attention,
        )
        url = f"/api/people/{contact.id}/special"
        with rig.client() as client:
            assert client.get("/api/people/overview").status_code == 401
            assert client.post(url, json={"special": True}).status_code == 401
            login(client)
            assert client.get("/api/people/overview").status_code == 403
            set_password(rig)
            login(client, GOOD)
            assert (
                client.post(
                    url, json={"special": True}, headers={"Origin": "https://other.test"}
                ).status_code
                == 403
            )
            origin = {"Origin": "http://testserver"}
            assert client.post(url, json={"special": True}, headers=origin).json()["changed"]
            response = client.get("/api/people/overview")
            assert "不应输出" not in response.text
            data = response.json()
            assert {row["person_id"] for row in data["special"]} == {owner.id, contact.id}
            assert [row["person_id"] for row in data["robots"]] == [robot.id]
            assert data["robots"][0]["robot_verified"] and not data["others"]
            assert (
                client.post(
                    f"/api/people/{owner.id}/special", json={"special": False}, headers=origin
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/people/{robot.id}/special", json={"special": True}, headers=origin
                ).status_code
                == 409
            )
            assert client.get(f"/api/people/{contact.id}").json()["special"]
            robot_url = f"/api/people/{contact.id}/robot"
            assert client.post(robot_url, json={"robot": True}).status_code == 403
            with closing(open_connection(path)) as conn, conn:
                conn.execute(
                    "CREATE TRIGGER fail_audit BEFORE INSERT ON timeline "
                    "WHEN NEW.event_type='special_contact_changed' "
                    "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
                )
            with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
                client.post(robot_url, json={"robot": True}, headers=origin)
            assert not people.is_robot(contact.id) and contact.id in attention.special_ids()
            assert not rig.timeline.query(TimelineQuery(event_type="robot_mark_changed"))
            with closing(open_connection(path)) as conn, conn:
                conn.execute("DROP TRIGGER fail_audit")
            assert client.post(
                robot_url, json={"robot": True, "verified": True}, headers=origin
            ).json()["changed"]
            assert people.is_robot(contact.id) and contact.id not in attention.special_ids()
            [change] = rig.timeline.query(TimelineQuery(event_type="robot_mark_changed"))
            assert change.metadata["by"] == "maintainer" and change.metadata["verified"] is True
            assert client.post(robot_url, json={"robot": False}, headers=origin).json()["changed"]
            assert client.post(url, json={"special": True}, headers=origin).json()["changed"]
            assert client.post(
                "/api/people/robots",
                json={"platform": "test", "account_id": "synthetic-bot", "verified": True},
                headers=origin,
            ).json()["changed"]
            added = people.find("test", "synthetic-bot")
            assert added and people.robot_marks()[added.id].verified
            assert (
                client.post(
                    "/api/people/robots",
                    json={"platform": "test", "account_id": "local", "verified": True},
                    headers=origin,
                ).status_code
                == 409
            )
            assert client.post(url, json={"special": False}, headers=origin).json()["changed"]
            assert not attention.special_ids()
            info = HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE,
                source_key="person",
                subject_key="key",
                account=("qq", "human"),
                impression="原始档案正文",
            )
            snapshot = HistoricalRecord(
                instance="test",
                kind=HistoricalKind.PROFILE_SNAPSHOT,
                source_key="snapshot",
                subject_key="key",
                summary="已授权摘要",
                occurred_at=rig.clock.now().timestamp(),
                evidence=["原始证据"],
            )
            people.publish_history([info, snapshot])
            endpoints = ("/api/people/overview", f"/api/people/{contact.id}")
            for endpoint in endpoints:
                content = client.get(endpoint).text
                assert (
                    "已授权摘要" in content
                    and "原始证据" not in content
                    and "原始档案正文" not in content
                )
            with closing(open_connection(path)) as conn, conn:
                conn.execute(
                    "UPDATE people_history SET bundle_disabled=1 WHERE source_key='snapshot'"
                )
            for endpoint in endpoints:
                assert "已授权摘要" not in client.get(endpoint).text
            with closing(open_connection(path)) as conn, conn:
                conn.execute("UPDATE people_history SET bundle_disabled=0")
                conn.execute("DELETE FROM historical_person_keys WHERE person_key='key'")
            for endpoint in endpoints:
                assert "已授权摘要" not in client.get(endpoint).text

            def revoked(_person_id: int) -> list[str]:
                rig.sessions.revoke_all()
                return ["已失权的结果"]

            monkeypatch.setattr(people, "visible_profile_sections", revoked)
            for endpoint in endpoints:
                login(client, GOOD)
                response = client.get(endpoint)
                assert response.status_code == 401 and "已失权" not in response.text
    finally:
        people.close()
        rig.close()
