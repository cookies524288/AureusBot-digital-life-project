"""Web API tests for persistent memo CRUD, CSRF checks, and overview projection (D501)."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.agenda.memos import MAX_MEMO_CONTENT, MemoStore
from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.core.migrations import prepare_database
from aureus.heartbeat.live import LiveEventHub
from aureus.heartbeat.memo_runtime import MemoOperation, MemoRuntime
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
    live.subscribe(
        lambda event: (
            events.append(str(event.data["section"])) if event.topic == "console" else None
        )
    )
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
        assert listed.json() == {
            "enabled": True,
            "max_items": 2,
            "over_capacity": False,
            "items": [],
        }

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
        assert first.json()["revision"] == 1
        first_id = first.json()["id"]
        clock.advance(timedelta(minutes=1))
        second = client.post("/api/memos", json={"content": "第二条"})
        assert second.status_code == 201
        second_id = second.json()["id"]
        clock.advance(timedelta(minutes=1))

        # Editing first bumps updated_at so second becomes LRU.
        updated = client.patch(
            f"/api/memos/{first_id}", json={"content": "第一条已更新", "revision": 1}
        )
        assert updated.status_code == 200
        assert updated.json()["content"] == "第一条已更新"
        assert updated.json()["revision"] == 2
        clock.advance(timedelta(minutes=1))

        third = client.post("/api/memos", json={"content": "第三条"})
        assert third.status_code == 201
        third_id = third.json()["id"]

        items = client.get("/api/memos").json()["items"]
        assert [item["id"] for item in items] == [third_id, first_id]

        overview = client.get("/api/overview").json()
        assert overview["memos_enabled"] is True
        assert overview["memos_max_items"] == 2 and not overview["memos_over_capacity"]
        assert overview["memos"] == items == [third.json(), updated.json()]

        assert (
            client.patch("/api/memos/999", json={"content": "缺失", "revision": 1}).status_code
            == 404
        )
        assert client.delete("/api/memos/999?revision=1").status_code == 404
        assert client.delete(f"/api/memos/{second_id}?revision=1").status_code == 404

        removed = client.delete(f"/api/memos/{first_id}?revision=2")
        assert removed.status_code == 204
        assert removed.content == b""
        assert client.delete(f"/api/memos/{first_id}?revision=2").status_code == 404
        assert [item["id"] for item in client.get("/api/memos").json()["items"]] == [third_id]
        assert events == ["memos"] * 5
    finally:
        client.close()
        timeline.close()
        sessions.close()


@pytest.mark.parametrize(
    ("endpoint", "field"), [("/api/memos", "items"), ("/api/overview", "memos")]
)
def test_first_web_read_keeps_overflow_and_reports_pause(
    tmp_path: Path, endpoint: str, field: str
) -> None:
    client, _store, clock, events, sessions, timeline = _make_rig(tmp_path, max_items=20)
    try:
        database = AureusPaths(tmp_path / "memo-home").database_file
        original = MemoStore(database, clock, max_items=30)
        rows = [original.add_memo(str(n)) for n in range(30)]
        events.clear()
        response = client.get(endpoint)
        assert response.status_code == 200
        data = response.json()
        prefix = "" if field == "items" else "memos_"
        assert data[prefix + "max_items"] == 20 and data[prefix + "over_capacity"] is True
        assert [item["id"] for item in data[field]] == [row.id for row in reversed(rows)]
        blocked = client.post("/api/memos", json={"content": "超额"})
        assert (
            blocked.status_code == 409 and blocked.json()["detail"]["code"] == "memo_over_capacity"
        )
        assert original.list_memos() == tuple(reversed(rows))
        assert events == []
        assert (
            client.patch("/api/memos/1", json={"content": "更新", "revision": 1}).status_code == 200
        )
        for row in rows[-10:]:
            assert client.delete(f"/api/memos/{row.id}?revision=1").status_code == 204
        assert client.get(endpoint).json()[prefix + "over_capacity"] is False
        assert client.post("/api/memos", json={"content": "恢复"}).status_code == 201
        assert len(original.list_memos()) == 20 and events == ["memos"] * 12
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
        assert listed.json() == {
            "enabled": False,
            "max_items": 2,
            "over_capacity": False,
            "items": [],
        }
        assert client.post("/api/memos", json={"content": "新增"}).status_code == 409
        response = client.patch("/api/memos/1", json={"content": "修改", "revision": 1})
        assert response.status_code == 409 and response.json()["detail"] == "备忘录当前未开启。"
        assert client.delete("/api/memos/1?revision=1").status_code == 409
        overview = client.get("/api/overview").json()
        assert overview["memos_enabled"] is False
        assert overview["memos_max_items"] == 2 and not overview["memos_over_capacity"]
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
        assert (
            rig.client.patch("/api/memos/1", json={"content": "变更", "revision": 1}).status_code
            == 401
        )
        assert rig.client.delete("/api/memos/1?revision=1").status_code == 401
    finally:
        rig.close()


def test_invalid_revision_cannot_disclose_or_modify_a_memo(tmp_path: Path) -> None:
    client, store, _, events, sessions, timeline = _make_rig(tmp_path)
    try:
        saved = store.add_memo("现有记录")
        path = f"/api/memos/{saved.id}"
        for fields in (
            {},
            *({"revision": value} for value in (True, "1", 1.0, 0, -1, None, 2**63)),
        ):
            rejected = client.patch(path, json={"content": "改写", **fields})
            assert rejected.status_code == 422 and "刷新" in rejected.text
        for query in ("", "revision=1&revision=1", "revision=1.0", "revision=0", "revision=true"):
            rejected = client.delete(f"{path}?{query}")
            assert rejected.status_code == 422 and "刷新" in rejected.text
        headers = {"Origin": "https://evil.example"}
        for denied in (
            client.patch(path, json={"content": "改写", "revision": 2}, headers=headers),
            client.delete(f"{path}?revision=2", headers=headers),
        ):
            assert denied.status_code == 403 and saved.content not in denied.text
        assert store.list_memos() == (saved,)
        assert events == []
    finally:
        client.close()
        timeline.close()
        sessions.close()


def test_web_and_tool_reject_stale_updates_and_deletes_in_both_orders(tmp_path: Path) -> None:
    client, store, _, events, sessions, timeline = _make_rig(tmp_path)
    try:
        runtime = MemoRuntime(store, on_change=lambda: events.append("tool"))
        first = client.post("/api/memos", json={"content": "初稿"}).json()
        path = f"/api/memos/{first['id']}"
        result = asyncio.run(
            runtime.operate(
                MemoOperation(action="update", memo_id=first["id"], content="工具改写", revision=1),
                lambda: True,
            )
        )
        assert "revision=2" in result
        current = client.get("/api/overview").json()["memos"][0]
        assert current["content"] == "工具改写" and current["revision"] == 2
        for stale in (
            client.patch(path, json={"content": "旧页面", "revision": 1}),
            client.delete(f"{path}?revision=1"),
        ):
            assert stale.status_code == 409
            detail = stale.json()["detail"]
            assert detail["code"] == "memo_revision_conflict" and "核对" in detail["message"]
            assert detail["current"] == current
        assert events == ["memos", "tool"]
        latest = client.patch(path, json={"content": "新页面", "revision": 2})
        assert latest.status_code == 200 and latest.json()["revision"] == 3
        for operation in (
            MemoOperation(action="update", memo_id=first["id"], content="旧工具", revision=2),
            MemoOperation(action="delete", memo_id=first["id"], revision=2),
        ):
            rejected = asyncio.run(runtime.operate(operation, lambda: True))
            assert "list" in rejected and "判断" in rejected
        assert client.get("/api/memos").json()["items"] == [latest.json()]
        assert events == ["memos", "tool", "memos"]
    finally:
        client.close()
        timeline.close()
        sessions.close()
