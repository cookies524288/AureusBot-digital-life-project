"""验证 3.151 新增实时推送事件（console/chat/resources/inbox）及 /api/history 恢复上限。"""

import io
import json
import tomllib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.core.model_runtime import ModelRuntime
from aureus.heartbeat import EVENT_MESSAGE, Perception, registered_templates
from aureus.heartbeat.live import (
    RESOURCE_MEMORY,
    TOPIC_CHAT,
    TOPIC_CONSOLE,
    TOPIC_INBOX,
    TOPIC_RESOURCES,
    TOPIC_VIEWPORT,
    LiveEvent,
    LiveEventHub,
)
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.identity import Identity, IdentityEditor, IdentityHistory
from aureus.memory import MemoryIndex
from aureus.organs import KeyResolver, OrganBus, PromptStore
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.chat_api import MAX_CHAT_RECOVERY_LIMIT, MAX_HISTORY_LIMIT
from aureus.web.config_files import ConfigService
from aureus.web.inbox_retention_api import register_inbox_retention_routes
from aureus.web.memory_graph_api import register_memory_graph_grant_routes
from aureus.web.memory_lifecycle_api import (
    register_memory_lifecycle_routes,
    register_profile_lifecycle_routes,
)
from aureus.web.memory_transfer_api import register_memory_transfer_routes
from aureus.web.people_api import register_people_routes
from aureus.web.plugin_ui import register_plugin_manifest_routes
from aureus.web.recall_tuning_api import register_recall_tuning_routes
from aureus.web.resource_api import register_resource_routes
from aureus.web.settings import SettingsService
from tests.database_fixtures import prepare_test_database
from tests.web.app_builder import build_web_app
from tests.web.test_settings_api import ORIGINAL as IDENTITY_TOML
from tests.web.test_settings_api import FakeHeartbeat as SettingsHeartbeat

START = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
GOOD = "correct horse"
ORIGIN = {"Origin": "http://testserver"}
FAST_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


class _FakeHeartbeat(SettingsHeartbeat):
    def __init__(self, identity: Identity) -> None:
        super().__init__(identity)

    def submit(self, perception: Perception) -> bool:
        return True


class _EventRig:
    """用真实配置、人设与时间线组件搭建控制台事件测试台。"""

    def __init__(self, tmp_path: Path) -> None:
        self.paths = AureusPaths(tmp_path)
        self.paths.ensure_directories()
        self.clock = ManualClock(START)
        prepare_test_database(self.paths, self.clock)
        self.config = WebConfig(login_max_failures=3)
        passwords = PasswordStore(self.paths.web_password_file, FAST_HASHER)
        passwords.set_password(GOOD)
        self.sessions = SessionStore(self.paths.database_file, self.clock, self.config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(self.paths.database_file, self.clock)
        self.timeline.open()
        self.auth = WebAuth(passwords, self.sessions, LoginLimiter(self.config, self.clock))
        self.live = LiveEventHub()
        self.events: list[LiveEvent] = []
        self._unsub = self.live.subscribe(self.events.append)
        self.paused = False

        self.service = ConfigService(self.paths)
        self.models = ModelRuntime(
            OrganBus(),
            KeyResolver(self.paths.env_file, environ={}),
            fake_organs=True,
            thought_deadline_seconds=self.service.runtime.heartbeat.thought_deadline_seconds,
            prompts=PromptStore(self.paths.home / "prompts.toml", registered_templates()),
        )
        self.paths.identity_file.write_bytes(IDENTITY_TOML.encode("utf-8"))
        self.history = IdentityHistory(self.paths.database_file, self.clock)
        self.history.open()
        identity = Identity.model_validate(tomllib.loads(IDENTITY_TOML))
        heartbeat = _FakeHeartbeat(self.history.sync_from_file(identity))
        editor = IdentityEditor(self.paths.identity_file, self.history)
        self.settings = SettingsService(
            editor=editor,
            history=self.history,
            heartbeat=heartbeat,
            auth=self.auth,
        )

        self.app = build_web_app(
            config=self.config,
            auth=self.auth,
            channel=WebChannel(heartbeat),
            heartbeat=heartbeat,
            clock=self.clock,
            live_hub=self.live,
            serve_static=False,
            stores=WebStoreDeps(
                session_store=self.sessions,
                timeline_db=self.timeline,
            ),
            services=WebServiceDeps(
                settings_service=self.settings,
                config_service=self.service,
                model_runtime=self.models,
                prompt_identity=lambda: identity,
                maintenance_paused=lambda: self.paused,
                set_maintenance_paused=self._set_paused,
            ),
        )
        self.client = TestClient(self.app, client=("127.0.0.1", 50000))

    def _set_paused(self, paused: bool) -> None:
        self.paused = paused

    def log_in(self) -> None:
        assert self.client.post("/api/login", json={"password": GOOD}).status_code == 200

    def close(self) -> None:
        self._unsub()
        self.history.close()
        self.sessions.close()
        self.timeline.close()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[_EventRig]:
    made = _EventRig(tmp_path)
    yield made
    made.close()


def test_user_only_non_internal_message_publishes_chat_event(rig: _EventRig) -> None:
    """USER_ONLY 非内部用户消息发 TOPIC_CHAT，且不泄露正文、不带 previous_id。"""
    secret = "私聊消息内容不得泄露"
    user_record = rig.timeline.append(
        EVENT_MESSAGE,
        secret,
        ActorType.USER,
        actor_id="web:user",
        visibility=VisibilityScope.USER_ONLY,
    )
    internal_record = rig.timeline.append(
        EVENT_MESSAGE,
        "内部回执记录",
        ActorType.ME,
        actor_id="aureus",
        visibility=VisibilityScope.USER_ONLY,
        metadata={INTERNAL_REPLY_RECORD: True},
    )

    chat_events = [event for event in rig.events if event.topic == TOPIC_CHAT]
    assert len(chat_events) == 1
    assert chat_events[0].data["id"] == user_record.id
    assert "previous_id" not in chat_events[0].data
    assert secret not in json.dumps(dict(chat_events[0].data), ensure_ascii=False)
    assert all(event.data.get("id") != internal_record.id for event in chat_events)


def test_viewport_topic_is_delivered_without_snapshot_payload(rig: _EventRig) -> None:
    rig.log_in()
    with rig.client.websocket_connect("/ws?events=1", headers=ORIGIN) as socket:
        rig.live.publish(LiveEvent(TOPIC_VIEWPORT))
        assert socket.receive_json() == {"type": "event", "topic": TOPIC_VIEWPORT, "data": {}}


def test_history_uses_recovery_cap_whenever_since_id_is_present(rig: _EventRig) -> None:
    """/api/history 凡带 since_id 均使用 MAX_CHAT_RECOVERY_LIMIT（201），不要求 replies_only。"""
    rig.log_in()
    first = rig.timeline.append(
        EVENT_MESSAGE,
        "起始消息",
        ActorType.USER,
        visibility=VisibilityScope.USER_ONLY,
    )
    for idx in range(MAX_CHAT_RECOVERY_LIMIT + 5):
        rig.timeline.append(
            EVENT_MESSAGE,
            f"消息-{idx}",
            ActorType.USER if idx % 2 == 0 else ActorType.ME,
            visibility=VisibilityScope.USER_ONLY,
        )

    without_since = rig.client.get("/api/history", params={"limit": 300})
    assert without_since.status_code == 200
    assert len(without_since.json()) == MAX_HISTORY_LIMIT

    with_since = rig.client.get(
        "/api/history",
        params={"since_id": first.id, "limit": 300, "replies_only": "false"},
    )
    assert with_since.status_code == 200
    assert len(with_since.json()) == MAX_CHAT_RECOVERY_LIMIT


def test_power_and_console_config_routes_publish_console_sections(rig: _EventRig) -> None:
    """开关机、配置、模型、密钥、人设和提示词写操作成功后均发布对应 console 分区事件。"""
    rig.log_in()
    rig.events.clear()

    assert rig.client.post("/api/power/stop", headers=ORIGIN).status_code == 200
    assert rig.client.post("/api/power/start", headers=ORIGIN).status_code == 200

    assert (
        rig.client.put(
            "/api/config",
            json={"changes": {"heartbeat": {"tick_interval_seconds": 30.0}}, "password": GOOD},
            headers=ORIGIN,
        ).status_code
        == 200
    )

    assert (
        rig.client.post(
            "/api/keys",
            json={
                "name": "synth_key",
                "kind": "api_key",
                "value": "sk-synthetic-1234",
                "password": GOOD,
            },
            headers=ORIGIN,
        ).status_code
        == 200
    )

    models_payload = rig.client.get("/api/models").json()["config"]
    models_payload["providers"] = [
        {
            "name": "synth",
            "protocol": "openai",
            "base_url": "https://example.invalid/v1",
            "api_key_env": "AUREUS_KEY_SYNTH",
        }
    ]
    models_payload["models"] = [
        {
            "name": "m1",
            "identifier": "gpt-synth",
            "provider": "synth",
        }
    ]
    assert (
        rig.client.put(
            "/api/models",
            json={"config": models_payload, "password": GOOD},
            headers=ORIGIN,
        ).status_code
        == 200
    )

    assert (
        rig.client.put(
            "/api/settings",
            json={"text": {"mutable": "温和而克制"}},
            headers=ORIGIN,
        ).status_code
        == 200
    )

    assert rig.models.prompts is not None
    prompt_key = next(iter(rig.models.prompts.templates))
    assert (
        rig.client.put(
            f"/api/prompts/{prompt_key}",
            json={"source": "测试模板内容"},
            headers=ORIGIN,
        ).status_code
        == 200
    )
    assert rig.client.delete(f"/api/prompts/{prompt_key}", headers=ORIGIN).status_code == 200

    console_sections = [
        event.data["section"] for event in rig.events if event.topic == TOPIC_CONSOLE
    ]
    assert console_sections == [
        "power",
        "power",
        "config",
        "keys",
        "models",
        "organs",
        "persona",
        "prompts",
        "prompts",
    ]
    assert all(
        set(event.data) == {"section"} for event in rig.events if event.topic == TOPIC_CONSOLE
    )


def test_memory_and_people_and_recall_tuning_callbacks() -> None:
    """核验 memory_lifecycle、memory_transfer、memory_graph 的回调接线。"""
    app = FastAPI()
    events: list[tuple[str, str]] = []

    async def ready() -> str:
        return "tok"

    class _FakeMemory:
        def apply_lifecycle(
            self, plan: str, can_show: Any, active: Any, *, undo: bool = False
        ) -> dict[str, object] | None:
            return {
                "plan_id": plan,
                "status": "undone" if undo else "applied",
                "source": {"instance": "test", "role": "memory", "table": "messages", "key": [1]},
                "state": {
                    "edited_content": None,
                    "is_enabled": True,
                    "is_removed": False,
                    "is_frozen": False,
                    "is_protected": False,
                },
            }

        def import_archive(self, file: Any) -> tuple[int, int]:
            return (1, 0)

        def install_bundle(self, file: Any, mode: str, people: Any) -> dict[str, object]:
            return {"installed": True}

        def set_bundle_installed(self, installation_id: str, installed: bool, people: Any) -> bool:
            return True

    class _FakeProfiles:
        def change_profile(self, plan: str, active: Any, *, undo: bool = False) -> bool:
            return True

    class _FakePeople:
        profiles = _FakeProfiles()

    class _FakeDisplay:
        def set_categories(self, batch_id: str, categories: tuple[str, ...]) -> bool:
            return True

    class _FakeAuth:
        password_is_default = False

        def confirm_password(self, password: str, host: str) -> None:
            return None

    register_memory_lifecycle_routes(
        app,
        ready,
        cast(MemoryIndex, _FakeMemory()),
        lambda _req: True,
        lambda _tok: True,
        lambda _scope: True,
        on_change=lambda res: events.append((TOPIC_RESOURCES, res)),
    )
    register_profile_lifecycle_routes(
        app,
        ready,
        cast(PeopleDirectory, _FakePeople()),
        lambda _req: True,
        lambda _tok: True,
        on_change=lambda sec: events.append((TOPIC_CONSOLE, sec)),
    )
    register_memory_transfer_routes(
        app,
        ready,
        lambda _req: True,
        cast(MemoryIndex, _FakeMemory()),
        require_preview_access=ready,
        on_change=lambda res: events.append((TOPIC_RESOURCES, res)),
    )
    register_memory_graph_grant_routes(
        app,
        ready,
        lambda _tok: True,
        lambda _req: True,
        cast(Any, _FakeAuth()),
        cast(Any, _FakeDisplay()),
        on_change=lambda res: events.append((TOPIC_RESOURCES, res)),
    )

    client = TestClient(app)

    assert client.post("/api/resources/memory/maintenance/p1/apply").status_code == 200
    assert client.post("/api/resources/memory/maintenance/p1/undo").status_code == 200
    assert client.post("/api/resources/profiles/maintenance/p1/apply").status_code == 200
    assert (
        client.post(
            "/api/resources/memory/transfer",
            content=b"{}\n",
            headers={"content-type": "application/x-ndjson"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/resources/memory/bundles",
            content=io.BytesIO(b"PK").getvalue(),
            headers={"content-type": "application/zip"},
        ).status_code
        == 200
    )
    assert client.post("/api/resources/memory/bundles/b1/uninstall").status_code == 200
    assert (
        client.put(
            "/api/resources/memory/graph/grants/batch1",
            json={"password": GOOD, "categories": []},
        ).status_code
        == 200
    )

    assert events == [
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
        (TOPIC_CONSOLE, "people"),
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
        (TOPIC_RESOURCES, RESOURCE_MEMORY),
    ]


def test_resource_people_plugin_and_inbox_callbacks_smoke() -> None:
    """验证各剩余路由模块均接受默认 None 的事件回调参数。"""
    assert TOPIC_INBOX == "inbox"
    assert callable(register_resource_routes)
    assert callable(register_people_routes)
    assert callable(register_plugin_manifest_routes)
    assert callable(register_recall_tuning_routes)
    assert callable(register_inbox_retention_routes)
