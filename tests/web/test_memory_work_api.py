"""Authenticated, authorized and revision-bound memory production inspection."""

from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aureus.common.sqlite import write_transaction
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.memory import MemoryIndex
from aureus.memory.person_work import enqueue_receipt, ready_receipts, reserve_receipts
from aureus.memory.summary_protocol import SummaryMessage, SummaryWindow
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    WorkItem,
    WorkOutcome,
    get_work,
    record_dispatch,
    reserve_window,
    settle_work,
)
from aureus.timeline import VisibilityScope
from aureus.web.server import create_app_from_context
from tests.web.test_timeline_api import GOOD, NOW, CountingBridge, Rig

FLOW = "/api/resources/memory/flow"
WORK = "/api/resources/memory/work"
ORIGIN = {"origin": "http://testserver"}
ROUTE = ConversationKey("qq", "synthetic-account", "group", "synthetic-room")


@dataclass
class WorkRig:
    rig: Rig
    client: TestClient
    memory: MemoryIndex
    item: WorkItem
    bridge: CountingBridge
    allowed: set[ConversationKey]

    def state(self) -> WorkItem:
        with self.memory.read_connection() as conn:
            return get_work(conn, self.item.key)


@pytest.fixture
def work(tmp_path: Path) -> Iterator[WorkRig]:
    db = tmp_path / "aureus.db"
    allowed = {ROUTE}
    bridge = CountingBridge()
    rig = Rig(tmp_path, bridge=bridge, allows=allowed.__contains__)
    queue = DatabaseWriteQueue(db)
    memory = MemoryIndex(db, rig.timeline, rig.clock, write_queue=queue)
    memory.open()
    try:
        inbox = InboxStore(db, rig.clock)
        inbox.add(
            Perception(
                "qq",
                "synthetic-author",
                "private-original",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute(ROUTE.account_id, ROUTE.kind, ROUTE.recipient_id, "private-id"),
            ),
            conversation_name="合成群聊",
        )
        with write_transaction(db, operation="test.work") as conn:
            for route in (replace(ROUTE, recipient_id="invisible"), ROUTE):
                part = Partition("inbox", (route.language_scope_key(), VisibilityScope.GROUP))
                row = reserve_window(conn, part, 0, (SourceRef(1, "private-revision"),), NOW)
                charged = record_dispatch(conn, row, NOW, 1)
                outcome = WorkOutcome(reason="format", field="facts")
                settle_work(conn, row.key, charged.revision, outcome, NOW)
            paused = get_work(conn, row.key)
            web = Partition("timeline", WEB_PRIVATE_SCOPE)
            complete = reserve_window(conn, web, 0, (SourceRef(7, "web"),), NOW)
            settle_work(conn, complete.key, complete.revision, WorkOutcome(committed_ids=(8,)), NOW)
            reserve_window(conn, web, 7, (SourceRef(9, "web-next"),), NOW + timedelta(seconds=1))
        stores = replace(rig.context.stores, resource_memory=memory, inbox_store=inbox)
        app = create_app_from_context(replace(rig.context, stores=stores))
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            yield WorkRig(rig, client, memory, paused, bridge, allowed)
    finally:
        queue.close()
        memory.close()
        rig.close()


def test_work_visibility_and_counts(work: WorkRig) -> None:
    client = work.client
    assert client.get(WORK).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.get(WORK, headers={"origin": "https://invalid.test"}).status_code == 403
    for params in ("offset=-1", "limit=0", "limit=101", "state=anything"):
        assert client.get(f"{WORK}?{params}").status_code == 422
    assert "production" not in client.get(FLOW).json()
    counts = client.get(FLOW + "?include_work=true").json()["production"]
    assert counts["pending_count"] == 2
    assert counts["completed_count"] == counts["accepted_count"] == counts["paused_count"] == 1
    assert counts["oldest_eligible_at"] and counts["last_success_at"]
    first = client.get(WORK + "?limit=1")
    assert first.headers["cache-control"] == "no-store"
    assert first.json()["total"] == 3
    assert first.json()["rows"][0]["scope"] == "网页私聊"
    assert len(client.get(WORK + "?offset=1&limit=100").json()["rows"]) == 2
    receipt = client.get(WORK + "?state=paused")
    assert "private-" not in receipt.text and "synthetic-" not in receipt.text
    assert receipt.json()["total"] == 1 and receipt.json()["status"] == "等待空闲"
    [row] = receipt.json()["rows"]
    assert row["scope"] == "QQ 群聊 · 合成群聊" and row["can_resume"]
    assert (row["attempts"], row["reason"], row["field"]) == (1, "format", "facts")
    assert "refs" not in row and "checkpoint" not in row
    assert work.bridge.reads[-1] == "memory.work_status"
    work.allowed.clear()
    assert client.get(WORK + "?state=paused").json()["total"] == 0
    assert client.get(FLOW + "?include_work=true").json()["production"]["paused_count"] == 0
    assert work.state() == work.item


def test_stale_and_duplicate_requests(work: WorkRig) -> None:
    client = work.client
    url = f"{WORK}/{work.item.key}/resume"
    body = {"revision": work.item.revision, "reviewed": True}
    assert client.post(url, json=body, headers=ORIGIN).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    assert client.post(url, json=body).status_code == 403
    assert client.post(f"{WORK}/invalid/resume", json=body, headers=ORIGIN).status_code == 422
    missing = f"{WORK}/{'0' * 64}/resume"
    assert client.post(missing, json=body, headers=ORIGIN).status_code == 404
    for value in (False, 1, None, "yes"):
        assert client.post(url, json={**body, "reviewed": value}, headers=ORIGIN).status_code == 422
    work.allowed.clear()
    assert client.post(url, json=body, headers=ORIGIN).status_code == 404
    work.allowed.add(ROUTE)
    work.rig.heartbeat.maintenance_paused = True
    assert client.post(url, json=body, headers=ORIGIN).status_code == 409
    [paused] = client.get(WORK + "?state=paused").json()["rows"]
    assert not paused["can_resume"]
    work.rig.heartbeat.maintenance_paused = False
    work.memory.active_summary_work = work.item.key
    assert client.post(url, json=body, headers=ORIGIN).status_code == 409
    work.memory.active_summary_work = None
    assert work.state() == work.item
    changed = client.post(url, json=body, headers=ORIGIN)
    assert changed.status_code == 200 and changed.json() == {
        "key": work.item.key,
        "revision": work.item.revision + 1,
        "state": "pending",
    }
    assert client.post(url, json=body, headers=ORIGIN).status_code == 409
    current = work.state()
    assert current.reviewed == 1 and current.attempts == 1 and current.attempt_limit == 2


def test_attempt_gates_use_the_reviewed_work_purpose(
    work: WorkRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = SummaryMessage(15, "private-id", "private-user", "合成用户", "合成原件", True)
    part = Partition("timeline", WEB_PRIVATE_SCOPE)
    with work.memory.write_tx("test.memory_work") as conn:
        assert enqueue_receipt(conn, part, "synthetic-reply", message, 11, NOW)
        batch = ready_receipts(conn, NOW, lambda _: True)
        assert batch is not None
        window = SummaryWindow(part.scope, 14, (message,), targets=(15,), receipts=batch)
        row = reserve_receipts(conn, batch, window, NOW)
        charged = record_dispatch(conn, row, NOW, 1)
        settle_work(conn, row.key, charged.revision, WorkOutcome(reason="format"), NOW)

    def status(purpose: str) -> tuple[str, bool]:
        return ("缺少回复后提取模型", False) if purpose == "person" else ("等待空闲", True)

    client = work.client
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    monkeypatch.setattr(work.rig.heartbeat, "memory_work_status", status)
    response = client.get(WORK + "?state=paused")
    assert "private-" not in response.text and "synthetic-reply" not in response.text
    assert response.json()["person_status"] == "缺少回复后提取模型"
    items = {item["purpose"]: item for item in response.json()["rows"]}
    assert items["summary"]["can_resume"] and not items["person"]["can_resume"]
    body = {"revision": items["person"]["revision"], "reviewed": True}
    denied = client.post(f"{WORK}/{row.key}/resume", json=body, headers=ORIGIN)
    assert denied.status_code == 409 and "缺少回复后提取模型" in denied.text
