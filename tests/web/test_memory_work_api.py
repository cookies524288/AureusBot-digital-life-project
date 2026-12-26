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
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE, PlatformSummarySource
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
HISTORY = "/api/resources/memory/backfill"
PREVIEW = HISTORY + "/preview"
START = HISTORY + "/start"
STATUS = WORK + "?include_history=true&include_stages=true"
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
    inbox: InboxStore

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
            yield WorkRig(rig, client, memory, paused, bridge, allowed, inbox)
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


def _history(work: WorkRig, rooms: int = 1) -> None:
    source = PlatformSummarySource(work.inbox, work.memory, clock=work.rig.clock)
    source.allows = work.allowed.__contains__
    work.memory.summary_scope_allowed = source.allows_scope
    work.memory.summary_evidence = source.check_evidence
    work.allowed.remove(ROUTE)
    for index in range(rooms):
        room = replace(ROUTE, recipient_id=f"history-{index}")
        work.allowed.add(room)
        for number, trust in enumerate((TrustLevel.VERIFIED_USER, TrustLevel.VERIFIED_CONTACT)):
            assert work.inbox.add(
                Perception(
                    "qq",
                    "private-author",
                    "private-record",
                    VisibilityScope.GROUP,
                    trust,
                    route=MessageRoute(
                        room.account_id, room.kind, room.recipient_id, f"msg-{index}-{number}"
                    ),
                ),
                conversation_name=f"合成历史群{index}",
            )
    with work.memory.write_tx("test.cutover") as conn:
        conn.execute(
            """UPDATE memory_summary_cutover SET sequence=(SELECT max(id) FROM inbox_messages)
               WHERE family='inbox'"""
        )


def _login(work: WorkRig) -> TestClient:
    client = work.client
    assert client.post("/api/login", json={"password": GOOD}).is_success
    client.headers.update(ORIGIN)
    return client


def test_preview_read_only(work: WorkRig) -> None:
    _history(work, 21)
    client = work.client
    body = {"mode": "priority"}
    assert client.post(PREVIEW, json=body, headers=ORIGIN).status_code == 401
    assert client.post("/api/login", json={"password": GOOD}).is_success
    assert client.post(PREVIEW, json=body).status_code == 403
    client.headers.update(ORIGIN)
    assert "history" not in client.get(WORK).json() and "stages" not in client.get(WORK).json()
    with work.memory.read_connection() as conn:
        version = conn.execute("PRAGMA data_version").fetchone()[0]
        response = client.get(STATUS)
        assert response.status_code == 200
        status = response.json()
        assert not status["history"]["jobs"] and len(status["history"]["conversations"]) == 21
        assert status["stages"] == {
            "eligible": 42,
            "reserved": 1,
            "accepted": 1,
            "rejected": 0,
            "held": 0,
            "disabled": 0,
            "recallable": 0,
        }
        preview = client.post(PREVIEW, json=body)
        assert preview.is_success and preview.headers["cache-control"] == "no-store"
        plan = preview.json()
        assert plan["eligible"] == plan["excluded"] == plan["windows"] == plan["total"] == 21
        assert plan["estimated_cost"] is None and plan["input_chars"] > 0
        assert len(plan["bounds"]) == 20
        page = client.post(PREVIEW, json={"reference": plan["reference"], "offset": 20})
        assert page.is_success and page.json()["reference"] == plan["reference"]
        assert len(page.json()["bounds"]) == 1
        bounds = plan["bounds"] + page.json()["bounds"]
        assert len({row["conversation"] for row in bounds}) == 21
        assert all(row["eligible"] == 1 for row in bounds)
        assert all(row["end"] == row["start"] + 1 for row in bounds)
        for text in (response.text, preview.text, page.text):
            assert "synthetic-" not in text and "private-" not in text and "history-" not in text
        assert not client.get(STATUS).json()["history"]["jobs"]
        assert conn.execute("PRAGMA data_version").fetchone()[0] == version


def test_confirmed_selection(work: WorkRig) -> None:
    _history(work, 2)
    client = _login(work)
    choose = client.get(STATUS).json()["history"]["conversations"][0]
    for invalid in (
        {"mode": "all", "conversation": choose["key"]},
        {"mode": "selected"},
        {"mode": "selected", "person": " "},
        {"mode": "selected", "from_date": "2026-01-02", "before_date": "2026-01-01"},
        {"mode": "priority", "extra": 1},
    ):
        assert client.post(PREVIEW, json=invalid).status_code == 422
    plan = client.post(PREVIEW, json={"mode": "selected", "conversation": choose["key"]}).json()
    assert plan["eligible"] == 2 and plan["windows"] == 1 and plan["excluded"] == 0
    assert plan["bounds"][0]["conversation"] == choose["label"]
    body = {"reference": plan["reference"]}
    assert client.post(START, json=body).status_code == 422
    assert client.post(START, json={**body, "confirmed_count": 0}).status_code == 422
    assert client.post(START, json={**body, "confirmed_count": 1}).status_code == 409
    body["confirmed_count"] = plan["eligible"]
    work.rig.heartbeat.maintenance_paused = True
    assert not client.get(STATUS).json()["history"]["can_start"]
    assert client.post(START, json=body).status_code == 409
    work.rig.heartbeat.maintenance_paused = False
    assert not client.get(STATUS).json()["history"]["jobs"]
    result = client.post(START, json=body)
    assert result.is_success
    job = result.json()
    assert job["mode"] == "selected" and job["state"] == "running" and job["outstanding"] == 2
    assert client.post(START, json=body).json() == job
    status = client.get(STATUS).json()
    assert status["history"]["jobs"] == [job]
    assert status["stages"]["eligible"] == status["stages"]["reserved"] == 2
    assert client.post(PREVIEW, json={"mode": "all"}).json()["eligible"] == 2
    work.allowed.clear()
    narrowed = client.get(STATUS).json()
    assert not narrowed["history"]["jobs"] and not narrowed["history"]["conversations"]
    assert narrowed["stages"]["eligible"] == 0 and narrowed["stages"]["reserved"] == 1
    assert (
        client.post(f"{HISTORY}/{job['key']}/pause", json={"revision": job["revision"]}).status_code
        == 404
    )
    assert (
        client.post(PREVIEW, json={"mode": "selected", "conversation": choose["key"]}).status_code
        == 404
    )


def test_stale_history_and_empty_selection(work: WorkRig) -> None:
    _history(work)
    client = _login(work)
    plan = client.post(PREVIEW, json={"mode": "all"}).json()
    body = {"reference": plan["reference"], "confirmed_count": plan["eligible"]}
    [room] = work.allowed
    work.inbox.mark_recalled(room, "msg-0-0")
    assert client.post(START, json=body).status_code == 409
    assert (
        client.post(PREVIEW, json={"reference": plan["reference"], "offset": 0}).status_code == 409
    )
    empty = client.post(PREVIEW, json={"mode": "priority"}).json()
    assert empty["eligible"] == empty["windows"] == 0 and empty["bounds"] == []
    assert (
        client.post(START, json={"reference": empty["reference"], "confirmed_count": 1}).status_code
        == 409
    )
    assert not client.get(STATUS).json()["history"]["jobs"]


def test_pause_cancel_restart(work: WorkRig) -> None:
    _history(work)
    client = _login(work)
    plan = client.post(PREVIEW, json={"mode": "all"}).json()
    job = client.post(START, json={"reference": plan["reference"], "confirmed_count": 2}).json()
    path = f"{HISTORY}/{job['key']}/"
    initial = {"revision": job["revision"]}
    paused = client.post(path + "pause", json=initial)
    assert paused.json()["state"] == "paused"
    assert client.post(path + "resume", json=initial).status_code == 409
    resumed = client.post(path + "resume", json={"revision": paused.json()["revision"]}).json()
    assert resumed["state"] == "running" and resumed["outstanding"] == 2
    work.memory.recover_interrupted_history()
    [current] = client.get(STATUS).json()["history"]["jobs"]
    assert (
        current["state"] == "paused" and current["outstanding"] == 2 and current["processed"] == 0
    )
    assert current["revision"] > resumed["revision"]
    work.rig.heartbeat.maintenance_paused = True
    assert client.post(path + "resume", json={"revision": current["revision"]}).status_code == 409
    cancelled = client.post(path + "cancel", json={"revision": current["revision"]}).json()
    assert cancelled["state"] == "cancelled" and cancelled["outstanding"] == 0
    work.rig.heartbeat.maintenance_paused = False
    assert client.post(path + "resume", json={"revision": cancelled["revision"]}).status_code == 409
    assert client.get(STATUS).json()["stages"]["eligible"] == 2


def test_narrowed_job_counts_and_controls(work: WorkRig) -> None:
    _history(work, 2)
    client = _login(work)
    plan = client.post(PREVIEW, json={"mode": "all"}).json()
    confirmation = {"reference": plan["reference"], "confirmed_count": 4}
    job = client.post(START, json=confirmation).json()
    assert job["windows"] == 2 and job["outstanding"] == 4
    removed = work.allowed.pop()
    [visible] = client.get(STATUS).json()["history"]["jobs"]
    assert visible["windows"] == 1 and visible["outstanding"] == 2
    assert client.post(START, json=confirmation).status_code == 404
    path = f"{HISTORY}/{job['key']}/"
    receipt = client.post(path + "pause", json={"revision": visible["revision"]}).json()
    assert receipt["windows"] == 1 and receipt["state"] == "paused"
    cancelled = client.post(path + "cancel", json={"revision": receipt["revision"]}).json()
    assert cancelled["state"] == "cancelled" and cancelled["outstanding"] == 0
    work.allowed.add(removed)
    [whole] = client.get(STATUS).json()["history"]["jobs"]
    assert whole["state"] == "cancelled" and whole["windows"] == 2
    assert client.get(STATUS).json()["stages"]["eligible"] == 4
