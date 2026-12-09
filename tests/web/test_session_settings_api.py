"""会话规则通过已认证的维护者接口管理。"""

import threading
from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command

from aureus.channels import WebChannel
from aureus.common import HeartbeatConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.session_notes import SessionSettingsStore
from aureus.web.core_bridge import CoreBridge
from aureus.web.server import create_app
from tests.web.test_core_bridge import CoreLoop
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, login, set_password


def test_session_settings_crud_and_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "aureus.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0011_session_learning_switch")
    rig = Rig(tmp_path)
    writer = DatabaseWriteQueue(path)
    store = SessionSettingsStore(path, rig.clock, HeartbeatConfig(), writer, rig.timeline)
    core = CoreLoop().start()
    callback_threads: list[int] = []
    store.on_change = lambda *_: callback_threads.append(threading.get_ident())
    rig.app = create_app(
        bridge=CoreBridge(core.loop),
        config=rig.config,
        auth=rig.auth,
        sessions=rig.sessions,
        channel=WebChannel(FakeHeartbeat()),
        timeline=rig.timeline,
        session_settings=store,
        live_events=rig.live,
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
            response = client.post(
                endpoint + "/notes", headers=origin, json={"content": "人工笔记"}
            )
            assert response.status_code == 200
            note = f"{endpoint}/notes/{response.json()['id']}"
            assert client.put(note, headers=origin, json={"content": "更新"}).status_code == 200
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
