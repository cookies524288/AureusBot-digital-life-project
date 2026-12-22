"""用真实目录、配置和浏览器验证检修调优；不调用模型。"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import AureusPaths, MemoryConfig, RuntimeConfig, WebConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import HistoricalMemory, MemorySource, parse_delta
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.config_files import ConfigService
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.web.app_builder import build_web_app
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import FAST_HASHER, GOOD, FakeHeartbeat

ENDPOINT = "/api/resources/memory/recall-tuning"


@dataclass
class TuningService:
    app: FastAPI
    config: ConfigService
    allowed: set[ConversationKey]
    first: str
    second: str


@pytest.fixture
def tuning(tmp_path: Path, rig: Rig) -> Iterator[TuningService]:
    allowed: set[ConversationKey] = set()
    rig.source.allows = allowed.__contains__
    rig.index.summary_scope_allowed = rig.source.allows_scope
    sources: list[str] = []
    for number, area in enumerate(("东", "西", "无权", "撤回"), start=301):
        recipient = str(number)
        key = ConversationKey("qq", "100", "group", recipient)
        message = f"tune-{recipient}"
        allowed.add(key)
        value = f"晴桂巷{area}段"
        original = f"不要展示合成原始对话：我住在{value}。"
        rig.add(message, original, recipient=recipient)
        rig.add(f"context-{recipient}", "合成上下文", recipient=recipient)
        window = rig.window()
        delta = parse_delta(_answer(value, original, message=message), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        [hit] = rig.index.search(["晴桂巷"], (), 1, summary_scope=window.scope)
        assert hit.source is not None
        sources.append(hit.source.encode())
        if area == "无权":
            allowed.remove(key)
        elif area == "撤回":
            rig.inbox.mark_recalled(key, message)
        rig.clock.advance(timedelta(seconds=1))
    assert (
        rig.index.publish(
            [
                HistoricalMemory(
                    MemorySource("imported", "memory", "fact_claims", (1,)), "迁入晴桂巷"
                )
            ]
        )
        == 1
    )

    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    config = ConfigService(paths, RuntimeConfig(memory=MemoryConfig(query_default_limit=1)))
    web = WebConfig()
    sessions = SessionStore(rig.path, rig.clock, web.session_days)
    timeline = TimelineDatabase(rig.path, rig.clock)
    sessions.open()
    timeline.open()
    passwords = PasswordStore(paths.web_password_file, FAST_HASHER)
    passwords.set_password(GOOD)
    try:
        app = build_web_app(
            config=web,
            auth=WebAuth(passwords, sessions, LoginLimiter(web, rig.clock)),
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=timeline,
                inbox_store=rig.inbox,
                resource_memory=rig.index,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=allowed.__contains__,
                config_service=config,
            ),
        )
        yield TuningService(app, config, allowed, sources[0], sources[1])
    finally:
        sessions.close()
        timeline.close()


def test_recall_tuning_catalog_counts_only_current_authorized_summary_facts(
    tuning: TuningService,
) -> None:
    with TestClient(tuning.app, client=("127.0.0.1", 50000)) as client:
        endpoint = ENDPOINT + "/samples"
        assert client.get(endpoint).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        for offset, key, area in ((0, tuning.second, "西"), (1, tuning.first, "东")):
            response = client.get(endpoint, params={"q": "晴桂巷", "offset": offset, "limit": 1})
            assert response.is_success and response.headers["cache-control"] == "no-store"
            assert response.json() == {
                "items": [{"key": key, "text": f"阿青：居住地点是晴桂巷{area}段。"}],
                "total": 2,
            }
        tuning.allowed.remove(ConversationKey("qq", "100", "group", "301"))
        assert client.get(endpoint, params={"q": "晴桂巷", "offset": 1}).json() == {
            "items": [],
            "total": 1,
        }
        empty = client.get(endpoint, params={"q": "无权"})
        assert empty.json() == {"items": [], "total": 0}
        assert not tuning.config.paths.runtime_config_file.exists()
