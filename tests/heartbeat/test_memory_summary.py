"""用假时钟和收件箱验证总结协议、证据边界及原子提交。"""

import asyncio
import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, MemoryConfig, RuntimeConfig, WebConfig
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_consolidation import MemoryConsolidator, summary_material
from aureus.heartbeat.memory_summary_source import PlatformSummarySource, summary_scope_for
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.memory import (
    HistoricalMemory,
    LifecycleAction,
    LifecycleConflictError,
    MemoryIndex,
    MemorySource,
    SummaryDelta,
    SummaryScope,
    SummaryWindow,
    parse_delta,
)
from aureus.memory.summary_store import WindowCheck
from aureus.organs import ModelPreference, OrganCallError, OrganRequest, OrganResponse
from aureus.organs.llm_adapter import _import_litellm
from aureus.timeline import TimelineDatabase, VisibilityScope
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.auth import LoginLimiter, PasswordStore, WebAuth
from aureus.web.config_files import ConfigService
from aureus.web.memory_lifecycle_api import register_memory_lifecycle_routes
from aureus.web.profile_sources import ProfileSources
from aureus.web.resource_api import ResourceStores, register_resource_routes
from aureus.web.session import SessionStore
from tests.memory.summary_inputs import summary_inputs
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD, FakeHeartbeat

_EMPTY = '{"summary":[],"entities":[],"relations":[],"facts":[]}'
_SCOPE = VisibilityScope.GROUP
_PREFERENCE = ModelPreference.CHEAPEST


@dataclass
class Rig:
    path: Path
    clock: ManualClock
    timeline: TimelineDatabase
    inbox: InboxStore
    index: MemoryIndex
    source: PlatformSummarySource
    runner: MemoryConsolidator
    key: ConversationKey

    @property
    def scope(self) -> SummaryScope:
        return self.key.language_scope_key(), _SCOPE

    def add(
        self,
        message_id: str,
        content: str,
        *,
        sender: str = "200",
        name: str = "阿青",
        nickname: str | None = None,
        account: str = "100",
        kind: str = "group",
        recipient: str = "300",
        visibility: VisibilityScope = _SCOPE,
        image: bool = False,
        outgoing: bool = False,
        quote: str | None = None,
    ) -> None:
        perception = Perception(
            "qq",
            sender,
            content,
            visibility,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute(account, kind, recipient, message_id),
            sender_nickname=nickname,
            quoted_message_id=quote,
            attachments=(MediaReference("image", "asset"),) if image else (),
        )
        if outgoing:
            self.inbox.add_delivered(perception, sender_name=name)
        else:
            assert self.inbox.add(perception, sender_name=name, conversation_name="同名会话")

    def window(self) -> SummaryWindow:
        window = self.source.next_window(self.runner.config.consolidation_batch)
        assert window is not None
        return window


@pytest.fixture
def rig(
    tmp_path: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Rig]:
    path = tmp_path / "isolated.db"
    if getattr(request, "param", False):
        monkeypatch.setenv("AUREUS_DB_PATH", str(path))
        command.upgrade(_alembic_config(), "0004_hybrid_memory")
    clock = ManualClock(datetime(2026, 11, 24, tzinfo=UTC))
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    config = MemoryConfig(
        consolidation_enabled=True, consolidation_extract_enabled=True, consolidation_batch=2
    )
    index = MemoryIndex(path, timeline, clock, config=config)
    index.open()
    source = PlatformSummarySource(inbox, index, clock=clock)
    key = ConversationKey("qq", "100", "group", "300")
    source.allows = lambda candidate: candidate == key
    index.summary_evidence = source.check_evidence
    runner = MemoryConsolidator(index, config, clock, timeline)
    runner.source, runner.has_organ = source, True
    try:
        yield Rig(path, clock, timeline, inbox, index, source, runner, key)
    finally:
        index.close()
        timeline.close()


def _proposal(value: str, message: str = "M1", *, image: str | None = None) -> str:
    """Produce a v2 answer carrying only disposable, per-window labels."""
    return json.dumps(
        {
            "summary": [],
            "entities": ["U1", value],
            "relations": [
                {"subject": "U1", "predicate": "居住地点", "object": value, "supports": ["F1"]}
            ],
            "facts": [
                {
                    "id": "F1",
                    "subject": "U1",
                    "predicate": "居住地点",
                    "value": value,
                    "text": f"U1：居住地点是{value}。",
                    "time": "current",
                    "evidence": [message],
                    "image_evidence": [{"message_id": message, "component_path": image}]
                    if image
                    else [],
                }
            ],
        },
        ensure_ascii=False,
    )


def _answer(
    value: str,
    excerpt: str,
    *,
    message: str = "m1",
    sender: str = "200",
    image: tuple[str, str] | None = None,
    replaces: int | None = None,
    subject: str = "阿青",
) -> str:
    text = f"阿青：居住地点是{value}。"
    return json.dumps(
        {
            "summary": text,
            "entities": ["阿青", value],
            "relations": [
                {
                    "subject": subject,
                    "predicate": "居住地点",
                    "object": value,
                }
            ],
            "facts": [
                {
                    "fact_id": "f1",
                    "text": text,
                    "predicate": "居住地点",
                    "value": value,
                    "source": {"message_id": message, "sender_id": sender, "excerpt": excerpt},
                    "image_evidence": (
                        [{"message_id": image[0], "component_path": image[1]}] if image else []
                    ),
                    "replaces": replaces,
                }
            ],
        },
        ensure_ascii=False,
    )


def test_summary_matches_plain_nickname_despite_changing_group_cards(rig: Rig) -> None:
    rig.add("m1", "我住在晴桂巷。", name="本群称呼", nickname="阿青")
    rig.add("m2", "合成上下文", name="另一个称呼", nickname="阿青")
    window = rig.window()
    assert [row.sender_name for row in window.messages] == ["阿青", "阿青"]
    delta = parse_delta(_answer("晴桂巷", "我住在晴桂巷。"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)


@pytest.mark.asyncio
async def test_only_explicit_empty_advances_and_cancel_does_not_consume_window(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    # Two malformed outputs and a final empty result each consume an attempt.
    # The interrupted call and the pre-dispatch organ failure report no attempts.
    rig.runner.config = MemoryConfig(consolidation_batch=2, consolidation_attempt_limit=3)
    rig.add("m1", "我住在晴桂巷。")
    rig.add("m2", "合成上下文")
    attempts = iter([OrganCallError("summarizer", ["离线失败"]), "[]", "{", _EMPTY])
    entered = asyncio.Event()

    async def interrupted(request: OrganRequest) -> OrganResponse:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("等待会被取消")

    async with asyncio.timeout(3), asyncio.TaskGroup() as group:
        task = group.create_task(rig.runner.run(interrupted, _PREFERENCE))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert rig.index.summary_reference(rig.scope) == (0, (), ())

    async def answer(request: OrganRequest) -> OrganResponse:
        assert (
            request.organ_id == "summarizer" and request.context["task"] == "memory_consolidation"
        )
        value = next(attempts)
        if isinstance(value, OrganCallError):
            raise value
        return OrganResponse(request.organ_id, value)

    for _ in range(3):
        rig.clock.advance(timedelta(minutes=1))
        assert not (await rig.runner.run(answer, _PREFERENCE)).completed
        assert rig.index.summary_reference(rig.scope) == (0, (), ())
    rig.clock.advance(timedelta(minutes=1))
    assert (await rig.runner.run(answer, _PREFERENCE)).completed
    assert rig.index.summary_reference(rig.scope) == (2, (), ())
    assert "reason=OrganCallError" in caplog.text and "reason=format" in caplog.text
    assert "离线失败" not in caplog.text


def _pending_summary(rig: Rig) -> tuple[SummaryWindow, SummaryDelta]:
    rig.add("m1", "我住在晴桂巷。")
    rig.add("m2", "合成上下文")
    window = rig.window()
    return window, parse_delta(_answer("晴桂巷", "我住在晴桂巷。"), window)


@pytest.mark.asyncio
@pytest.mark.parametrize("queued", [False, True], ids=["thread", "write-queue"])
async def test_cancelled_async_commit_can_finish_its_started_write_transaction(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, queued: bool
) -> None:
    window, delta = _pending_summary(rig)
    loop = asyncio.get_running_loop()
    transaction_entered = asyncio.Event()
    allow_transaction = threading.Event()
    commit_returned = asyncio.Event()
    original_commit = rig.index._write_summary
    queue = DatabaseWriteQueue(rig.path) if queued else None

    def blocked_check(connection: sqlite3.Connection, batch: SummaryWindow) -> bool:
        assert connection.in_transaction
        assert queue is None or queue.is_worker_thread()
        loop.call_soon_threadsafe(transaction_entered.set)
        if not allow_transaction.wait(timeout=5):
            raise TimeoutError("合成事务等待释放超时")
        return rig.source.check_window(connection, batch)

    def observe_commit(
        batch: SummaryWindow, changes: SummaryDelta, check_window: WindowCheck
    ) -> int | None:
        try:
            return original_commit(batch, changes, check_window)
        finally:
            loop.call_soon_threadsafe(commit_returned.set)

    try:
        monkeypatch.setattr(rig.index, "_write_queue", queue)
        monkeypatch.setattr(rig.index, "_write_summary", observe_commit)
        async with asyncio.timeout(3), asyncio.TaskGroup() as group:
            task = group.create_task(rig.index.async_commit_summary(window, delta, blocked_check))
            await transaction_entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert rig.index.summary_reference(rig.scope) == (0, (), ())
    finally:
        allow_transaction.set()
        if queue is not None:
            await asyncio.wait_for(asyncio.to_thread(queue.close), 5)
        else:
            await asyncio.wait_for(commit_returned.wait(), 5)

    cursor, summaries, facts = rig.index.summary_reference(rig.scope)
    assert cursor == window.messages[-1].sequence
    assert summaries == (delta.summary,)
    assert [fact.text for fact in facts] == ["阿青：居住地点是晴桂巷。"]


@pytest.mark.asyncio
async def test_cancelled_commit_still_waiting_in_write_queue_is_not_started(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, delta = _pending_summary(rig)
    blocker_started = threading.Event()
    release_blocker = threading.Event()
    transaction_entered = threading.Event()
    submitted: asyncio.Future[Future[int | None]] = asyncio.get_running_loop().create_future()

    def block_queue(_connection: sqlite3.Connection) -> None:
        blocker_started.set()
        if not release_blocker.wait(timeout=5):
            raise TimeoutError("合成队列阻塞等待释放超时")

    def mark_transaction(connection: sqlite3.Connection, batch: SummaryWindow) -> bool:
        transaction_entered.set()
        return rig.source.check_window(connection, batch)

    queue = DatabaseWriteQueue(rig.path)
    original_submit = queue.submit

    def observe_submit(
        operation: str, priority: WritePriority, change: Callable[[sqlite3.Connection], int | None]
    ) -> Future[int | None]:
        receipt = original_submit(operation, priority, change)
        submitted.set_result(receipt)
        return receipt

    try:
        blocker = queue.submit("test.memory_summary.blocker", WritePriority.USER, block_queue)
        assert await asyncio.to_thread(blocker_started.wait, 3)
        monkeypatch.setattr(rig.index, "_write_queue", queue)
        monkeypatch.setattr(queue, "submit", observe_submit)
        async with asyncio.timeout(3), asyncio.TaskGroup() as group:
            task = group.create_task(
                rig.index.async_commit_summary(window, delta, mark_transaction)
            )
            receipt = await submitted
            assert not receipt.running() and not receipt.done()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert receipt.cancelled()
            assert rig.index.summary_reference(rig.scope) == (0, (), ())
    finally:
        release_blocker.set()
        await asyncio.wait_for(asyncio.to_thread(queue.close), 5)

    assert blocker.result(timeout=3) is None
    assert not transaction_entered.is_set()
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


@pytest.mark.asyncio
async def test_same_window_once_and_image_not_interchangeable(rig: Rig) -> None:
    rig.add("outside", "我住在未授权的地点。", account="999", image=True)
    rig.add("m1", "我目前住在晴桂巷。", image=True)
    rig.add("m2", "我是阿青青。", sender="201", name="阿青青", image=True)
    rig.add("narrower", "我住在私下地点。", visibility=VisibilityScope.USER_ONLY)
    window = rig.window()
    materials = summary_inputs(summary_material(window, "模拟助手"))
    assert [entry["message_id"] for entry in materials["messages"]] == ["M1", "M2"]
    assert materials["image_evidence_catalog"] == [
        {"message_id": "M1", "component_path": "0"},
        {"message_id": "M2", "component_path": "0"},
    ]
    for image in [("m2", "0"), ("outside", "0"), ("m1", "1")]:
        with pytest.raises(ValueError):
            parse_delta(_answer("晴桂巷", "我目前住在晴桂巷。", image=image), window)
    with pytest.raises(ValueError):
        parse_delta(_answer("晴桂巷", "我目前住在晴桂巷。", subject="未出现的人"), window)
    delta = parse_delta(_answer("晴桂巷", "我目前住在晴桂巷。", image=("m1", "0")), window)

    async def commit() -> bool:
        return await asyncio.to_thread(
            rig.index.commit_summary, window, delta, rig.source.check_window
        )

    assert sorted(await asyncio.gather(commit(), commit())) == [False, True]
    assert not await commit()
    assert rig.index.search(["晴桂巷"], (), 4) == []
    hits = rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope)
    assert len(hits) == 1 and hits[0].text == "阿青：居住地点是晴桂巷。"
    assert [(item.kind, item.reference) for item in hits[0].evidence] == [
        ("platform_message", "m1"),
        ("platform_image", "0"),
    ]
    assert rig.index.search(["我目前住在晴桂巷"], (), 4, summary_scope=rig.scope) == []
    with sqlite3.connect(rig.path) as connection:
        assert connection.execute("SELECT count(*) FROM memory_summary_deltas").fetchone() == (1,)
        connection.execute(
            "DELETE FROM inbox_messages WHERE message_id IN ('m1', 'm2', 'narrower')"
        )
    assert rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope) == []
    assert rig.index.summary_reference(rig.scope) == (3, (), ())
    rig.add("m3", "我目前住在晴桂巷。")
    rig.add("m4", "其他合成上下文")
    assert rig.window().messages[0].sequence == 5


def test_authorized_cross_scope_recall_keeps_platform_text_private(rig: Rig) -> None:
    private = ConversationKey("qq", "100", "private", "200")
    rig.source.allows = lambda candidate: candidate in (rig.key, private)
    for identifier, content in (("m1", "我住在晴桂巷。"), ("m2", "确认住在晴桂巷。")):
        rig.add(
            identifier,
            content,
            kind="private",
            recipient="200",
            visibility=VisibilityScope.USER_ONLY,
        )
    window = rig.window()
    assert window.scope == (private.language_scope_key(), VisibilityScope.USER_ONLY)
    assert (
        summary_scope_for(
            "qq",
            "200",
            TrustLevel.VERIFIED_CONTACT,
            VisibilityScope.PRIVATE,
            private.language_scope_key(),
        )
        is None
    )
    delta = parse_delta(_answer("晴桂巷", "我住在晴桂巷。"), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    rig.index.summary_scope_allowed = rig.source.allows_scope
    hits = rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope)
    assert len(hits) == 1
    assert hits[0].text == "阿青：居住地点是晴桂巷。"
    assert "我住在晴桂巷" not in hits[0].text
    assert hits[0].source is not None

    async def require_ready() -> str:
        return "synthetic-session"

    app = FastAPI()
    visible = True
    register_resource_routes(
        app,
        require_ready,
        ResourceStores(memory=rig.index),
        profiles=ProfileSources(can_show_summary=lambda scope: visible),
    )
    endpoint = "/api/resources/memory"
    detail = endpoint + "/facts/detail"
    location = {"source": hits[0].source.encode()}
    with TestClient(app) as client:
        [fact] = client.get(endpoint, params={"category": "fact_claims"}).json()["items"]
        assert fact["source"]["table"] == "summary_facts"
        assert "supports" not in fact
        assert "possible_duplicates" not in fact and "superseded_by" not in fact
        response = client.get(detail, params=location)
        assert response.json()["possible_duplicates"] == []
        assert response.json()["superseded_by"] is None
        assert response.json()["text"] == hits[0].text
        assert response.json()["evidence"][0]["reference"] == "m1"
        [group] = response.json()["supports"]
        assert group["evidence"] == response.json()["evidence"]
        assert (group["origin"], group["status"]) == ("summary", "active")
        assert datetime.fromisoformat(group["observed_at"]) == window.messages[0].observed_at
        assert datetime.fromisoformat(group["recorded_at"]) == rig.clock.now()
        assert "我住在晴桂巷。" not in response.text
        for invalid in (
            '["aureus","memory","summary_facts",[999999999999999999999]]',
            '["aureus","memory","summary_facts",null]',
            '["aureus","memory","summary_facts",[true]]',
        ):
            assert client.get(detail, params={"source": invalid}).status_code == 404
        visible = False
        assert client.get(detail, params=location).status_code == 404
        assert client.get(endpoint, params={"category": "fact_claims"}).json()["counts"] == {}
        assert rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope) == hits
        visible = True
        rig.source.allows = lambda candidate: candidate == private
        assert not rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope)
        assert not rig.index.recheck_summary_hits(hits, rig.scope)
        rig.source.allows = lambda candidate: candidate == rig.key
        assert rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope) == []
        assert not rig.index.recheck_summary_hits(hits, rig.scope)
        assert client.get(endpoint, params={"category": "fact_claims"}).json()["counts"] == {}
        assert client.get(detail, params=location).status_code == 404
        rig.source.allows = lambda candidate: candidate in (rig.key, private)
        check = rig.index.summary_evidence
        assert check is not None

        def revoke_during_catalog(*args: object) -> bool:
            nonlocal visible
            visible = False
            return True

        rig.index.summary_evidence = revoke_during_catalog
        changed = client.get(endpoint, params={"category": "fact_claims", "offset": 20})
        assert changed.status_code == 409 and "counts" not in changed.json()
        rig.index.summary_evidence = None
        assert not rig.index.recheck_summary_hits(hits, rig.scope)
        rig.index.summary_evidence = check
        visible = True
        with sqlite3.connect(rig.path) as connection:
            connection.execute("DELETE FROM inbox_messages WHERE message_id = 'm1'")
        unavailable = client.get(detail, params=location).json()
        assert unavailable["status"] == "missing"
        assert unavailable["text"] == "" and unavailable["evidence"] == []


@pytest.mark.parametrize(
    "change",
    [
        "sample",
        "candidate",
        "session",
        "revoke",
        "edit",
        "config",
        "final_config",
        "none",
        "no_improvement",
        "final_source",
    ],
)
def test_tuning_compares_and_applies_only_current_authorized_summary_facts(
    rig: Rig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    litellm = _import_litellm()

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("检索调优不得调用模型")

    for name in ("completion", "acompletion", "embedding", "aembedding"):
        monkeypatch.setattr(litellm, name, refuse, raising=False)
    allowed: set[ConversationKey] = set()
    rig.source.allows = lambda candidate: candidate in allowed
    rig.index.summary_scope_allowed = rig.source.allows_scope
    locations: list[str] = []
    for index, recipient in enumerate(("301", "302", "303", "304"), start=1):
        key = ConversationKey("qq", "100", "group", recipient)
        allowed.add(key)
        message = f"tuning-{index}"
        excerpt = "原始对话仅用于证据：我住在晴桂巷。"
        rig.add(message, excerpt, recipient=recipient)
        rig.add(f"context-{index}", "这是另一条合成上下文。", recipient=recipient)
        window = rig.window()
        delta = parse_delta(_answer("晴桂巷", excerpt, message=message), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        [hit] = rig.index.search(["晴桂巷"], (), 1, summary_scope=window.scope)
        assert hit.source is not None
        locations.append(hit.source.encode())
        rig.clock.advance(timedelta(seconds=1))
    oldest, middle, newest, unauthorized = locations
    denied = ConversationKey("qq", "100", "group", "304")
    allowed.remove(denied)
    runtime = RuntimeConfig(memory=MemoryConfig(query_default_limit=1))
    web = WebConfig()
    paths = AureusPaths(tmp_path / "tuning-home")
    paths.ensure_directories()
    service = ConfigService(paths, runtime)
    timeline = TimelineDatabase(rig.path, rig.clock)
    timeline.open()
    sessions = SessionStore(rig.path, rig.clock, web.session_days)
    sessions.open()
    passwords = PasswordStore(tmp_path / "tuning-password", FAST_HASHER)
    passwords.set_password(GOOD)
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
            allows_inbox_conversation=lambda candidate: (
                candidate in allowed and candidate != denied
            ),
            config_service=service,
        ),
    )
    path = "/api/resources/memory/recall-tuning"
    origin = {"Origin": "http://testserver"}
    expected = [newest] if change == "no_improvement" else [middle, oldest]
    body = {"cases": [{"keywords": ["晴桂巷"], "expected": expected}], "candidates": [2, 3]}
    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            assert client.post(path + "/compare", json=body, headers=origin).status_code == 401
            assert client.post("/api/login", json={"password": GOOD}).status_code == 200
            assert client.post(path + "/compare", json=body).status_code == 403
            forbidden = {**body, "cases": [{"keywords": ["晴桂巷"], "expected": [unauthorized]}]}
            absent = {
                **body,
                "cases": [
                    {
                        "keywords": ["晴桂巷"],
                        "expected": ['["aureus","memory","summary_facts",[99]]'],
                    }
                ],
            }
            forbidden_response = client.post(path + "/compare", json=forbidden, headers=origin)
            assert forbidden_response.status_code == 404
            assert (
                forbidden_response.json()
                == client.post(path + "/compare", json=absent, headers=origin).json()
            )
            comparison = client.post(path + "/compare", json=body, headers=origin)
            assert comparison.status_code == 200, comparison.text
            assert comparison.headers["cache-control"] == "no-store"
            assert "晴桂巷" not in comparison.text and "原始对话仅用于证据" not in comparison.text
            result = comparison.json()
            assert (result["running"], result["saved"]) == (1, 8)
            assert [item["cases"][0]["result_count"] for item in result["results"]] == [1, 2, 3]
            if change == "no_improvement":
                assert [item["found_delta"] for item in result["results"]] == [0, 0, 0]
            else:
                assert [item["found_delta"] for item in result["results"]] == [0, 1, 2]
            assert (
                result["results"][1]["cases"][0]["found"] == [{"key": middle, "rank": 2}]
                if change != "no_improvement"
                else result["results"][1]["cases"][0]["found"] == [{"key": newest, "rank": 1}]
            )
            assert not paths.runtime_config_file.exists()
            application = {"sample": body, "candidate": 2, "revision": result["revision"]}
            assert client.post(path + "/apply", json=application).status_code == 403
            expected_status = 409
            if change == "sample":
                body["cases"][0]["expected"] = [oldest]
            elif change == "candidate":
                application["candidate"] = 4
            elif change == "session":
                assert client.post("/api/logout").status_code == 200
                assert client.post("/api/login", json={"password": GOOD}).status_code == 200
            elif change == "revoke":
                allowed.remove(ConversationKey("qq", "100", "group", "301"))
                expected_status = 404
            elif change == "edit":
                with sqlite3.connect(rig.path) as conn:
                    conn.execute(
                        "INSERT INTO memory_edits(kind, entry_id, revision) "
                        "VALUES ('summary', 1, 1)"
                    )
            elif change == "config":
                service.write_runtime({"memory": {"heuristic_max_results": 7}})
            elif change == "final_config":
                original = service.write_runtime

                def change_before_edit(changes, *, check_current=None):
                    original({"memory": {"heuristic_max_results": 7}})
                    original(changes, check_current=check_current)

                monkeypatch.setattr(service, "write_runtime", change_before_edit)
            elif change == "final_source":
                expected_status = 404
                original = service.write_runtime

                def revoke_before_edit(changes, *, check_current=None):
                    allowed.remove(ConversationKey("qq", "100", "group", "301"))
                    original(changes, check_current=check_current)

                monkeypatch.setattr(service, "write_runtime", revoke_before_edit)
            else:
                expected_status = 200
            applied = client.post(path + "/apply", json=application, headers=origin)
            assert applied.status_code == expected_status, applied.text
            saved = service.read_runtime()[1]
            if change in {"none", "no_improvement"}:
                assert applied.json() == {"ok": True, "saved": 2, "restart_required": False}
                assert saved.memory == MemoryConfig(query_default_limit=2)
            elif change in {"config", "final_config"}:
                assert saved.memory == MemoryConfig(heuristic_max_results=7)
            else:
                assert not paths.runtime_config_file.exists()
            assert service.runtime.memory.query_default_limit == (
                2 if expected_status == 200 else 1
            )
    finally:
        sessions.close()
        timeline.close()


@pytest.mark.parametrize(
    ("excerpt", "outgoing", "quote"),
    [
        ("我目前住在晴桂巷。", True, None),
        ("> 我目前住在晴桂巷。", False, "old"),
        ("我听说他现在住在晴桂巷。", False, None),
        ("我可能住在晴桂巷。", False, None),
        ("我给个示例：晴桂巷。", False, None),
        ("我只是玩笑，晴桂巷。", False, None),
    ],
)
def test_context_cannot_be_self_evidence(
    rig: Rig,
    excerpt: str,
    outgoing: bool,
    quote: str | None,
) -> None:
    rig.add("m1", excerpt, outgoing=outgoing, quote=quote, image=True)
    rig.add("m2", "我确认另一件事情。")
    window = rig.window()
    assert not window.messages[0].can_be_evidence
    with pytest.raises(ValueError):
        parse_delta(_answer("晴桂巷", excerpt, image=("m1", "0")), window)
    assert rig.index.summary_reference(rig.scope) == (0, (), ())


def test_text_only_message_cannot_borrow_image(rig: Rig) -> None:
    excerpt = "我住在晴桂巷。"
    rig.add("m1", excerpt)
    rig.add("m2", "另一条消息的照片", image=True)
    window = rig.window()
    assert parse_delta(_answer("晴桂巷", excerpt), window).facts
    for reference in (("m1", "0"), ("m2", "0")):
        with pytest.raises(ValueError, match="图片"):
            parse_delta(_answer("晴桂巷", excerpt, image=reference), window)


def test_correction_retains_history_and_rechecks_route_under_transaction(rig: Rig) -> None:
    original = "我一直住在晴桂巷。"
    rig.add("m1", original)
    rig.add("m2", "第二条原件")
    first = rig.window()
    delta = parse_delta(_answer("晴桂巷", original), first)
    assert rig.index.commit_summary(first, delta, rig.source.check_window)
    corrected = "我更正一下，现在住在栖松巷。"
    rig.add("m3", corrected)
    rig.add("m4", original)
    window = rig.window()
    assert window.previous_summaries == ("阿青：居住地点是晴桂巷。",)
    old = window.previous_facts[0]
    with pytest.raises(ValueError):
        parse_delta(_answer("晴桂巷", original, message="m1"), window)
    with pytest.raises(ValueError):
        parse_delta(_answer("晴桂巷", original, message="m4"), window)
    with pytest.raises(ValueError):
        parse_delta(_answer("栖松巷", corrected, message="m3", replaces=9999), window)
    with pytest.raises(ValueError):
        parse_delta(_answer("栖松巷", corrected, message="m3"), window)
    delta = parse_delta(_answer("栖松巷", corrected, message="m3", replaces=old.identifier), window)
    rig.source.allows = lambda _: False
    assert not rig.index.commit_summary(window, delta, rig.source.check_window)
    assert rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope) == []
    rig.source.allows = lambda key: key == rig.key
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    assert len(rig.index.search(["栖松巷"], (), 4, summary_scope=rig.scope)) == 1
    assert rig.index.search(["晴桂巷"], (), 4, summary_scope=rig.scope) == []
    assert rig.index.summary_reference(rig.scope)[1] == ("阿青：居住地点是栖松巷。",)
    with sqlite3.connect(rig.path) as connection:
        rows = connection.execute("SELECT id, superseded_by FROM memory_summary_facts ORDER BY id")
        assert rows.fetchall() == [(old.identifier, old.identifier + 1), (old.identifier + 1, None)]


def test_fact_maintenance_rechecks_version_session_and_evidence(rig: Rig) -> None:
    excerpt = "我目前住在晴桂巷。"
    rig.add("m1", excerpt)
    rig.add("m2", "合成上下文")
    window = rig.window()
    delta = parse_delta(_answer("晴桂巷", excerpt), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    [hit] = rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
    assert hit.source is not None
    fact_source = hit.source
    rig.index.summary_scope_allowed = rig.source.allows_scope
    app = FastAPI()
    visible = True
    active = True

    async def ready() -> str:
        return "fixture-session"

    def can_show(scope: SummaryScope) -> bool:
        return visible and scope == rig.scope

    register_resource_routes(
        app,
        ready,
        ResourceStores(memory=rig.index),
        profiles=ProfileSources(can_show_summary=can_show),
    )
    register_memory_lifecycle_routes(
        app, ready, rig.index, lambda _: True, lambda _: active, can_show
    )
    endpoint = "/api/resources/memory/maintenance"
    catalog = "/api/resources/memory"
    with TestClient(app) as client:

        def preview(action: str, text: str | None = None) -> str:
            response = client.post(
                endpoint + "/preview",
                json={
                    "source": fact_source.encode(),
                    "action": action,
                    "text": text,
                },
            )
            assert response.status_code == 200, response.text
            return response.json()["plan_id"]

        expired = preview("correct", "阿青：居住地点是栖松巷。")
        with sqlite3.connect(rig.path) as database:
            assert database.execute("SELECT count(*) FROM memory_edits").fetchone() == (0,)
        rig.clock.advance(timedelta(minutes=15))
        assert client.post(f"{endpoint}/{expired}/apply").status_code == 409
        corrected = preview("correct", "阿青：居住地点是栖松巷。")
        race = preview("correct", "阿青：居住地点是竞争值。")
        visible = False
        assert client.post(f"{endpoint}/{corrected}/apply").status_code == 404
        assert client.get(catalog, params={"category": "fact_claims"}).json()["counts"] == {}
        visible = True
        active = False
        assert client.post(f"{endpoint}/{corrected}/apply").status_code == 404
        active = True
        detail_path = catalog + "/facts/detail"
        location = {"source": hit.source.encode()}
        visible = False
        for path in (detail_path, endpoint + "/history"):
            denied = client.get(path, params=location)
            assert denied.status_code == 404 and "total" not in denied.json()
        assert (
            client.post(
                endpoint + "/preview",
                json=location
                | {
                    "action": "correct",
                    "text": "未获准的修订",
                },
            ).status_code
            == 404
        )
        visible = True
        assert client.post(f"{endpoint}/{corrected}/apply").status_code == 200
        assert client.post(f"{endpoint}/{corrected}/apply").status_code == 409
        assert client.post(f"{endpoint}/{race}/apply").status_code == 409
        assert not rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
        revised_hits = rig.index.search(["栖松巷"], (), 5, summary_scope=rig.scope)
        assert revised_hits[0].text == "阿青：居住地点是栖松巷。"
        assert not rig.index.recheck_summary_hits([hit], rig.scope)
        assert rig.index.recheck_summary_hits(revised_hits, rig.scope) == revised_hits
        rig.source.allows = lambda _: False
        assert client.post(f"{endpoint}/{corrected}/undo").status_code == 404
        assert not rig.index.search(["栖松巷"], (), 5, summary_scope=rig.scope)
        assert not rig.index.recheck_summary_hits(revised_hits, rig.scope)
        rig.source.allows = lambda candidate: candidate == rig.key
        assert rig.index.search(["栖松巷"], (), 5, summary_scope=rig.scope) == revised_hits
        _start, summaries, facts = rig.index.summary_reference(rig.scope)
        assert summaries == () and [fact.text for fact in facts] == ["阿青：居住地点是栖松巷。"]
        assert client.get(catalog, params={"q": "晴桂巷"}).json()["items"] == []
        assert client.post(f"{endpoint}/{preview('disable')}/apply").status_code == 200
        removed = preview("remove")
        assert client.post(f"{endpoint}/{removed}/apply").status_code == 200
        assert client.get(catalog, params={"removed": True}).json()["items"][0]["is_removed"]
        assert not rig.index.search(["栖松巷"], (), 5, summary_scope=rig.scope)
        restored = preview("restore")
        assert client.post(f"{endpoint}/{restored}/apply").status_code == 200
        assert not rig.index.search(["栖松巷"], (), 5, summary_scope=rig.scope)
        assert client.post(f"{endpoint}/{removed}/undo").status_code == 409
        assert client.post(f"{endpoint}/{corrected}/undo").status_code == 409
        history = endpoint + "/history"
        params = {"source": hit.source.encode(), "limit": 2}
        page = client.get(history, params=params).json()
        assert page["total"] == 4
        assert [item["plan_id"] for item in page["items"]] == [restored, removed]
        assert [item["can_undo"] for item in page["items"]] == [True, False]
        assert client.post(f"{endpoint}/{restored}/undo").status_code == 200
        assert client.get(history, params=params).json()["items"][0]["undone_at"] is not None
        assert client.get(catalog, params={"removed": True}).json()["total"] == 1
        visible = False
        denied = client.get(history, params=params)
        assert denied.status_code == 404 and "total" not in denied.json()


@pytest.mark.parametrize("state", ("missing", "superseded"))
def test_unavailable_summary_fact_maintenance_is_not_found(rig: Rig, state: str) -> None:
    excerpt = "我目前住在晴桂巷。"
    rig.add("m1", excerpt)
    rig.add("m2", "合成上下文")
    window = rig.window()
    assert rig.index.commit_summary(
        window, parse_delta(_answer("晴桂巷", excerpt), window), rig.source.check_window
    )
    [hit] = rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
    assert hit.source is not None
    rig.index.summary_scope_allowed = rig.source.allows_scope
    source = hit.source

    def can_show(scope: SummaryScope) -> bool:
        return scope == rig.scope

    applied = rig.index.preview_lifecycle(source, "disable", None, can_show, lambda: True)
    pending = rig.index.preview_lifecycle(source, "remove", None, can_show, lambda: True)
    assert applied is not None and pending is not None
    assert rig.index.apply_lifecycle(str(applied["plan_id"]), can_show, lambda: True, undo=False)
    with sqlite3.connect(rig.path) as database:
        if state == "missing":
            database.execute("DELETE FROM inbox_messages WHERE message_id = 'm1'")
        else:
            database.execute("UPDATE memory_summary_facts SET superseded_by = id + 1")

    app = FastAPI()

    async def ready() -> str:
        return "fixture-session"

    register_memory_lifecycle_routes(
        app, ready, rig.index, lambda _: True, lambda _: True, can_show
    )
    endpoint = "/api/resources/memory/maintenance"
    location = {"source": source.encode()}
    with TestClient(app) as client:
        denied = client.get(endpoint + "/history", params=location)
        assert denied.status_code == 404 and "total" not in denied.json()
        preview = client.post(endpoint + "/preview", json=location | {"action": "enable"})
        assert preview.status_code == 404
        assert client.post(f"{endpoint}/{pending['plan_id']}/apply").status_code == 404
        assert client.post(f"{endpoint}/{applied['plan_id']}/undo").status_code == 404


def test_lifecycle_history_follows_application_order_not_preview_order(rig: Rig) -> None:
    source = MemorySource("fixture", "formal", "fact_claims", (26,))
    assert rig.index.publish([HistoricalMemory(source, "原值")]) == 1
    first = rig.index.preview_lifecycle(source, "disable", None, None, lambda: True)
    second = rig.index.preview_lifecycle(source, "correct", "后预览先应用", None, lambda: True)
    assert first is not None and second is not None
    earlier, later = str(first["plan_id"]), str(second["plan_id"])
    assert rig.index.apply_lifecycle(later, None, lambda: True, undo=False)
    rig.clock.advance(timedelta(seconds=1))
    current = rig.index.preview_lifecycle(source, "disable", None, None, lambda: True)
    assert current is not None
    latest = str(current["plan_id"])
    rig.clock.advance(timedelta(seconds=1))
    assert rig.index.apply_lifecycle(latest, None, lambda: True, undo=False)
    with pytest.raises(LifecycleConflictError):
        rig.index.apply_lifecycle(earlier, None, lambda: True, undo=False)
    page = rig.index.lifecycle_history(source, None, lambda: True, 0, 10)
    assert page is not None
    items, total = page
    assert total == 2 and [item.plan_id for item in items] == [latest, later]
    assert [item.can_undo for item in items] == [True, False]
    with sqlite3.connect(rig.path) as database:
        database.execute(
            "UPDATE memory_lifecycle_plans SET applied_at=? WHERE id=?",
            ((rig.clock.now() - timedelta(minutes=1)).isoformat(), latest),
        )
    items, _total = rig.index.lifecycle_history(source, None, lambda: True, 0, 10) or ([], 0)
    assert [item.plan_id for item in items] == [later, latest]


def test_relation_maintenance_cannot_be_bypassed_by_old_endpoints(rig: Rig) -> None:
    first = MemorySource("first", "formal", "relations", (7,))
    second = MemorySource("second", "formal", "relations", (7,))
    assert (
        rig.index.publish(
            [
                HistoricalMemory(
                    first, "阿明却是河岸向导", actor_label="阿明", person_key="first:7"
                ),
                HistoricalMemory(
                    second, "阿明却是远山向导", actor_label="阿明", person_key="second:7"
                ),
            ]
        )
        == 2
    )
    assert rig.index.browse_text_resources("", "", "", "", 0, 10) == ([], 0, {})
    items, total = rig.index.browse_history_page("", "", 0, 10, source_table="relations")
    assert total == 2
    entry_id = next(item.entry_id for item in items if item.source == first)
    assert entry_id is not None
    assert not rig.index.update_resource("history", entry_id, "绕过预览", None)
    assert not rig.index.set_resources_removed([("history", entry_id)], True)

    for action in ("freeze", "protect"):
        plan = rig.index.preview_lifecycle(first, action, None, None, lambda: True)
        assert plan is not None
        relation_plan = str(plan["plan_id"])
        assert rig.index.apply_lifecycle(relation_plan, None, lambda: True, undo=False)
        assert not rig.index.update_resource("history", entry_id, "晚到覆盖", None)
        assert not rig.index.set_resources_removed([("history", entry_id)], True)
        independent = rig.index.preview_lifecycle(second, "disable", None, None, lambda: True)
        assert independent is not None
        identifier = str(independent["plan_id"])
        assert rig.index.apply_lifecycle(identifier, None, lambda: True, undo=False)
        assert rig.index.apply_lifecycle(identifier, None, lambda: True, undo=True)
        assert rig.index.apply_lifecycle(relation_plan, None, lambda: True, undo=True)
    restored = rig.index.get_history(first)
    assert restored is not None and restored.text == "阿明却是河岸向导"


@pytest.mark.parametrize("table", ("fact_claims", "episodes"))
def test_corrected_history_does_not_match_original_substring(rig: Rig, table: str) -> None:
    source = MemorySource("fixture", "formal", table, (25,))
    assert rig.index.publish([HistoricalMemory(source, "旧值由鸢尾石制成")]) == 1
    plan = rig.index.preview_lifecycle(source, "correct", "修订值由蓝铜片制成", None, lambda: True)
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), None, lambda: True, undo=False)
    assert rig.index.browse_text_resources("鸢尾石", table, "", "", 0, 10) == ([], 0, {})
    items, total, counts = rig.index.browse_text_resources("蓝铜片", table, "", "", 0, 10)
    assert total == 1 and counts == {table: 1}
    assert items[0]["text"] == "修订值由蓝铜片制成"
    assert not rig.index.search(["鸢尾石"], (), 5)
    [revised] = rig.index.search(["蓝铜片"], (), 5)
    assert (revised.source, revised.text) == (source, "修订值由蓝铜片制成")


@pytest.mark.parametrize("legacy", ("edit", "batch"))
def test_history_preview_and_undo_reject_a_value_changed_back_by_legacy_edits(
    rig: Rig, legacy: str
) -> None:
    source = MemorySource("fixture", "formal", "fact_claims", (25,))
    assert rig.index.publish([HistoricalMemory(source, "最初的值")]) == 1
    [item] = rig.index.browse_history("", "", 0, 10)
    assert item.entry_id is not None
    preview = rig.index.preview_lifecycle(source, "correct", "修订值", None, lambda: True)
    assert preview is not None
    if legacy == "edit":
        assert rig.index.update_resource("history", item.entry_id, None, False)
        assert rig.index.update_resource("history", item.entry_id, None, True)
    else:
        assert rig.index.set_resources_removed([("history", item.entry_id)], True)
        assert rig.index.set_resources_removed([("history", item.entry_id)], False)
    with pytest.raises(LifecycleConflictError):
        rig.index.apply_lifecycle(str(preview["plan_id"]), None, lambda: True, undo=False)
    current = rig.index.preview_lifecycle(source, "correct", "修订值", None, lambda: True)
    assert current is not None
    current_id = str(current["plan_id"])
    assert rig.index.apply_lifecycle(current_id, None, lambda: True, undo=False)
    if legacy == "edit":
        assert rig.index.update_resource("history", item.entry_id, "更新的值", None)
        assert rig.index.update_resource("history", item.entry_id, "修订值", None)
    else:
        assert rig.index.set_resources_removed([("history", item.entry_id)], True)
        assert rig.index.set_resources_removed([("history", item.entry_id)], False)
    with pytest.raises(LifecycleConflictError):
        rig.index.apply_lifecycle(current_id, None, lambda: True, undo=True)


def test_corrected_fact_enters_the_next_summary_reference_as_revised_text(rig: Rig) -> None:
    excerpt = "我目前住在晴桂巷。"
    rig.add("m1", excerpt)
    rig.add("m2", "合成上下文")
    window = rig.window()
    assert rig.index.commit_summary(
        window, parse_delta(_answer("晴桂巷", excerpt), window), rig.source.check_window
    )
    [hit] = rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope)
    assert hit.source is not None
    rig.index.summary_scope_allowed = rig.source.allows_scope

    def can_show(scope: SummaryScope) -> bool:
        return scope == rig.scope

    revised = "阿青：居住地点是栖松巷。"
    plan = rig.index.preview_lifecycle(hit.source, "correct", revised, can_show, lambda: True)
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), can_show, lambda: True, undo=False)
    rig.add("m3", "今天天气不错。")
    rig.add("m4", "另一条合成上下文")
    following = rig.window()
    assert [fact.text for fact in following.previous_facts] == [revised]
    assert following.previous_summaries == ()


def test_older_plan_can_be_undone_after_newer_plan_is_undone(rig: Rig) -> None:
    source = MemorySource("fixture", "formal", "fact_claims", (27,))
    assert rig.index.publish([HistoricalMemory(source, "原值")]) == 1

    def preview(action: LifecycleAction, text: str | None = None) -> str:
        plan = rig.index.preview_lifecycle(source, action, text, None, lambda: True)
        assert plan is not None
        return str(plan["plan_id"])

    def run(plan: str, *, undo: bool = False) -> None:
        assert rig.index.apply_lifecycle(plan, None, lambda: True, undo=undo)

    older = preview("disable")
    run(older)
    newer = preview("correct", "较新的修订")
    run(newer)
    run(newer, undo=True)
    run(older, undo=True)
    [restored] = rig.index.browse_history("", "", 0, 10)
    assert restored.text == "原值" and restored.is_enabled

    late = preview("correct", "迟到的修订")
    interim = preview("disable")
    run(interim)
    run(interim, undo=True)
    with pytest.raises(LifecycleConflictError):
        run(late)
    [unchanged] = rig.index.browse_history("", "", 0, 10)
    assert unchanged.text == "原值" and unchanged.is_enabled

    first = preview("disable")
    run(first)
    second = preview("enable")
    run(second)
    third = preview("disable")
    run(third)
    operations, _ = rig.index.lifecycle_history(source, None, lambda: True, 0, 10) or ([], 0)
    assert [item.plan_id for item in operations if item.can_undo] == [third]
    with pytest.raises(LifecycleConflictError):
        run(first, undo=True)
    for identifier in (third, second, first):
        run(identifier, undo=True)


@pytest.mark.asyncio
async def test_failed_cursor_write_rolls_back_accepted_facts(rig: Rig) -> None:
    excerpt = "我目前住在晴桂巷。"
    rig.add("m1", excerpt)
    rig.add("m2", "配套聊天上下文")

    async def answer(request: OrganRequest) -> OrganResponse:
        assert excerpt in request.prompt
        return OrganResponse(request.organ_id, _proposal("晴桂巷"))

    with sqlite3.connect(rig.path) as connection:
        connection.execute("""CREATE TRIGGER synthetic_write_error
            BEFORE INSERT ON memory_summary_cursors BEGIN
                SELECT RAISE(ABORT, 'synthetic rollback');
            END""")
    assert not (await rig.runner.run(answer, _PREFERENCE)).completed
    assert rig.index.summary_reference(rig.scope) == (0, (), ())
    with sqlite3.connect(rig.path) as connection:
        assert connection.execute("SELECT count(*) FROM memory_summary_facts").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM memory_summary_deltas").fetchone() == (0,)
        connection.execute("DROP TRIGGER synthetic_write_error")
    assert (await rig.runner.run(answer, _PREFERENCE)).completed
    assert rig.index.summary_reference(rig.scope)[0] == 2


def test_dynamic_runtime_graph_relations_recalled(rig: Rig) -> None:
    rig.add("m1", "我目前住在晴桂巷。")
    rig.add("m2", "合成上下文")
    window = rig.window()
    assert rig.index.commit_summary(
        window,
        parse_delta(_answer("晴桂巷", "我目前住在晴桂巷。"), window),
        rig.source.check_window,
    )
    hits = rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)
    assert [hit.text for hit in hits] == ["阿青：居住地点是晴桂巷。"]
    assert hits[0].is_summary_fact and hits[0].evidence[0].reference == "m1"

    rig.add("m3", "我搬到梧桐路。")
    rig.add("m4", "合成上下文")
    window = rig.window()
    answer = _answer("梧桐路", "我搬到梧桐路。", message="m3", replaces=1)
    assert rig.index.commit_summary(window, parse_delta(answer, window), rig.source.check_window)
    assert not rig.index.search_graph_recall(("晴桂巷",), 3, summary_scope=rig.scope)
    assert [
        hit.text for hit in rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)
    ] == ["阿青：居住地点是梧桐路。"]
    rig.source.allows = lambda _: False
    assert not rig.index.search_graph_recall(("阿青",), 3, summary_scope=rig.scope)


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.parametrize("switch", ["consolidation_enabled", "consolidation_extract_enabled"])
async def test_stopped_producer_preserves_active_reads(
    rig: Rig, switch: str, request: pytest.FixtureRequest
) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.add("m1", "我目前住在晴桂巷。")
    rig.add("m2", "第二条。")
    window = rig.window()
    payload = json.loads(_answer("晴桂巷", "我目前住在晴桂巷。"))
    payload["summary"] = "住址条目记录了晴桂巷。"
    delta = parse_delta(json.dumps(payload), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    items = rig.index.knowledge_missing("stable")
    assert len(items) == 2
    await rig.index.publish_knowledge_vectors("stable", items, [(1.0,), (1.0,)])
    rig.index.close()
    config = rig.runner.config.model_copy(update={switch: False})
    rig.index = MemoryIndex(rig.path, rig.timeline, rig.clock, config=config)
    rig.index.open()
    request.addfinalizer(rig.index.close)
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_evidence = rig.source.check_evidence
    for allowed in (True, False):
        if not allowed:
            rig.inbox.mark_recalled(rig.key, "m1")
        assert (
            bool(rig.index.search(["晴桂巷"], (), 5, summary_scope=rig.scope, fact_only=True))
            == allowed
        )
        assert (
            bool(rig.index.search(["住址条目"], (), 5, summary_scope=rig.scope, fact_only=False))
            == allowed
        )
        assert bool(rig.index.search_graph_recall(["阿青"], 5, summary_scope=rig.scope)) == allowed
        vectors = rig.index.search_knowledge_vectors("stable", (1.0,), 5, summary_scope=rig.scope)
        assert len(vectors) == (2 if allowed else 0)
        assert len(rig.index.recent_reflection_material()) == (2 if allowed else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("rig", [True], indirect=True)
async def test_runtime_paragraph_card_maintenance_matches_sparse_vectors_and_original(
    rig: Rig,
) -> None:
    rig.index.summary_scope_allowed = lambda scope: scope == rig.scope
    rig.add("m1", "我目前住在晴桂巷。")
    rig.add("m2", "消息补足窗口。", outgoing=True)
    window = rig.window()
    payload = json.loads(_answer("晴桂巷", "我目前住在晴桂巷。"))
    payload["summary"] = "合成段落记述了阿青居住晴桂巷的近况。"
    delta = parse_delta(json.dumps(payload), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    paragraph_source = MemorySource("aureus", "memory", "summary_deltas", (1,))

    def allowed(scope: SummaryScope) -> bool:
        return scope == rig.scope

    rows, total, counts = rig.index.browse_text_resources(
        "", "paragraphs", "", "", 0, 10, can_show_summary=allowed
    )
    assert total == 1 and counts == {"paragraphs": 1}
    assert rows[0]["kind"] == "summary_delta" and rows[0]["text"] == delta.summary
    batch = rig.index.knowledge_missing("cards")
    await rig.index.publish_knowledge_vectors("cards", batch, [[1.0] for _ in batch])
    assert paragraph_source in {
        hit.source
        for hit in rig.index.search_knowledge_vectors("cards", [1.0], 10, summary_scope=rig.scope)
    }

    def change(action: LifecycleAction, text: str | None = None) -> None:
        plan = rig.index.preview_lifecycle(paragraph_source, action, text, allowed, lambda: True)
        assert plan is not None
        assert rig.index.apply_lifecycle(str(plan["plan_id"]), allowed, lambda: True, undo=False)

    change("correct", "修订段落说明当前居住地点。")
    assert not rig.index.search(["合成段落"], (), 10, summary_scope=rig.scope, fact_only=False)
    assert (
        rig.index.search(["修订段落"], (), 10, summary_scope=rig.scope, fact_only=False)[0].source
        == paragraph_source
    )
    assert paragraph_source not in {
        hit.source
        for hit in rig.index.search_knowledge_vectors("cards", [1.0], 10, summary_scope=rig.scope)
    }
    change("disable")
    assert not rig.index.search(["修订段落"], (), 10, summary_scope=rig.scope, fact_only=False)
    assert rig.index.search(["晴桂巷"], (), 10, summary_scope=rig.scope, fact_only=True)
    change("enable")
    assert rig.index.search(["修订段落"], (), 10, summary_scope=rig.scope, fact_only=False)
    change("remove")
    assert not rig.index.search(["修订段落"], (), 10, summary_scope=rig.scope, fact_only=False)
    removed, total, _ = rig.index.browse_text_resources(
        "", "paragraphs", "", "", 0, 10, can_show_summary=allowed, removed=True
    )
    assert total == 1 and removed[0]["is_removed"]
    for check, expected in ((allowed, {"legacy_removed": 1}), (lambda _: False, {})):
        rows, total, counts = rig.index.browse_text_resources(
            "",
            "paragraphs",
            "",
            "enabled",
            0,
            10,
            can_show_summary=check,
            include_legacy_count=True,
        )
        assert not rows and total == 0 and counts == expected
    assert rig.index.search(["晴桂巷"], (), 10, summary_scope=rig.scope, fact_only=True)
    with closing(sqlite3.connect(rig.path)) as conn:
        assert (
            conn.execute("SELECT summary FROM memory_summary_deltas WHERE id=1").fetchone()[0]
            == delta.summary
        )
    assert rig.index.summary_resource(paragraph_source, lambda _: False) is None


@pytest.mark.parametrize("rig", [True], indirect=True)
@pytest.mark.asyncio
@pytest.mark.parametrize("remove_parent", [False, True])
async def test_erase_summary_fact_and_prevent_replay_and_late_vectors(
    rig: Rig, remove_parent: bool
) -> None:
    def allowed(scope: SummaryScope) -> bool:
        return scope == rig.scope

    rig.index.summary_scope_allowed = allowed
    window, delta = _pending_summary(rig)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)
    items, _, _ = rig.index.browse_text_resources("", "", "", "", 0, 10, can_show_summary=allowed)
    targets = sorted((r["kind"], r["entry_id"], r["removal_version"]) for r in items)
    assert [k for k, _, _ in targets] == ["summary", "summary_delta"]
    vectors = rig.index.knowledge_missing("test")
    assert len(vectors) == 2
    await rig.index.publish_knowledge_vectors("test", vectors, [[1.0] for _ in vectors])
    assert not rig.index.permanently_remove(targets, lambda _: False)
    assert rig.index.permanently_remove(targets if remove_parent else targets[:1], allowed)
    await rig.index.publish_knowledge_vectors("test", vectors, [[1.0] for _ in vectors])
    with closing(sqlite3.connect(rig.path)) as conn, conn:
        assert conn.execute("SELECT count(*) FROM memory_knowledge_vectors").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM memory_summary_facts").fetchone() == (0,)
        assert conn.execute(
            "SELECT summary,entities,relations FROM memory_summary_deltas"
        ).fetchone() == ("", "[]", "[]")
        conn.execute("DELETE FROM memory_summary_cursors")
    rig.index.close()
    rig.index.open()
    replay = rig.window()
    assert replay.messages == window.messages
    changed = delta.model_copy(update={"summary": "A paraphrased reference."})
    assert await rig.index.async_commit_summary_count(replay, changed, rig.source.check_window) == 0
    rig.add("m3", window.messages[0].content)
    rig.add("m4", "Different context")
    next_window = rig.window()
    proposal = parse_delta(
        _answer(delta.facts[0].value, window.messages[0].content, message="m3"), next_window
    )
    assert (
        await rig.index.async_commit_summary_count(next_window, proposal, rig.source.check_window)
        == 1
    )
    rows, _, _ = rig.index.browse_text_resources(
        "", "fact_claims", "", "", 0, 10, can_show_summary=allowed
    )
    assert len(rows) == 1 and rows[0]["entry_id"] > 1


def test_removing_one_fact_preserves_sibling_and_rechecks_parent_edits(rig: Rig) -> None:
    def allowed(scope: SummaryScope) -> bool:
        return scope == rig.scope

    rig.index.summary_scope_allowed = allowed
    rig.add("m1", "我住在北城。")
    rig.add("m2", "我喜欢滑雪。")
    window = rig.window()
    payload = json.loads(_answer("北城", "我住在北城。"))
    payload["facts"].append(
        {
            "fact_id": "f2",
            "text": "阿青：爱好是滑雪。",
            "predicate": "爱好",
            "value": "滑雪",
            "source": {"message_id": "m2", "sender_id": "200", "excerpt": "我喜欢滑雪。"},
            "image_evidence": [],
        }
    )
    payload["summary"] = "阿青居住北城，爱好滑雪。"
    delta = parse_delta(json.dumps(payload), window)
    assert rig.index.commit_summary(window, delta, rig.source.check_window)

    def selected() -> list[tuple[str, int, str]]:
        rows, _, _ = rig.index.browse_text_resources(
            "北城", "fact_claims", "", "", 0, 10, can_show_summary=allowed
        )
        return [(r["kind"], r["entry_id"], r["removal_version"]) for r in rows]

    stale = selected()
    paragraph = MemorySource("aureus", "memory", "summary_deltas", (1,))
    plan = rig.index.preview_lifecycle(
        paragraph, "correct", "Synthetic revised text", allowed, lambda: True
    )
    assert plan is not None
    assert rig.index.apply_lifecycle(str(plan["plan_id"]), allowed, lambda: True, undo=False)
    assert not rig.index.permanently_remove(stale, allowed)
    assert rig.index.permanently_remove(selected(), allowed)
    rows, total, _ = rig.index.browse_text_resources(
        "", "", "", "", 0, 10, can_show_summary=allowed
    )
    assert total == 1 and rows[0]["text"] == delta.facts[1].text
    with closing(sqlite3.connect(rig.path)) as conn:
        assert conn.execute("SELECT previous,proposed FROM memory_lifecycle_plans").fetchall() == [
            ("{}", "{}")
        ]
        assert conn.execute("SELECT count(*) FROM memory_edits").fetchone() == (0,)
