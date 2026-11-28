"""临时人物库验证维护者人际接口与实际特别关心事件。"""

from pathlib import Path

from aureus.channels import WebChannel
from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.people import PeopleDirectory
from aureus.web.server import create_app
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def test_people_routes_authentication_groups_and_special_updates(tmp_path: Path) -> None:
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
            assert client.post(url, json={"special": False}, headers=origin).json()["changed"]
            assert not attention.special_ids()
    finally:
        people.close()
        rig.close()
