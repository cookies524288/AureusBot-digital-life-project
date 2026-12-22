"""D202：网页接收慢时补发 resync、暂停恢复发布 resync、服务端 ping。

用 Starlette 的测试客户端，不开真实端口；数据都是合成的，不联网、不花钱。
ping 间隔改成很短的真实时间，避免测试真的等 30 秒。
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat import Perception
from aureus.heartbeat.live import (
    TOPIC_RESYNC,
    TOPIC_TIMELINE,
    LiveEvent,
    LiveEventHub,
)
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, chat_socket
from aureus.web.app_context import WebStoreDeps
from tests.web.app_builder import build_web_app

START = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
GOOD = "correct horse"
FAST_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
SAME_ORIGIN = {"origin": "http://testserver"}


class QuietHeartbeat:
    """只接住网页来信；这些用例不发送聊天消息。"""

    def submit(self, perception: Perception) -> bool:
        return True


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.clock = ManualClock(START)
        self.config = WebConfig()
        self.passwords = PasswordStore(tmp_path / "web_password.json", FAST_HASHER)
        self.passwords.set_password(GOOD)
        self.sessions = SessionStore(tmp_path / "aureus.db", self.clock, self.config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(tmp_path / "aureus.db", self.clock)
        self.timeline.open()
        self.live = LiveEventHub()
        auth = WebAuth(self.passwords, self.sessions, LoginLimiter(self.config, self.clock))
        app = build_web_app(
            config=self.config,
            auth=auth,
            channel=WebChannel(QuietHeartbeat()),
            live_hub=self.live,
            stores=WebStoreDeps(
                session_store=self.sessions,
                timeline_db=self.timeline,
            ),
        )
        self.client = TestClient(app, client=("127.0.0.1", 50000))

    def log_in(self) -> None:
        response = self.client.post("/api/login", json={"password": GOOD})
        assert response.status_code == 200

    def close(self) -> None:
        self.sessions.close()
        self.timeline.close()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    made = Rig(tmp_path)
    yield made
    made.close()


def test_ws_dropped_event_sends_resync(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """队列放不下事件时改发一次 resync，多处丢弃也只合并成一条。"""
    monkeypatch.setattr(chat_socket, "OUTBOX_LIMIT", 2)
    monkeypatch.setattr(chat_socket, "LIVE_OUTBOX_RESERVE", 1)
    rig.log_in()
    with (
        rig.client as client,
        client.websocket_connect("/ws?events=1", headers=SAME_ORIGIN) as socket,
    ):
        assert client.portal is not None

        def publish_many() -> None:
            for identifier in range(10):
                rig.live.publish(LiveEvent(TOPIC_TIMELINE, {"id": identifier}))

        client.portal.call(publish_many)
        first = socket.receive_json()
        second = socket.receive_json()

    assert [first["topic"], second["topic"]] == [TOPIC_TIMELINE, TOPIC_RESYNC]
    assert first["data"] == {"id": 0}
    assert second == {"type": "event", "topic": TOPIC_RESYNC, "data": {}}


def test_live_hub_resume_publishes_resync() -> None:
    """暂停期间的事件不补发，恢复时只发一条 resync，让网页自己补拉。"""
    hub = LiveEventHub()
    received: list[LiveEvent] = []
    hub.subscribe(received.append)
    hub.pause()
    hub.publish(LiveEvent(TOPIC_TIMELINE, {"id": 1}))
    assert received == []
    hub.resume()
    assert [event.topic for event in received] == [TOPIC_RESYNC]
    hub.resume()
    assert len(received) == 1


def test_ws_server_ping_interval(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """订阅了事件的连接会定期收到 ping；ping 不带数据，也不触发页面刷新。"""
    monkeypatch.setattr(chat_socket, "WS_PING_INTERVAL_SECONDS", 0.05)
    rig.log_in()
    with rig.client.websocket_connect("/ws?events=1", headers=SAME_ORIGIN) as socket:
        message = socket.receive_json()

    assert message == {"type": "event", "topic": "ping", "data": {}}
