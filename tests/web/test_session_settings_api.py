"""会话规则通过已认证的维护者接口管理。"""

import threading
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command

from aureus.channels import WebChannel
from aureus.common import HeartbeatConfig, LanguageConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import TOPIC_INBOX, LiveEvent
from aureus.heartbeat.session_notes import SessionSettings, SessionSettingsStore
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.core_bridge import CoreBridge
from tests.web.app_builder import build_web_app
from tests.web.test_core_bridge import CoreLoop
from tests.web.test_expression_vector_api import VectorRig
from tests.web.test_expression_workbench_alias_api import _add_source
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def test_session_settings_crud_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "aureus.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    rig = Rig(tmp_path)
    writer = DatabaseWriteQueue(path)
    store = SessionSettingsStore(path, rig.clock, HeartbeatConfig(), writer, rig.timeline)
    core = CoreLoop().start()
    callback_threads: list[int] = []
    store.on_change = lambda *_: callback_threads.append(threading.get_ident())
    rig.app = build_web_app(
        bridge=CoreBridge(core.loop),
        config=rig.config,
        auth=rig.auth,
        channel=WebChannel(FakeHeartbeat()),
        live_hub=rig.live,
        stores=WebStoreDeps(
            session_store=rig.sessions,
            timeline_db=rig.timeline,
            session_settings=store,
        ),
    )
    scope = ConversationKey("qq", "bot", "group", "test").language_scope_key()
    endpoint = "/api/sessions/" + quote(scope, safe="")
    settings = {"enabled": False, "manual_prompt": "固定规则", "notes_locked": True}
    origin = {"Origin": "http://testserver"}
    try:
        with rig.client() as client:
            assert client.get(endpoint + "/settings").status_code == 401
            set_password(rig)
            login(client, GOOD)
            assert client.put(endpoint + "/settings", json=settings).status_code == 403
            response = client.put(endpoint + "/settings", headers=origin, json=settings)
            assert response.status_code == 200 and not store.enabled(scope)
            assert callback_threads == [core.thread.ident]
            stale = dict(settings, expected={**settings, "notes_locked": False})
            assert client.put(endpoint + "/settings", headers=origin, json=stale).status_code == 409
            assert callback_threads == [core.thread.ident]
            confirmed = dict(settings, expected=settings, notes_locked=False)
            assert (
                client.put(endpoint + "/settings", headers=origin, json=confirmed).status_code
                == 200
            )
            assert not store.snapshot(scope)[0].notes_locked
            confirmed = dict(settings, expected={**settings, "notes_locked": False})
            assert (
                client.put(endpoint + "/settings", headers=origin, json=confirmed).status_code
                == 200
            )
            assert store.snapshot(scope)[0].notes_locked
            assert response.json()["moderation"] == "off"
            grant = {"level": "mute", "expected": "off"}
            url = endpoint + "/moderation"
            assert client.put(url, json=grant).status_code == 403
            assert client.put(url, headers=origin, json=grant).json()["moderation"] == "mute"
            assert client.put(url, headers=origin, json=grant).status_code == 409
            other = ConversationKey("qq", "bot", "group", "other").language_scope_key()
            assert store.moderation(other) == "off"
            assert client.put(endpoint + "/settings", headers=origin, json=settings).is_success
            reopened = SessionSettingsStore(
                path, rig.clock, HeartbeatConfig(), writer, rig.timeline
            )
            assert reopened.moderation(scope) == "mute"
            private = ConversationKey("qq", "bot", "private", "test").language_scope_key()
            assert (
                client.put(
                    "/api/sessions/" + quote(private, safe="") + "/moderation",
                    headers=origin,
                    json=grant,
                ).status_code
                == 422
            )
            response = client.post(
                endpoint + "/notes", headers=origin, json={"content": "人工笔记"}
            )
            assert response.status_code == 200
            note = f"{endpoint}/notes/{response.json()['id']}"
            edit = {"content": "更新", "expected_content": "人工笔记"}
            assert client.put(note, headers=origin, json=edit).status_code == 200
            assert client.put(note, headers=origin, json=edit).status_code == 409
            assert "固定规则" in store.prompt(scope) and "更新" in store.prompt(scope)
            audit_id = client.get(endpoint + "/settings").json()["audit"][0]["id"]
            assert (
                client.post(
                    endpoint + "/notes/rollback", headers=origin, json={"audit_id": audit_id}
                ).status_code
                == 200
            )
            assert client.get(endpoint + "/settings").json()["notes"][0]["content"] == "人工笔记"
            assert client.delete(note, headers=origin).status_code == 200
            assert not client.get(endpoint + "/settings").json()["notes"]
    finally:
        core.close()
        writer.close()
        rig.close()


def test_learning_patch_only_changes_selected_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "aureus.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    rig = VectorRig(tmp_path)
    qq = _add_source(rig, "example")
    scope = qq.language_scope_key()
    rig.language.set_learning_source_filter(lambda key: key != scope)
    writer = DatabaseWriteQueue(path)
    core = CoreLoop().start()
    store = SessionSettingsStore(path, rig.web.clock, HeartbeatConfig(), writer, rig.web.timeline)
    changes: list[tuple[str, SessionSettings, int]] = []
    store.on_change = lambda key, settings: changes.append((key, settings, threading.get_ident()))
    events: list[LiveEvent] = []
    rig.web.live.subscribe(events.append)
    rig.web.app = build_web_app(
        bridge=CoreBridge(core.loop),
        config=rig.web.config,
        auth=rig.web.auth,
        channel=WebChannel(FakeHeartbeat()),
        live_hub=rig.web.live,
        stores=WebStoreDeps(
            session_store=rig.web.sessions,
            timeline_db=rig.web.timeline,
            session_settings=store,
            resource_language=rig.language,
            inbox_store=rig.inbox,
        ),
        services=WebServiceDeps(
            allows_inbox_conversation=rig.allowed.__contains__,
            learning_language_config=LanguageConfig(recall_enabled=True),
        ),
    )
    endpoint = f"/api/sessions/{quote(scope, safe='')}/settings"
    origin = {"Origin": "http://testserver"}
    opt_in = {"learning_enabled": True}
    try:
        with rig.web.client() as client:
            assert client.patch(endpoint, headers=origin, json=opt_in).status_code == 401
            login(client, GOOD)
            assert client.patch(endpoint, json=opt_in).status_code == 403
            for invalid in ({}, {"learning_enabled": 1}, {**opt_in, "enabled": True}):
                assert client.patch(endpoint, headers=origin, json=invalid).status_code == 422
            invalid_key = "/api/sessions/not-a-scope/settings"
            assert client.patch(invalid_key, headers=origin, json=opt_in).status_code == 422
            assert not changes and not store.has_learning_sessions()

            before = SessionSettings(enabled=False, manual_prompt="固定规则", notes_locked=True)
            client.put(endpoint, headers=origin, json=asdict(before)).raise_for_status()
            events.clear()
            result = client.patch(endpoint, headers=origin, json=opt_in).raise_for_status()
            assert result.json() == opt_in
            expected = SessionSettings(False, "固定规则", True, True)
            assert changes[-1] == (scope, expected, core.thread.ident)
            assert events == [
                LiveEvent(TOPIC_INBOX, {"conversation": asdict(qq), "session_settings": True})
            ]
            assert store.snapshot(scope)[0] == expected
            assert not store.enabled(scope)
            assert store.learning_enabled(scope)
            stale = client.patch(
                endpoint, headers=origin, json={"learning_enabled": False, "expected": False}
            )
            assert stale.status_code == 409 and store.learning_enabled(scope)

            for kind in ("expression", "jargon"):
                rows = client.get(f"/api/webui/{kind}/chats").raise_for_status().json()["data"]
                chats = {row["platform"]: row for row in rows}
                assert chats["qq"]["settings_scope"] == scope
                assert chats["qq"]["learning_enabled"] is True
                assert chats["qq"]["enable_learning"] is False
                assert chats["qq"]["use_expression"] is True
                for platform in ("web", "terminal"):
                    assert (
                        chats[platform]["settings_scope"] == f'["{platform}","","local","local",""]'
                    )
                    assert chats[platform]["learning_enabled"] is False

            web = quote(chats["web"]["settings_scope"], safe="")
            client.patch(
                f"/api/sessions/{web}/settings", headers=origin, json=opt_in
            ).raise_for_status()
            client.patch(
                endpoint, headers=origin, json={"learning_enabled": False}
            ).raise_for_status()
            reopened = SessionSettingsStore(
                path, rig.web.clock, HeartbeatConfig(), writer, rig.web.timeline
            )
            assert reopened.snapshot(scope)[0] == before
            assert reopened.learning_enabled('["web","local"]')
            assert not reopened.learning_enabled('["terminal","local"]')
            assert not reopened.learning_enabled(scope)
    finally:
        core.close()
        writer.close()
        rig.web.close()
