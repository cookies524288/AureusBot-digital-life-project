"""临时人物库验证维护者人际接口与实际特别关心事件。"""

import sqlite3
from collections.abc import Iterator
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

ORIGIN = {"Origin": "http://testserver"}


def people_app(rig: Rig, people: PeopleDirectory | None, attention: InboxAttention | None) -> None:
    rig.app = create_app(
        config=rig.config,
        auth=rig.auth,
        sessions=rig.sessions,
        channel=WebChannel(FakeHeartbeat()),
        timeline=rig.timeline,
        resource_people=people,
        people_attention=attention,
    )


@pytest.fixture
def people_rig(tmp_path: Path) -> Iterator[tuple[Rig, PeopleDirectory]]:
    rig = Rig(tmp_path)
    path = tmp_path / "aureus.db"
    people = PeopleDirectory(path, rig.clock)
    people.open()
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
    people_app(rig, people, attention)
    try:
        yield rig, people
    finally:
        people.close()
        rig.close()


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


def test_people_account_links_require_ready_same_origin_session(
    people_rig: tuple[Rig, PeopleDirectory],
) -> None:
    rig, people = people_rig
    contact = people.meet("qq", "100")
    url = f"/api/people/{contact.id}/links"
    account = {"platform": "wechat", "account_id": "200"}
    with rig.client() as client:
        assert client.post(url, json=account, headers=ORIGIN).status_code == 401
        assert client.delete(url, params=account, headers=ORIGIN).status_code == 401
        login(client)
        assert client.post(url, json=account, headers=ORIGIN).status_code == 403
        assert client.delete(url, params=account, headers=ORIGIN).status_code == 403
        set_password(rig)
        login(client, GOOD)
        foreign = {"Origin": "https://other.test"}
        assert client.post(url, json=account, headers=foreign).status_code == 403
        assert client.delete(url, params=account, headers=foreign).status_code == 403
        for invalid in (
            {"platform": " ", "account_id": "200"},
            {"platform": "qq", "account_id": "2" * 201},
            {"platform": "q" * 65, "account_id": "200"},
        ):
            assert client.post(url, json=invalid, headers=ORIGIN).status_code == 422
            assert client.delete(url, params=invalid, headers=ORIGIN).status_code == 422
        assert (
            client.post(url, json={**account, "account_id": 200}, headers=ORIGIN).status_code == 422
        )
        assert client.delete(url, params={"platform": "wechat"}, headers=ORIGIN).status_code == 422
    assert not people.person_account_links(contact.id)
    assert people.find("wechat", "200") is None


@pytest.mark.parametrize("mount_people", [False, True])
def test_people_account_link_operations_require_both_services(
    people_rig: tuple[Rig, PeopleDirectory], mount_people: bool
) -> None:
    rig, people = people_rig
    contact = people.meet("qq", "100")
    people_app(rig, people if mount_people else None, None)
    set_password(rig)
    account = {"platform": "wechat", "account_id": "200"}
    url = f"/api/people/{contact.id}/links"
    with rig.client() as client:
        login(client, GOOD)
        assert client.post(url, json=account, headers=ORIGIN).status_code == 409
        assert client.delete(url, params=account, headers=ORIGIN).status_code == 409
        assert client.get(f"/api/people/{contact.id}").status_code == (200 if mount_people else 409)
    assert people.find("wechat", "200") is None


def test_people_account_link_detail_and_idempotent_split(
    people_rig: tuple[Rig, PeopleDirectory],
) -> None:
    rig, people = people_rig
    contact = people.meet("qq", "100")
    owner = people.ensure_user("主人", [("qq", "owner")])
    people.mark_robot(contact.id, by="maintainer", verified=True, reason="仅供测试")
    set_password(rig)
    url = f"/api/people/{contact.id}/links"
    account = {"platform": " wechat ", "account_id": " 200 "}
    with rig.client() as client:
        login(client, GOOD)
        assert client.get(f"/api/people/{contact.id}").json()["links"] == []
        assert client.post(url, json=account, headers=ORIGIN).json() == {
            "changed": True,
            "reason": "已建立人物关联。",
        }
        assert client.post(url, json=account, headers=ORIGIN).json() == {"changed": False}
        assert client.post(
            url, json={"platform": "qq", "account_id": "100"}, headers=ORIGIN
        ).json() == {"changed": False}
        linked = people.find("wechat", "200")
        assert linked is not None and not linked.is_user
        assert people.accounts_of(contact.id) == [("qq", "100")]
        assert not people.is_robot(linked.id)
        detail = client.get(f"/api/people/{contact.id}").json()
        assert detail["linked_persons"] == [
            {"person_id": linked.id, "name": linked.name, "accounts": [["wechat", "200"]]}
        ]
        edge = {
            "platform": "wechat",
            "account_id": "200",
            "owner_person_id": linked.id,
            "owner_name": linked.name,
        }
        assert detail["links"] == [{**edge, "direction": "outgoing"}]
        linked_url = f"/api/people/{linked.id}"
        assert client.get(linked_url).json()["links"] == [{**edge, "direction": "incoming"}]
        [card] = client.get("/api/people/overview").json()["robots"]
        assert (card["account_count"], card["platform_count"]) == (2, 2)

        owner_account = {"platform": "qq", "account_id": "owner"}
        for endpoint, data in (
            (url, owner_account),
            (f"/api/people/{owner.id}/links", account),
            ("/api/people/9999/links", account),
        ):
            assert client.post(endpoint, json=data, headers=ORIGIN).status_code == 409
            assert client.delete(endpoint, params=data, headers=ORIGIN).status_code == 409
        assert client.delete(f"{linked_url}/links", params=account, headers=ORIGIN).json() == {
            "changed": True,
            "reason": "已拆分人物关联。",
        }
        assert client.delete(url, params=account, headers=ORIGIN).json() == {"changed": False}
        assert client.get(linked_url).json()["linked_persons"] == []
        assert people.find("wechat", "200") == linked


def test_people_account_split_never_guesses_between_incoming_edges(
    people_rig: tuple[Rig, PeopleDirectory],
) -> None:
    rig, people = people_rig
    first = people.meet("qq", "100")
    second = people.meet("qq", "101")
    owner = people.meet("wechat", "200")
    unrelated = people.meet("qq", "102")
    assert people.link_person_account(first.id, "wechat", "200")
    assert people.link_person_account(second.id, "wechat", "200")
    set_password(rig)
    account = {"platform": "wechat", "account_id": "200"}
    with rig.client() as client:
        login(client, GOOD)
        response = client.delete(f"/api/people/{owner.id}/links", params=account, headers=ORIGIN)
        assert response.status_code == 409 and "多条关联" in response.json()["detail"]
        assert {link.target_person_id for link in people.person_account_links(owner.id)} == {
            first.id,
            second.id,
        }
        assert client.delete(
            f"/api/people/{unrelated.id}/links", params=account, headers=ORIGIN
        ).json() == {"changed": False}
        assert client.delete(
            f"/api/people/{first.id}/links", params=account, headers=ORIGIN
        ).json()["changed"]
        assert people.linked_person_ids(first.id) == (first.id,)
        assert people.linked_person_ids(owner.id) == (second.id, owner.id)


def test_people_account_link_audit_failure_preserves_state(
    tmp_path: Path,
    people_rig: tuple[Rig, PeopleDirectory],
) -> None:
    rig, people = people_rig
    target = people.meet("qq", "100")
    owner = people.meet("wechat", "200")
    assert people.link_person_account(target.id, "wechat", "200")
    with closing(open_connection(tmp_path / "aureus.db")) as conn, conn:
        conn.execute(
            "CREATE TRIGGER fail_link_audit BEFORE INSERT ON people_account_merges "
            "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END"
        )
    set_password(rig)
    url = f"/api/people/{target.id}/links"
    with rig.client() as client:
        login(client, GOOD)
        add = client.post(url, json={"platform": "line", "account_id": "300"}, headers=ORIGIN)
        split = client.delete(
            url, params={"platform": "wechat", "account_id": "200"}, headers=ORIGIN
        )
        for response in (add, split):
            assert response.status_code == 409 and "没有修改" in response.json()["detail"]
            assert "synthetic failure" not in response.text
    assert people.find("line", "300") is None
    assert people.linked_person_ids(target.id) == (target.id, owner.id)
