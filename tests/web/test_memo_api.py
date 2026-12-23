"""Web API tests for persistent memo CRUD, CSRF checks, and overview projection (D501)."""

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.agenda.memos import MAX_MEMO_CONTENT, MemoStore
from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.core.migrations import prepare_database
from aureus.heartbeat.live import LiveEventHub
from aureus.timeline import TimelineDatabase
from aureus.web.auth import LoginLimiter, PasswordStore, WebAuth
from aureus.web.server import create_app
from aureus.web.session import SessionStore
from tests.web.test_timeline_api import NOW, FakeHeartbeat, Rig


def _make_rig(
    tmp_path: Path, *, enabled: bool = True, max_items: int = 2
) -> tuple[TestClient, MemoStore, ManualClock, list[str], SessionStore, TimelineDatabase]:
    clock = ManualClock(NOW)
    paths = AureusPaths(tmp_path / "memo-home")
    prepare_database(paths, clock)
    store = MemoStore(paths.database_file, clock, enabled=enabled, max_items=max_items)
    sessions = SessionStore(paths.database_file, clock, 7)
    sessions.open()
    timeline = TimelineDatabase(paths.database_file, clock)
    timeline.open()
    passwords = PasswordStore(paths.web_password_file)
    passwords.set_password("secret-pass")
    auth = WebAuth(passwords, sessions, LoginLimiter(WebConfig(), clock))
    events: list[str] = []
    live = LiveEventHub()
    live.subscribe(lambda event: events.append(str(event.topic)))
    heartbeat = FakeHeartbeat()
    app = create_app(
        config=WebConfig(),
        auth=auth,
        sessions=sessions,
        channel=WebChannel(heartbeat),
        timeline=timeline,
        heartbeat=heartbeat,
        clock=clock,
        memos=store,
        live_events=live,
    )
    client = TestClient(
        app,
        base_url="http://localhost:8000",
        headers={"Origin": "http://localhost:8000"},
    )
    assert client.post("/api/login", json={"password": "secret-pass"}).status_code == 200
    return client, store, clock, events, sessions, timeline


def test_memo_crud_lru_eviction_and_overview_projection(tmp_path: Path) -> None:
    client, _store, clock, events, sessions, timeline = _make_rig(tmp_path, max_items=2)
    try:
        listed = client.get("/api/memos")
        assert listed.status_code == 200
        assert listed.json() == {"enabled": True, "max_items": 2, "items": []}

        # Cross-origin mutation rejected.
        forbidden = client.post(
            "/api/memos",
            json={"content": "跨域"},
            headers={"Origin": "https://evil.example"},
        )
        assert forbidden.status_code == 403

        # Blank and overlong rejected.
        assert client.post("/api/memos", json={"content": "   "}).status_code == 422
        assert (
            client.post("/api/memos", json={"content": "x" * (MAX_MEMO_CONTENT + 1)}).status_code
            == 422
        )

        first = client.post("/api/memos", json={"content": "第一条"})
        assert first.status_code == 201
        first_id = first.json()["id"]
        clock.advance(timedelta(minutes=1))
        second = client.post("/api/memos", json={"content": "第二条"})
        assert second.status_code == 201
        second_id = second.json()["id"]
        clock.advance(timedelta(minutes=1))

        # Editing first bumps updated_at so second becomes LRU.
        updated = client.patch(f"/api/memos/{first_id}", json={"content": "第一条已更新"})
        assert updated.status_code == 200
        assert updated.json()["content"] == "第一条已更新"
        clock.advance(timedelta(minutes=1))

        third = client.post("/api/memos", json={"content": "第三条"})
        assert third.status_code == 201
        third_id = third.json()["id"]

        items = client.get("/api/memos").json()["items"]
        assert [item["id"] for item in items] == [third_id, first_id]

        overview = client.get("/api/overview").json()
        assert overview["memos_enabled"] is True
        assert [item["id"] for item in overview["memos"]] == [third_id, first_id]

        assert client.patch("/api/memos/999", json={"content": "缺失"}).status_code == 404
        assert client.delete("/api/memos/999").status_code == 404
        assert client.delete(f"/api/memos/{second_id}").status_code == 404

        removed = client.delete(f"/api/memos/{first_id}")
        assert removed.status_code == 204
        assert [item["id"] for item in client.get("/api/memos").json()["items"]] == [third_id]
        assert "console" in events
    finally:
        client.close()
        timeline.close()
        sessions.close()


@pytest.mark.parametrize(
    ("endpoint", "field"), [("/api/memos", "items"), ("/api/overview", "memos")]
)
def test_first_web_read_prunes_after_capacity_reduction(
    tmp_path: Path, endpoint: str, field: str
) -> None:
    client, _store, clock, events, sessions, timeline = _make_rig(tmp_path, max_items=2)
    try:
        database = AureusPaths(tmp_path / "memo-home").database_file
        original = MemoStore(database, clock, max_items=3)
        first, second, third = (original.add_memo(title) for title in ("一", "二", "三"))
        assert original.list_memos() == (third, second, first)
        events.clear()
        response = client.get(endpoint)
        assert response.status_code == 200
        assert [item["id"] for item in response.json()[field]] == [third.id, second.id]
        assert original.list_memos() == (third, second)
        assert "console" not in events
    finally:
        client.close()
        timeline.close()
        sessions.close()


def test_memo_routes_report_disabled_state(tmp_path: Path) -> None:
    client, _store, clock, _events, sessions, timeline = _make_rig(tmp_path, enabled=False)
    try:
        database = AureusPaths(tmp_path / "memo-home").database_file
        original = MemoStore(database, clock, max_items=3)
        first, second, third = (original.add_memo(title) for title in ("一", "二", "三"))
        listed = client.get("/api/memos")
        assert listed.status_code == 200
        assert listed.json() == {"enabled": False, "max_items": 2, "items": []}
        assert client.post("/api/memos", json={"content": "新增"}).status_code == 409
        assert client.patch("/api/memos/1", json={"content": "修改"}).status_code == 409
        assert client.delete("/api/memos/1").status_code == 409
        overview = client.get("/api/overview").json()
        assert overview["memos_enabled"] is False
        assert overview["memos"] == []
        assert original.list_memos() == (third, second, first)
    finally:
        client.close()
        timeline.close()
        sessions.close()


def test_memo_routes_require_login(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    try:
        assert rig.client.get("/api/memos").status_code == 401
        assert rig.client.post("/api/memos", json={"content": "未登录"}).status_code == 401
    finally:
        rig.close()
