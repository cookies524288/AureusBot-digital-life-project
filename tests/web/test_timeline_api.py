"""时间线和总览接口：假时钟、真数据库，不开网络端口（D84）。"""

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event, get_ident

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from aureus import __version__
from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.common.sqlite import write_transaction
from aureus.core import CognitiveState
from aureus.heartbeat import EVENT_REPLY_REFERENCE, Perception, recent_dialogue
from aureus.heartbeat.events import (
    EVENT_BACKGROUND_IMAGES,
    EVENT_CONTEXT_TRIMMED,
    EVENT_INNER_MONOLOGUE,
    EVENT_JUDGMENT,
    EVENT_RECALL_FEEDBACK,
    EVENT_RECALL_REPLY_DELIVERED,
    EVENT_REPLY_DELIVERED,
)
from aureus.heartbeat.heartbeat_observation import VitalSignsReading
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import LiveEventHub
from aureus.heartbeat.pseudo_cli import PseudoCliSnapshot
from aureus.heartbeat.reply_records import INTERNAL_REPLY_RECORD
from aureus.heartbeat.round_trace import BackgroundImageTrace
from aureus.people import AccountLink, PeopleDirectory
from aureus.timeline import (
    ActorType,
    TimelineDatabase,
    TimelineQuery,
    TimelineRecord,
    VisibilityScope,
)
from aureus.timeline import database as timeline_module
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import (
    WebAppContext,
    WebCoreDeps,
    WebFeatureFlags,
    WebServiceDeps,
    WebStoreDeps,
)
from aureus.web.config_files import ConfigService
from aureus.web.core_bridge import Bridge, CoreBusy, CoreNotRunning, CoreTimeout, SameLoopBridge
from aureus.web.server import create_app_from_context

NOW = datetime(2026, 11, 21, 12, tzinfo=UTC)
GOOD = "correct horse"
FAST_HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


class CountingBridge(SameLoopBridge):
    def __init__(self) -> None:
        self.reads: list[str] = []

    async def call[Result](
        self, factory: Callable[[], Awaitable[Result]], *, timeout: float | None = None, name: str
    ) -> Result:
        self.reads.append(name)
        return await super().call(factory, timeout=timeout, name=name)

    async def run[Result](
        self, function: Callable[[], Result], *, timeout: float | None = None, name: str
    ) -> Result:
        self.reads.append(name)
        return await super().run(function, timeout=timeout, name=name)


class FakeHeartbeat:
    replying_conversation: ConversationKey | None = None
    replying_web = False

    def is_replying_to(
        self,
        *,
        conversation: ConversationKey | None = None,
        web_visibility: VisibilityScope | None = None,
    ) -> bool:
        if conversation is not None:
            return conversation == self.replying_conversation
        return self.replying_web and web_visibility is VisibilityScope.USER_ONLY

    def __init__(self) -> None:
        self.cognitive_state: CognitiveState | None = None
        self.is_thinking = False
        self.limit = 2
        self.maintenance_paused = False
        self.summaries: dict[str, str] = {}
        self.focus: tuple[int, int | None] | None = None
        self.capacity: int | None = None
        self.vital_signs_value: VitalSignsReading | None = None
        self.pseudo_snapshot: PseudoCliSnapshot | None = None
        self.pseudo_memory: dict[str, object] = {
            "summary": "",
            "items": [],
            "activities": [],
            "monologues": [],
        }

    def pseudo_cli_snapshot(self):
        return self.pseudo_snapshot

    def pseudo_cli_image(self, image_ref: str) -> None:
        return None

    async def selected_timeline_record(self, identifier: int) -> TimelineRecord | None:
        return None

    async def pseudo_cli_memory_snapshot(self, before: str | None = None) -> dict[str, object]:
        return self.pseudo_memory

    def vital_signs(self) -> VitalSignsReading | None:
        return self.vital_signs_value

    def set_maintenance_paused(self, paused: bool) -> None:
        self.maintenance_paused = paused

    def submit(self, perception: Perception) -> bool:
        return True

    async def async_describe_state(self) -> str:
        return "测试状态"

    def memory_work_status(self, purpose: str = "summary") -> tuple[str, bool]:
        return ("维护暂停", False) if self.maintenance_paused else ("等待空闲", True)

    def context_message_limit(self) -> int:
        return self.limit

    async def working_memory_summaries(self) -> dict[str, str]:
        return self.summaries

    async def working_memory_focus(self) -> tuple[int, int | None] | None:
        return self.focus

    def working_memory_capacity(self) -> int | None:
        return self.capacity

    def live_round_snapshot(self, conversation: ConversationKey | None = None) -> dict | None:
        return None

    def live_background_image_snapshot(
        self, conversation: ConversationKey | None = None
    ) -> dict | None:
        return None


class Rig:
    def __init__(
        self,
        tmp_path: Path,
        *,
        password_set: bool = True,
        recall_feedback_enabled: bool = True,
        allows: Callable[[ConversationKey], bool] | None = None,
        scope_checker: bool = True,
        qq_link: AccountLink | None = None,
        bridge: Bridge | None = None,
        overview_snapshot_cache_enabled: bool | None = None,
        config: WebConfig | None = None,
        config_files: ConfigService | None = None,
    ) -> None:
        self.clock = ManualClock(NOW)
        self.heartbeat = FakeHeartbeat()
        self.channel = WebChannel(self.heartbeat)
        config = config or WebConfig()
        passwords = PasswordStore(tmp_path / "web_password.argon2", FAST_HASHER)
        if password_set:
            passwords.set_password(GOOD)
        self.sessions = SessionStore(tmp_path / "aureus.db", self.clock, config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(tmp_path / "aureus.db", self.clock)
        self.timeline.open()
        auth = WebAuth(passwords, self.sessions, LoginLimiter(config, self.clock))
        self.context = WebAppContext(
            core=WebCoreDeps(
                config=config,
                auth=auth,
                channel=self.channel,
                heartbeat=self.heartbeat,
                clock=self.clock,
                bridge=bridge if bridge is not None else SameLoopBridge(),
                live_hub=LiveEventHub(),
            ),
            stores=WebStoreDeps(timeline_db=self.timeline, session_store=self.sessions),
            services=WebServiceDeps(
                config_service=config_files,
                maintenance_paused=lambda: self.heartbeat.maintenance_paused,
                set_maintenance_paused=self.heartbeat.set_maintenance_paused,
                qq_link=qq_link,
                allows_inbox_conversation=(
                    (allows if allows is not None else lambda _key: True) if scope_checker else None
                ),
            ),
            flags=WebFeatureFlags.from_config(
                config,
                recall_feedback_enabled=recall_feedback_enabled,
                overview_snapshot_cache_enabled=overview_snapshot_cache_enabled,
            ),
        )
        app = create_app_from_context(self.context)
        self.client = TestClient(app, client=("127.0.0.1", 50000))

    def log_in(self, password: str = GOOD) -> None:
        assert self.client.post("/api/login", json={"password": password}).status_code == 200

    def close(self) -> None:
        self.sessions.close()
        self.timeline.close()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[Rig]:
    made = Rig(tmp_path)
    yield made
    made.close()


@pytest.mark.parametrize("path", ["/api/timeline", "/api/overview"])
def test_timeline_routes_require_login_and_a_changed_password(tmp_path: Path, path: str) -> None:
    rig = Rig(tmp_path, password_set=False)
    try:
        assert rig.client.get(path).status_code == 401
        rig.log_in("admin")
        assert rig.client.get(path).status_code == 403
    finally:
        rig.close()


@pytest.mark.parametrize("path", ["/api/timeline", "/api/overview"])
@pytest.mark.parametrize("working_memory", [False, True])
def test_timeline_routes_read_core_once_per_request(
    tmp_path: Path, path: str, working_memory: bool
) -> None:
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge)
    try:
        rig.log_in()
        earlier = rig.timeline.append(
            "message", "前一条合成消息", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        newest = rig.timeline.append(
            "message", "最新合成消息", ActorType.USER, visibility=VisibilityScope.USER_ONLY
        )
        reference = rig.timeline.append(EVENT_REPLY_REFERENCE, "合成建议", ActorType.ME)
        rig.heartbeat.summaries = {"all": "合成摘要"}
        rig.heartbeat.focus = (8, newest.id) if working_memory else None
        rig.heartbeat.capacity = 8 if working_memory else None
        response = rig.client.get(path, params={"limit": 1, "types": "message"})
        assert response.status_code == 200
        body = response.json()
        if path == "/api/timeline":
            assert body["context"] == (
                {"message_limit": 8, "boundary_id": newest.id, "working_memory": True}
                if working_memory
                else {"message_limit": 2, "boundary_id": earlier.id}
            )
            assert body["summary"] == {"all": "合成摘要"}
            assert [record["id"] for record in body["records"]] == [newest.id]
            assert body["next_before_id"] == newest.id
        else:
            assert body["working_memory_capacity"] == rig.heartbeat.capacity
            assert body["state_text"] == "测试状态"
            assert body["reply_reference"]["content"] == reference.content
        assert len(bridge.reads) == 1
    finally:
        rig.close()


def test_overview_snapshot_cache_reuses_only_approved_fields_and_rechecks_background(
    tmp_path: Path,
) -> None:
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        rig.heartbeat.is_thinking = True
        first = rig.client.get("/api/overview")
        assert first.status_code == 200
        first_body = first.json()
        assert first_body["thinking"] is True
        assert first_body["stale"] is False
        assert first_body["built_at"] == NOW.isoformat()
        assert bridge.reads == ["overview.read_core"]

        rig.heartbeat.is_thinking = False
        rig.heartbeat.cognitive_state = CognitiveState(current_task="安全停机")
        rig.heartbeat.async_describe_state = lambda: asyncio.sleep(0, result="急停中：合成原因。")
        rig.clock.advance(timedelta(seconds=4))
        second = rig.client.get("/api/overview")
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["thinking"] is True
        assert second_body["current_task"] == "安全停机"
        assert second_body["state_text"] == "急停中：合成原因。"
        assert second_body["built_at"] == first_body["built_at"]
        assert second_body["stale"] is True
        assert bridge.reads == ["overview.read_core", "overview.read_uncached_core"]
    finally:
        rig.close()


def test_overview_snapshot_cache_expires_at_five_seconds(tmp_path: Path) -> None:
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        rig.heartbeat.is_thinking = True
        first = rig.client.get("/api/overview").json()
        rig.clock.advance(timedelta(seconds=5))
        rig.heartbeat.is_thinking = False
        second = rig.client.get("/api/overview").json()
        assert first["thinking"] is True and second["thinking"] is False
        assert second["built_at"] == (NOW + timedelta(seconds=5)).isoformat()
        assert bridge.reads == ["overview.read_core", "overview.read_core"]
    finally:
        rig.close()


def test_overview_snapshot_cache_disabled_reads_every_request(tmp_path: Path) -> None:
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge, overview_snapshot_cache_enabled=False)
    try:
        rig.log_in()
        rig.heartbeat.is_thinking = True
        first = rig.client.get("/api/overview").json()
        rig.heartbeat.is_thinking = False
        rig.clock.advance(timedelta(seconds=1))
        second = rig.client.get("/api/overview").json()
        assert first["thinking"] is True and second["thinking"] is False
        assert first["built_at"] != second["built_at"]
        assert first["stale"] is second["stale"] is False
        assert bridge.reads == ["overview.read_core", "overview.read_core"]
    finally:
        rig.close()


def test_overview_snapshot_cache_uses_web_config_when_not_overridden(tmp_path: Path) -> None:
    bridge = CountingBridge()
    rig = Rig(
        tmp_path,
        bridge=bridge,
        config=WebConfig(overview_snapshot_cache_enabled=True),
    )
    try:
        rig.log_in()
        rig.heartbeat.is_thinking = True
        first = rig.client.get("/api/overview").json()
        rig.heartbeat.is_thinking = False
        rig.clock.advance(timedelta(seconds=1))
        second = rig.client.get("/api/overview").json()
        assert first["thinking"] is second["thinking"] is True
        assert first["built_at"] == second["built_at"]
        assert second["stale"] is True
        assert bridge.reads == ["overview.read_core", "overview.read_uncached_core"]
    finally:
        rig.close()


def test_overview_snapshot_cache_does_not_hide_uncached_bridge_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge, overview_snapshot_cache_enabled=True)
    try:
        rig.log_in()
        assert rig.client.get("/api/overview").status_code == 200

        def fail_background(_conversation: ConversationKey | None = None) -> dict[str, object]:
            raise RuntimeError("合成未缓存核心错误")

        monkeypatch.setattr(rig.heartbeat, "live_background_image_snapshot", fail_background)
        with pytest.raises(RuntimeError, match="合成未缓存核心错误"):
            rig.client.get("/api/overview")
    finally:
        rig.close()


@pytest.mark.parametrize("path", ["/api/timeline", "/api/overview"])
def test_timeline_routes_recheck_background_scope_after_core_await(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    key = ConversationKey("qq", "bot", "group", "group-id")
    allowed = {key}
    bridge = CountingBridge()
    rig = Rig(tmp_path, allows=allowed.__contains__, bridge=bridge)
    try:
        rig.log_in()
        monkeypatch.setattr(
            rig.heartbeat,
            "live_background_image_snapshot",
            lambda _conversation=None: {"conversation": asdict(key)},
        )
        params = {"conversation": json.dumps(asdict(key))} if path == "/api/timeline" else {}
        authorized = rig.client.get(path, params=params)
        assert authorized.status_code == 200
        assert authorized.json()["background_images_running"] is True
        assert len(bridge.reads) == 1

        async def revoke_while_reading_summary() -> dict[str, str]:
            await asyncio.sleep(0)
            allowed.clear()
            return {"all": "合成摘要"}

        async def revoke_while_reading_state() -> str:
            await asyncio.sleep(0)
            allowed.clear()
            return "测试状态"

        monkeypatch.setattr(rig.heartbeat, "working_memory_summaries", revoke_while_reading_summary)
        monkeypatch.setattr(rig.heartbeat, "async_describe_state", revoke_while_reading_state)
        response = rig.client.get(path, params=params)
        if path == "/api/timeline":
            assert response.status_code == 404
            assert response.json() == {"detail": "会话不可用。"}
        else:
            assert response.status_code == 200
            assert response.json()["state_text"] == "测试状态"
            assert "background_images_running" not in response.json()
        assert len(bridge.reads) == 2
    finally:
        rig.close()


@pytest.mark.parametrize(
    ("failure", "status"), [(CoreBusy, 503), (CoreNotRunning, 503), (CoreTimeout, 504)]
)
@pytest.mark.parametrize(
    ("path", "read"),
    [("/api/timeline", "working_memory_summaries"), ("/api/overview", "async_describe_state")],
)
def test_timeline_routes_propagate_bridge_errors(
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    read: str,
    failure: type[Exception],
    status: int,
) -> None:
    async def fail() -> None:
        raise failure("合成核心错误")

    rig.log_in()
    monkeypatch.setattr(rig.heartbeat, read, fail)
    response = rig.client.get(path)
    assert response.status_code == status
    assert set(response.json()) == {"detail"}


def test_recall_feedback_is_bound_to_a_delivered_reply_and_is_reversible(rig: Rig) -> None:
    visibility = VisibilityScope.GROUP
    evidence = rig.timeline.append("message", "合成依据", ActorType.USER, visibility=visibility)
    reference = f"timeline:{evidence.id}"
    reply = rig.timeline.append(
        "message",
        "合成回复",
        ActorType.ME,
        visibility=visibility,
        metadata={"recall_feedback_refs": [reference, "source:sample"]},
    )
    old = rig.timeline.append(
        "message",
        "旧回复",
        ActorType.ME,
        visibility=visibility,
        metadata={"recall_record_ids": [evidence.id]},
    )
    private = rig.timeline.append(
        "message",
        "私有记录",
        ActorType.ME,
        metadata={"recall_feedback_refs": [reference]},
    )
    path = f"/api/timeline/{reply.id}/recall-feedback"
    origin = {"origin": "http://testserver"}
    key = sha256(reference.encode()).hexdigest()
    payload = {"evidence_key": key, "rating": "useful"}
    assert rig.client.get(path).status_code == 401
    assert rig.client.patch(path, json=payload, headers=origin).status_code == 401
    rig.log_in()
    assert rig.client.get(path).status_code == 404
    assert rig.client.patch(path, json=payload, headers=origin).status_code == 404
    for target in (reply, old, private):
        rig.timeline.append(
            EVENT_RECALL_REPLY_DELIVERED,
            "合成回执",
            ActorType.SYSTEM,
            visibility=target.visibility,
            metadata={"reply_id": target.id, "segment": 1},
        )
    for target in (old, private):
        rejected = f"/api/timeline/{target.id}/recall-feedback"
        assert rig.client.get(rejected).status_code == 404
        assert rig.client.patch(rejected, json=payload, headers=origin).status_code == 404
    assert rig.client.patch(path, json=payload).status_code == 403
    unrelated = sha256(b"timeline:9999").hexdigest()
    assert (
        rig.client.patch(
            path,
            json={**payload, "evidence_key": unrelated},
            headers=origin,
        ).status_code
        == 404
    )
    assert rig.client.get(path).json() == [
        {"key": key, "label": f"时间线记录 #{evidence.id}", "rating": None},
        {
            "key": sha256(b"source:sample").hexdigest(),
            "label": f"记忆依据 · 编号 {sha256(b'sample').hexdigest()[:12]}",
            "rating": None,
        },
    ]
    for rating in (None, "useful", "useful", "not_useful", None, None):
        result = rig.client.patch(path, json={**payload, "rating": rating}, headers=origin)
        assert result.json() == {"rating": rating}
        assert rig.client.get(path).json()[0]["rating"] == rating
    history = rig.timeline.query(TimelineQuery(event_type=EVENT_RECALL_FEEDBACK))
    assert [record.metadata["rating"] for record in history] == ["useful", "not_useful", None]
    assert all(
        record.visibility is visibility and record.actor_type is ActorType.USER
        for record in history
    )
    assert rig.timeline.get(reply.id) == reply and rig.timeline.get(evidence.id) == evidence
    records = rig.client.get("/api/timeline").json()["records"]
    assert [item["id"] for item in records if item.get("recall_feedback_available")] == [reply.id]
    assert all("recall_feedback_refs" not in item["metadata"] for item in records)


def test_recall_feedback_switch_hides_controls_and_rejects_mutation(tmp_path: Path) -> None:
    rig = Rig(tmp_path, recall_feedback_enabled=False)
    try:
        visibility = VisibilityScope.USER_ONLY
        reply = rig.timeline.append(
            "message",
            "已有评价的回复",
            ActorType.ME,
            visibility=visibility,
            metadata={"recall_feedback_refs": ["timeline:42"]},
        )
        rig.timeline.append(
            EVENT_RECALL_REPLY_DELIVERED,
            "合成回执",
            ActorType.SYSTEM,
            visibility=visibility,
            metadata={"reply_id": reply.id, "segment": 1},
        )
        rig.log_in()
        path = f"/api/timeline/{reply.id}/recall-feedback"
        assert rig.client.get(path).status_code == 404
        assert (
            rig.client.patch(
                path,
                headers={"origin": "http://testserver"},
                json={"evidence_key": sha256(b"timeline:42").hexdigest(), "rating": "not_useful"},
            ).status_code
            == 404
        )
        [record] = rig.client.get("/api/timeline?types=message").json()["records"]
        assert "recall_feedback_available" not in record
    finally:
        rig.close()


@pytest.mark.asyncio
async def test_qq_link_confirmation_keeps_http_responsive_until_audit_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "aureus.db"
    clock = ManualClock(NOW)
    people = PeopleDirectory(database, clock)
    web_account = ("web", "local")
    links = AccountLink(people, clock, web_account, "qq", "9000")
    rig = Rig(tmp_path, qq_link=links)
    people.open()
    try:
        user = people.ensure_user("合成用户", [web_account])
        headers = {"Origin": "http://testserver"}
        transport = httpx.ASGITransport(app=rig.client.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            assert (await client.post("/api/login", json={"password": GOOD})).is_success
            query = TimelineQuery(event_type="account_linked")
            confirm_path = "/api/qq-link/confirm"
            assert (await client.post(confirm_path, headers=headers)).status_code == 409

            async def verify_challenge(account_id: str) -> dict[str, str]:
                challenge = await client.post(
                    "/api/qq-link", json={"account_id": account_id}, headers=headers
                )
                assert challenge.is_success
                assert links.receive(account_id, challenge.json()["command"], is_direct=True)

                return {"challenge_id": challenge.json()["challenge_id"]}

            reviewed = await verify_challenge("2000")
            assert (await client.post(confirm_path)).status_code == 403

            writing, held, release = Event(), Event(), Event()

            def hold_gate() -> None:
                assert writing.wait(timeout=3)
                with write_transaction(database, operation="test.http_timeline_holder"):
                    held.set()
                    release.wait(timeout=4)

            @contextmanager
            def trace_write(path: Path, *, operation: str) -> Iterator[sqlite3.Connection]:
                writing.set()
                assert held.wait(timeout=3)
                with write_transaction(path, operation=operation) as connection:
                    yield connection

            with monkeypatch.context() as patch:
                patch.setattr(timeline_module, "write_transaction", trace_write)
                holder = asyncio.create_task(asyncio.to_thread(hold_gate))
                confirmation = asyncio.create_task(
                    client.post(confirm_path, headers=headers, json=reviewed)
                )
                try:
                    assert await asyncio.to_thread(held.wait, 3)
                    assert (await asyncio.wait_for(client.get("/api/status"), 2)).is_success
                    assert not confirmation.done()
                    assert rig.timeline.query(query) == []
                finally:
                    release.set()
                    await asyncio.gather(holder, confirmation)
            response = confirmation.result()
            assert response.is_success and response.json() == {"account_id": "2000"}
            [event] = rig.timeline.query(query)
            assert event.actor_type is ActorType.USER
            assert event.visibility is VisibilityScope.USER_ONLY
            assert event.metadata == {"platform": "qq", "account_id": "2000"}

            with write_transaction(database, operation="test.reject_timeline") as connection:
                connection.execute("""
                    CREATE TRIGGER reject_fixture_timeline BEFORE INSERT ON timeline
                    BEGIN SELECT RAISE(ABORT, 'synthetic timeline failure'); END
                """)
            assert people.find("qq", "2000") == user
            reviewed = await verify_challenge("2001")
            failure = await client.post(confirm_path, headers=headers, json=reviewed)
            assert failure.status_code == 500
            assert rig.timeline.query(query) == [event]
            assert people.find("qq", "2001") == user
    finally:
        people.close()
        rig.close()


@pytest.mark.parametrize("path", ["/api/history", "/api/timeline", "/api/overview"])
def test_hot_timeline_reads_leave_the_request_thread(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    database_threads: list[int] = []
    original_query = rig.timeline.query

    def track_query(query: TimelineQuery) -> list[TimelineRecord]:
        database_threads.append(get_ident())
        return original_query(query)

    monkeypatch.setattr(rig.timeline, "query", track_query)
    with rig.client as client:
        rig.log_in()
        assert client.portal is not None
        request_thread = client.portal.call(get_ident)
        assert client.get(path).status_code == 200
    assert database_threads and all(thread != request_thread for thread in database_threads)


def test_timeline_filters_time_and_paginates_in_ascending_order(rig: Rig) -> None:
    rig.log_in()
    rig.timeline.append("message", "旧记录", ActorType.USER)
    rig.clock.advance(timedelta(hours=25))
    for _ in range(3):
        rig.timeline.append("message", "新记录", ActorType.USER)
    first = rig.client.get("/api/timeline?limit=2").json()
    assert [record["id"] for record in first["records"]] == [3, 4]
    assert first["next_before_id"] == 3
    second = rig.client.get("/api/timeline?limit=2&before_id=3").json()
    assert [record["id"] for record in second["records"]] == [2]
    assert second["next_before_id"] is None
    assert rig.client.get("/api/timeline?hours=26").json()["records"][0]["id"] == 1


def test_reply_pages_show_only_confirmed_segments_and_never_infer_legacy_rounds(rig: Rig) -> None:
    legacy = rig.timeline.append("message", "未标投递的历史回复", ActorType.ME)
    first = rig.timeline.append("message", "来源一", ActorType.USER)
    second = rig.timeline.append("message", "来源二", ActorType.USER)
    rig.timeline.append(
        "message",
        "确认段\n未确认段",
        ActorType.ME,
        metadata={"round_id": first.id, INTERNAL_REPLY_RECORD: True},
    )
    for round_id, text in ((first.id, "确认段"), (second.id, "另一轮"), (first.id, "后续确认段")):
        rig.timeline.append(
            EVENT_REPLY_DELIVERED,
            text,
            ActorType.ME,
            metadata={"round_id": round_id},
        )
    for _ in range(4):
        rig.timeline.append("message", "入站消息", ActorType.USER)

    path = "/api/timeline?types=reply_delivered&limit=2"
    assert rig.client.get(path).status_code == 401
    rig.log_in()
    latest = rig.client.get(path).json()
    previous = rig.client.get(f"{path}&before_id={latest['next_before_id']}").json()
    combined = previous["records"] + latest["records"]
    assert [record["round_id"] for record in combined] == [first.id, second.id, first.id]
    assert [record["content"] for record in combined] == ["确认段", "另一轮", "后续确认段"]
    all_records = rig.client.get("/api/timeline").json()["records"]
    assert all("未确认段" not in record["content"] for record in all_records)
    assert "round_id" not in next(record for record in all_records if record["id"] == legacy.id)


def test_power_requires_ready_and_same_origin_and_keeps_web_available(rig: Rig) -> None:
    origin = {"Origin": "http://testserver"}
    assert rig.client.post("/api/power/stop", headers=origin).status_code == 401
    rig.log_in()
    assert rig.client.post("/api/power/stop").status_code == 403
    assert rig.client.post("/api/power/stop", headers=origin).json() == {"maintenance_paused": True}
    rig.heartbeat.cognitive_state = CognitiveState(current_task="cancelled task")
    rig.heartbeat.is_thinking = True
    paused = rig.client.get("/api/overview").json()
    assert paused["maintenance_paused"] is True
    assert not paused["current_task"] and not paused["thinking"]
    assert rig.client.get("/api/timeline").status_code == 200
    assert rig.client.post("/api/power/start", headers=origin).json() == {
        "maintenance_paused": False
    }


def test_conversation_filter_keeps_only_that_chat_and_its_round_events(rig: Rig) -> None:
    rig.log_in()
    conversation = {
        "platform": "qq",
        "account_id": "10000",
        "kind": "group",
        "recipient_id": "20000",
    }
    chat_metadata = {
        "channel": "qq",
        "account_id": "10000",
        "message_type": "group",
        "recipient_id": "20000",
    }
    first = rig.timeline.append("message", "群里的来信", ActorType.USER, metadata=chat_metadata)
    other = rig.timeline.append(
        "message", "别的群来信", ActorType.USER, metadata={**chat_metadata, "recipient_id": "30000"}
    )
    rig.timeline.append(
        EVENT_JUDGMENT,
        "判断了刚收到的消息里的情绪。",
        ActorType.ME,
        metadata={"round_id": first.id, "in_reply_to": [first.id]},
    )
    rig.timeline.append(
        EVENT_REPLY_REFERENCE,
        "建议回复：打招呼",
        ActorType.ME,
        metadata={
            **chat_metadata,
            "round_id": first.id,
            "in_reply_to": [first.id],
            "actions": [{"action": "reply", "status": "completed", "reference": "回复参考"}],
        },
    )
    reply = rig.timeline.append(
        "message",
        "回复正文",
        ActorType.ME,
        metadata={**chat_metadata, "round_id": first.id, INTERNAL_REPLY_RECORD: True},
    )
    rig.timeline.append(
        EVENT_REPLY_DELIVERED,
        "回复正文",
        ActorType.ME,
        metadata={"channel": "qq", "round_id": first.id, "reply_id": reply.id, "segment": 1},
    )
    rig.timeline.append(
        EVENT_JUDGMENT, "别的群的判断", ActorType.ME, metadata={"round_id": other.id}
    )
    records = rig.client.get(
        "/api/timeline", params={"conversation": json.dumps(conversation)}
    ).json()["records"]
    assert [record["content"] for record in records] == [
        "群里的来信",
        "判断了刚收到的消息里的情绪。",
        "建议回复：打招呼",
        "回复正文",
    ]
    assert [record.get("round_id") for record in records] == [None, first.id, first.id, first.id]
    assert all("别的群" not in record["content"] for record in records)
    unfiltered = rig.client.get("/api/timeline").json()["records"]
    assert [record["content"] for record in unfiltered] == [
        "群里的来信",
        "别的群来信",
        "判断了刚收到的消息里的情绪。",
        "建议回复：打招呼",
        "回复正文",
        "别的群的判断",
    ]


@pytest.mark.parametrize(
    "value", ["不是 JSON", "[]", '{"platform":"qq"}', '{"platform":"qq","account_id":""}']
)
def test_conversation_filter_rejects_malformed_values(rig: Rig, value: str) -> None:
    rig.log_in()
    response = rig.client.get("/api/timeline", params={"conversation": value})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


def test_media_attempt_history_matches_live_fields_and_hides_internal_sources(rig: Rig) -> None:
    rig.log_in()
    public = {
        "model": "合成路线",
        "visual": False,
        "dispatched": True,
        "status": "completed",
        "images_sent": 0,
        "media_wait_ms": 250,
        "provider_ms": 125,
        "caption_origins": ["similar", "exact"],
        "wait_outcome": "timed_out",
    }
    raw = {**public, "digest": "private", "prompt": "private", "source_inbox_id": 17}
    invalid = {**public, "caption_origins": ["private"]}
    old = {"organ": "replyer", "model": "合成旧模型", "duration_ms": 32}
    recorded = rig.timeline.append(
        "message",
        "合成轮次",
        ActorType.ME,
        metadata={
            "organ_calls": [old, {"organ": "planner", "media_attempts": [raw, invalid]}],
            "stage_timings": {"debounce_ms": 43, "media_wait_ms": 250},
        },
    )
    page = rig.client.get("/api/timeline").json()["records"]
    [result] = [item["metadata"] for item in page if item["id"] == recorded.id]
    assert result["organ_calls"] == [old, {"organ": "planner", "media_attempts": [public]}]
    assert result["stage_timings"] == {"debounce_ms": 43, "media_wait_ms": 250}


@pytest.mark.parametrize("with_counts", [False, True])
def test_background_images_history_keeps_original_round_and_scope(
    tmp_path: Path, with_counts: bool
) -> None:
    group = ConversationKey("qq", "bot", "temporary", "contact", "allowed")
    other = ConversationKey("qq", "bot", "temporary", "contact", "revoked")
    rig = Rig(tmp_path, allows=lambda key: key == group)
    try:
        rig.log_in()
        scope = {
            "channel": group.platform,
            "account_id": group.account_id,
            "message_type": group.kind,
            "recipient_id": group.recipient_id,
            "temporary_group_id": group.temporary_group_id,
        }
        original = rig.timeline.append("message", "合成来信", ActorType.USER, metadata=scope)
        later = rig.timeline.append("message", "下一轮", ActorType.USER, metadata=scope)
        expected = BackgroundImageTrace(group, original.id, VisibilityScope.GROUP, 2, "failed", 90)
        if with_counts:
            expected = replace(
                expected,
                submission_sequence=23,
                joined_count=1,
                cache_hit_count=1,
                reason_code="capacity",
                reason="识图队列已满",
            )
        for route in (group, other):
            trace = replace(expected, conversation=route)
            rig.timeline.append(
                EVENT_BACKGROUND_IMAGES,
                "后台图片描述（并行）",
                ActorType.ME,
                metadata={
                    **scope,
                    "temporary_group_id": route.temporary_group_id,
                    "round_id": original.id,
                    "background_images": {
                        **trace.snapshot(),
                        "conversation": {**asdict(route), "internal": "private"},
                        "source_inbox_id": 17,
                        "digest": "private",
                    },
                },
            )

        for params in ({}, {"since_id": later.id}):
            for conversation in ({}, {"conversation": json.dumps(asdict(group))}):
                response = rig.client.get("/api/timeline", params={**params, **conversation})
                records = response.json()["records"]
                [terminal] = [
                    row for row in records if row["event_type"] == EVENT_BACKGROUND_IMAGES
                ]
                assert terminal["round_id"] == original.id
                assert terminal["metadata"]["background_images"] == expected.snapshot()
                assert terminal["metadata"]["temporary_group_id"] == "allowed"
                assert all(
                    "background_images" not in row["metadata"]
                    for row in records
                    if row["event_type"] == "message"
                )
        response = rig.client.get(
            "/api/timeline", params={"conversation": json.dumps(asdict(other))}
        )
        assert response.status_code == 404
    finally:
        rig.close()


@pytest.mark.parametrize("timed_recheck", [False, True])
def test_call_details_reads_only_the_selected_private_monologue(
    tmp_path: Path, timed_recheck: bool
) -> None:
    route = ConversationKey("qq", "bot", "temporary", "contact", "allowed")
    other = ConversationKey("qq", "bot", "temporary", "contact", "other")
    allowed = True
    rig = Rig(tmp_path, allows=lambda key: allowed and key == route)
    try:
        metadata = {
            "channel": route.platform,
            "account_id": route.account_id,
            "message_type": route.kind,
            "recipient_id": route.recipient_id,
            "temporary_group_id": route.temporary_group_id,
        }
        anchor = rig.timeline.append("message", "合成来信", ActorType.USER, metadata=metadata)
        other_anchor = rig.timeline.append(
            "message",
            "另一轮来信",
            ActorType.USER,
            metadata={**metadata, "temporary_group_id": other.temporary_group_id},
        )
        round_id = (
            rig.timeline.append(
                "chat_recheck", "合成定时回看", ActorType.SYSTEM, metadata={"anchor_id": anchor.id}
            ).id
            if timed_recheck
            else anchor.id
        )
        cases = [
            (round_id, "reply", "我想按这个意思回复。"),
            (round_id, "reply", "我后来还考虑过另一种说法。"),
            (round_id, "tool", "我先找找旧消息。"),
            (other_anchor.id, "reply", "我在另一轮想这么说。"),
        ]
        entries = [
            rig.timeline.append(
                EVENT_INNER_MONOLOGUE,
                text,
                ActorType.ME,
                metadata={"turn_id": str(turn), "action_kind": action},
            )
            for turn, action, text in cases
        ]
        plans = [
            rig.timeline.append(
                EVENT_REPLY_REFERENCE,
                "建议回复",
                ActorType.ME,
                visibility=VisibilityScope.GROUP,
                metadata={**metadata, "round_id": round_id, "reply_monologue_event_id": entry.id},
            )
            for entry in (entries[0], entries[2], entries[3])
        ]
        params = {"include_reply_monologues": "true", "types": EVENT_REPLY_REFERENCE}
        assert rig.client.get("/api/timeline", params=params).status_code == 401
        rig.log_in()

        for scoped in (
            {},
            {"conversation": json.dumps(asdict(route))},
            {"since_id": entries[-1].id},
        ):
            data = (
                rig.client.get("/api/timeline", params={**params, **scoped})
                .raise_for_status()
                .json()
            )
            assert data["reply_monologues"] == [
                {"plan_id": plans[0].id, "content": entries[0].content}
            ]
            assert [row["id"] for row in data["records"]] == [plan.id for plan in plans]
            assert all(entry.content not in repr(data["records"]) for entry in entries)

        default = rig.client.get("/api/timeline").raise_for_status().json()
        assert "reply_monologues" not in default
        assert any(row["id"] == entries[0].id for row in default["records"])
        details = (
            rig.client.get("/api/timeline", params={"include_reply_monologues": "true", "limit": 4})
            .raise_for_status()
            .json()
        )
        assert all(row["event_type"] != EVENT_INNER_MONOLOGUE for row in details["records"])
        assert anchor.id < details["records"][0]["id"] < entries[0].id
        allowed = False
        assert rig.client.get("/api/timeline", params=params).json()["reply_monologues"] == []
        assert (
            rig.client.get(
                "/api/timeline", params={**params, "conversation": json.dumps(asdict(route))}
            ).status_code
            == 404
        )
    finally:
        rig.close()


def test_types_filter_and_private_metadata_are_returned_without_mutation(rig: Rig) -> None:
    rig.log_in()
    metadata = {"channel": "terminal", "nested": {"items": [1, True]}}
    rig.timeline.append("thought", "想法", ActorType.ME, metadata=metadata)
    rig.timeline.append("message", "对话", ActorType.USER)
    rig.timeline.append("diary_written", "日记", ActorType.ME)
    data = rig.client.get("/api/timeline?types=thought,,diary_written,thought&limit=2").json()
    assert [record["id"] for record in data["records"]] == [1, 3]
    assert data["records"][0]["visibility"] == "private"
    assert data["records"][0]["metadata"] == metadata
    assert data["records"][0]["channel"] == "terminal"
    assert data["records"][1]["channel"] == ""
    assert data["summary"] == {}
    assert rig.timeline.count_records() == 3


def test_context_trimmed_is_timeline_only_and_keeps_batch_visibility(rig: Rig) -> None:
    rig.log_in()
    visibility = VisibilityScope.USER_ONLY
    messages = [
        rig.timeline.append("message", content, ActorType.USER, visibility=visibility)
        for content in ("较早来信", "本轮来信一", "本轮来信二")
    ]
    oldest, first_kept, _last_kept = messages
    trimmed = rig.timeline.append(
        EVENT_CONTEXT_TRIMMED,
        "超出工作记忆容量，未进入本轮",
        ActorType.SYSTEM,
        visibility=visibility,
        metadata={"round_id": first_kept.id, "trimmed_record_ids": [oldest.id]},
    )

    timeline = rig.client.get("/api/timeline").json()
    [listed] = [record for record in timeline["records"] if record["id"] == trimmed.id]
    assert listed == {
        "id": trimmed.id,
        "time": trimmed.timestamp.isoformat(),
        "actor": "system",
        "actor_id": "",
        "event_type": EVENT_CONTEXT_TRIMMED,
        "content": "超出工作记忆容量，未进入本轮",
        "visibility": "user_only",
        "channel": "",
        "metadata": {"trimmed_record_ids": [oldest.id]},
        "round_id": first_kept.id,
    }
    message_ids = [message.id for message in messages]
    messages_only = rig.client.get("/api/timeline?types=message").json()["records"]
    assert [record["id"] for record in messages_only] == message_ids
    history = rig.client.get("/api/history").json()
    assert [record["id"] for record in history] == message_ids
    assert timeline["context"] == {"message_limit": 2, "boundary_id": first_kept.id}


def test_context_boundary_uses_the_actual_reply_query_and_ignores_page_filters(rig: Rig) -> None:
    rig.log_in()
    for scope in (
        VisibilityScope.USER_ONLY,
        VisibilityScope.GROUP,
        VisibilityScope.USER_ONLY,
        VisibilityScope.USER_ONLY,
        VisibilityScope.PRIVATE,
    ):
        rig.timeline.append("message", "对话", ActorType.USER, visibility=scope)
    records = recent_dialogue(
        rig.timeline,
        visibility=rig.channel.user_visibility,
        limit=rig.heartbeat.context_message_limit(),
    )
    data = rig.client.get("/api/timeline?before_id=2&limit=1&types=thought").json()
    assert data["context"] == {"message_limit": 2, "boundary_id": records[0].id}
    assert records[0].id == 3
    assert data["records"] == []


def test_empty_timeline_has_no_boundary_or_next_page(rig: Rig) -> None:
    rig.log_in()
    data = rig.client.get("/api/timeline").json()
    assert data == {
        "summary": {},
        "window_start": (NOW - timedelta(hours=24)).isoformat(),
        "records": [],
        "next_before_id": None,
        "since_id": 0,
        "has_more": False,
        "context": {"message_limit": 2, "boundary_id": None},
    }


def test_incremental_page_exposes_same_inclusive_time_boundary_as_full_read(rig: Rig) -> None:
    rig.log_in()
    expired = rig.timeline.append("message", "expired", ActorType.USER)
    rig.clock.advance(timedelta(microseconds=1))
    boundary = rig.timeline.append("message", "at boundary", ActorType.USER)
    rig.clock.advance(timedelta(hours=1))
    current = rig.timeline.append("message", "current", ActorType.USER)
    delta = rig.client.get("/api/timeline", params={"hours": 1, "since_id": boundary.id}).json()
    full = rig.client.get("/api/timeline", params={"hours": 1}).json()
    assert delta["window_start"] == full["window_start"] == boundary.timestamp.isoformat()
    assert [item["id"] for item in full["records"]] == [boundary.id, current.id]
    assert [item["id"] for item in delta["records"]] == [current.id]
    assert expired.id in {row.id for row in rig.timeline.query(TimelineQuery(limit=10))}


def test_timeline_since_id_returns_only_new_in_order(rig: Rig) -> None:
    rig.log_in()
    for number in range(5):
        rig.timeline.append("message", f"合成 {number}", ActorType.ME)
    page = rig.client.get("/api/timeline?since_id=1&limit=2").json()
    assert [row["id"] for row in page["records"]] == [2, 3]
    assert page["since_id"] == 3
    assert page["has_more"] is True
    assert page["next_before_id"] is None
    page = rig.client.get("/api/timeline?since_id=3&limit=2").json()
    assert [row["id"] for row in page["records"]] == [4, 5]
    assert page["since_id"] == 5
    assert page["has_more"] is False
    for invalid in ("since_id=-1", "since_id=1&before_id=4"):
        assert rig.client.get(f"/api/timeline?{invalid}").status_code == 422


def test_scoped_timeline_delta_respects_route_permissions_and_old_round_anchors(
    tmp_path: Path,
) -> None:
    regular = ConversationKey("qq", "account", "private", "peer")
    temporary = ConversationKey("qq", "account", "private", "peer", "group")
    allowed = {regular}
    rig = Rig(tmp_path, allows=allowed.__contains__)
    try:
        rig.log_in()
        regular_meta = {
            "channel": "qq",
            "account_id": "account",
            "message_type": "private",
            "recipient_id": "peer",
        }
        old = rig.timeline.append("message", "普通会话", ActorType.USER, metadata=regular_meta)
        other = rig.timeline.append(
            "message",
            "临时会话",
            ActorType.USER,
            metadata={**regular_meta, "temporary_group_id": "group"},
        )
        scope = {"conversation": json.dumps(asdict(regular))}
        first = rig.client.get("/api/timeline", params=scope).json()
        assert [row["id"] for row in first["records"]] == [old.id]
        assert first["since_id"] == other.id
        rig.timeline.append(
            "judgment", "临时会话判断", ActorType.ME, metadata={"round_id": other.id}
        )
        judged = rig.timeline.append(
            "judgment", "普通会话判断", ActorType.ME, metadata={"round_id": old.id}
        )
        page = rig.client.get(
            "/api/timeline", params={**scope, "since_id": first["since_id"], "limit": 1}
        ).json()
        assert page["has_more"] is True and page["records"] == []
        page = rig.client.get(
            "/api/timeline", params={**scope, "since_id": page["since_id"], "limit": 1}
        ).json()
        assert [row["id"] for row in page["records"]] == [judged.id]
        assert (
            rig.client.get(
                "/api/timeline", params={"conversation": json.dumps(asdict(temporary))}
            ).status_code
            == 404
        )
        allowed.clear()
        assert (
            rig.client.get("/api/timeline", params={**scope, "since_id": old.id}).status_code == 404
        )
    finally:
        rig.close()


def test_timeline_returns_latest_working_memory_summary_to_signed_in_user(rig: Rig) -> None:
    summaries = {
        "all": "已保存的摘要",
        '["source","qq","合成账号","group","合成群","临时"]': "",
    }
    rig.heartbeat.summaries = summaries.copy()
    assert rig.client.get("/api/timeline").status_code == 401
    rig.log_in()
    result = rig.client.get("/api/timeline?types=message").json()
    assert result["records"] == []
    assert result["summary"] == summaries


@pytest.mark.parametrize(("hours", "expected"), [(0, [2]), (9999, [1, 2])])
def test_hours_are_clamped(rig: Rig, hours: int, expected: list[int]) -> None:
    rig.log_in()
    rig.timeline.append("message", "旧", ActorType.USER)
    rig.clock.advance(timedelta(hours=2))
    rig.timeline.append("message", "新", ActorType.USER)
    data = rig.client.get(f"/api/timeline?hours={hours}&before_id=-1").json()
    assert [record["id"] for record in data["records"]] == expected


@pytest.mark.parametrize(("limit", "expected"), [(0, 1), (9999, 300)])
def test_limits_are_clamped(rig: Rig, limit: int, expected: int) -> None:
    rig.log_in()
    for _ in range(301):
        rig.timeline.append("message", "对话", ActorType.USER)
    data = rig.client.get(f"/api/timeline?limit={limit}").json()
    assert len(data["records"]) == expected
    assert data["next_before_id"] == 302 - expected


@pytest.mark.parametrize("query", ["hours=no", "limit=no", "before_id=no"])
def test_invalid_query_returns_a_chinese_string(rig: Rig, query: str) -> None:
    rig.log_in()
    response = rig.client.get(f"/api/timeline?{query}")
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert "整数" in response.json()["detail"]


def test_overview_before_and_after_the_first_beat(rig: Rig) -> None:
    rig.log_in()
    assert rig.client.get("/api/overview").json() == {
        "version": __version__,
        "state_text": "测试状态",
        "thinking": False,
        "energy_level": None,
        "energy_tier": "",
        "current_task": "",
        "working_memory_capacity": None,
        "reply_reference": None,
        "restart_required": False,
        "maintenance_paused": False,
        "built_at": NOW.isoformat(),
        "stale": False,
        "vital_signs": None,
        "thoughts": [],
        "memos": [],
        "memos_enabled": False,
        "memos_max_items": 20,
        "memos_over_capacity": False,
        "last_impulse": None,
    }
    rig.heartbeat.cognitive_state = CognitiveState(
        energy_level=0.2, energy_state="低电量", current_task="回复用户"
    )
    rig.heartbeat.is_thinking = True
    data = rig.client.get("/api/overview").json()
    assert data["energy_level"] == 0.2
    assert data["energy_tier"] == "低电量"
    assert data["current_task"] == "回复用户"
    assert data["thinking"] is True


def test_overview_reports_configured_capacity_and_latest_reference(rig: Rig) -> None:
    rig.heartbeat.limit = 10
    rig.heartbeat.capacity = 84
    rig.timeline.append(EVENT_REPLY_REFERENCE, "上一轮建议", ActorType.ME)
    newest = rig.timeline.append(
        EVENT_REPLY_REFERENCE,
        "建议不回复\n依据：只是在道别",
        ActorType.ME,
        visibility=VisibilityScope.GROUP,
        metadata={"channel": "qq", "recipient_id": "fake-group"},
    )
    rig.timeline.append("message", "不相关的消息", ActorType.USER)
    assert rig.client.get("/api/overview").status_code == 401
    rig.log_in()
    data = rig.client.get("/api/overview").json()
    assert data["working_memory_capacity"] == 84
    assert data["reply_reference"] == {
        "content": newest.content,
        "time": newest.timestamp.isoformat(),
        "visibility": "group",
        "channel": "qq",
    }
    assert not recent_dialogue(rig.timeline, visibility=VisibilityScope.GROUP, limit=10)


def test_timeline_default_excludes_state_noise_and_shows_tools_and_monologues(rig: Rig) -> None:
    rig.timeline.append("cognitive_state", "状态变更", ActorType.ME)
    rig.timeline.append("hormone_triggered", "激素变化", ActorType.ME)
    rig.timeline.append("mood_caution_changed", "进入谨慎状态。", ActorType.ME)
    rig.timeline.append("boredom_triggered", "无聊触发", ActorType.ME)
    rig.timeline.append("boredom_relieved", "解闷清零", ActorType.ME)
    rig.timeline.append(
        "tool_called",
        "qq_send_face(face_id=14) -> 成功：已发送",
        ActorType.ME,
        metadata={"tool": "qq_send_face", "status": "completed", "scope": "qq:group:1"},
    )
    rig.timeline.append(
        EVENT_INNER_MONOLOGUE,
        "我想回应一下刚才的话。",
        ActorType.ME,
        metadata={"action_kind": "reply", "conversation_label": "群·1"},
    )
    rig.log_in()
    default_data = rig.client.get("/api/timeline?hours=24").json()
    default_types = [row["event_type"] for row in default_data["records"]]
    assert "tool_called" in default_types
    assert EVENT_INNER_MONOLOGUE in default_types
    for noisy in (
        "cognitive_state",
        "hormone_triggered",
        "mood_caution_changed",
        "boredom_triggered",
        "boredom_relieved",
    ):
        assert noisy not in default_types

    explicit_data = rig.client.get("/api/timeline?hours=24&types=hormone_triggered").json()
    assert [row["event_type"] for row in explicit_data["records"]] == ["hormone_triggered"]
