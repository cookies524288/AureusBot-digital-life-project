"""Order resource maintenance commits against the last read and draft claim (R121)."""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from threading import Event, get_ident

import httpx
import pytest
from fastapi import FastAPI, Request

from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
)
from aureus.heartbeat import Heartbeat
from aureus.heartbeat.conversation_round import _ThoughtOutcome
from aureus.heartbeat.events import EVENT_PLANNING_INTERRUPTED, EVENT_REPLY_REFERENCE
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource, resource_changes
from aureus.memory.edits import MemoryKind
from aureus.timeline import ActorType
from aureus.web.resource_api import ResourceStores, register_resource_routes
from tests.heartbeat.test_draft_recall import _finish_draft, _graph, _pause_adoption
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.heartbeat.test_recall_integrity import _enable_vectors
from tests.memory.test_bundle_interop import TEXT, _make_bundle, _png
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _no_pending_readers_or_writers(env: MemoryEnv) -> Iterator[None]:
    yield
    assert env.index.database_path not in resource_changes._active
    assert env.index.database_path not in resource_changes._committing


@asynccontextmanager
async def _after_last_read(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, term: str, expected: str
) -> AsyncIterator[Heartbeat]:
    env.organs.keywords = [term]
    rig = env.build()
    await _finish_draft(rig, term)
    assert expected in dialogue_text(env.organs.requests[-1])
    original = rig._thought
    assert original is not None
    outcome = original.task.result()
    assert isinstance(outcome, _ThoughtOutcome) and outcome.selected_recall is not None
    batches = [
        batch
        for batch in outcome.selected_recall.retained
        if any(hit.requires_resource_recheck for hit in batch.hits)
    ]
    assert batches
    ready, resume = Event(), Event()
    loop_thread = get_ident()
    read = env.index.recheck_resource_hits
    calls = 0

    def hold(hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        nonlocal calls
        assert get_ident() != loop_thread
        result = read(hits)
        assert result == list(hits)
        calls += 1
        if calls == len(batches):
            ready.set()
            assert resume.wait(timeout=10)
        return result

    monkeypatch.setattr(env.index, "recheck_resource_hits", hold)
    task = asyncio.create_task(rig.beat())
    try:
        assert await asyncio.to_thread(ready.wait, 5)
        assert rig._thought is original and not env.sent
        yield rig
    finally:
        resume.set()
        await asyncio.wait_for(task, timeout=5)
    assert calls == len(batches)
    assert not rig.is_thinking


def _assert_delivery(env: MemoryEnv, *, sent: bool) -> None:
    replies = [event for event in env.records("message") if event.actor_type == ActorType.ME]
    assert len(env.sent) == len(replies) == len(env.records(EVENT_REPLY_REFERENCE)) == int(sent)
    assert len(env.records(EVENT_PLANNING_INTERRUPTED)) == int(not sent)


async def test_batch_route_withdraws_after_final_read(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    app = FastAPI()

    async def require_session(request: Request) -> str:
        assert request.cookies.get("session") == "owner"
        return "owner"

    register_resource_routes(
        app,
        require_session,
        ResourceStores(memory=env.index),
        same_origin=lambda request: request.headers.get("origin") == "http://testserver",
    )
    async with (
        _after_last_read(env, monkeypatch, "Cobalt", note.content) as rig,
        httpx.AsyncClient(
            base_url="http://testserver",
            transport=httpx.ASGITransport(app=app),
            headers={"origin": "http://testserver"},
            cookies={"session": "owner"},
        ) as client,
    ):
        route = "/api/resources/memory"
        response = await client.patch(
            route + "/batch",
            json={"targets": [{"kind": "live", "entry_id": note.id}], "removed": True},
        )
        assert response.status_code == 200 and response.json() == {"changed": 1}
        removed = await client.get(route, params={"kind": "all", "removed": True, "q": "Cobalt"})
        [row] = removed.json()["items"]
        assert row["entry_id"] == note.id and not row["is_recallable"]
        assert rig.is_thinking and not env.sent
    _assert_delivery(env, sent=False)


@pytest.mark.parametrize("kind", ["live", "history"])
@pytest.mark.parametrize("change", ["other", "same", "remove", "disable", "edit", "permanent"])
async def test_only_selected_resource_changes_reject_draft(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, kind: MemoryKind, change: str
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    item = HistoricalMemory(MemorySource("fixture", "memory", "episodes", (1,)), "Amber note")
    env.index.publish([item])
    env.index_more()
    target = note.content if kind == "live" else item.text
    term = target.split()[0]
    [row], _, _ = env.index.browse_text_resources(term, "", "", "", 0, 10)
    assert row["entry_id"] == note.id == 1
    writer = MemoryIndex(env.database, env.timeline, env.clock)
    async with _after_last_read(env, monkeypatch, term, target):
        if change == "other":
            other: MemoryKind = "history" if kind == "live" else "live"
            assert await asyncio.to_thread(writer.set_resources_removed, [(other, 1)], True)
        elif change == "remove":
            assert await asyncio.to_thread(writer.set_resources_removed, [(kind, 1)], True)
        elif change == "disable":
            assert await asyncio.to_thread(writer.update_resource, kind, 1, None, False)
        elif change == "permanent":
            targets = [(kind, 1, row["removal_version"])]
            assert await asyncio.to_thread(writer.permanently_remove, targets)
        else:
            text = target if change == "same" else target + " revised"
            assert await asyncio.to_thread(writer.update_resource, kind, 1, text, None)
    _assert_delivery(env, sent=change in {"other", "same"})


@pytest.mark.parametrize("change", ["republish", "apply", "undo"])
async def test_history_attribution_and_lifecycle(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    item = HistoricalMemory(MemorySource("fixture", "memory", "episodes", (1,)), "Amber note")
    env.index.publish([item])
    plan = env.index.preview_lifecycle(item.source, "correct", "Amber revision", None, lambda: True)
    assert plan is not None
    plan_id = str(plan["plan_id"])
    undo = change == "undo"
    if undo:
        assert env.index.apply_lifecycle(plan_id, None, lambda: True, undo=False)
    async with _after_last_read(env, monkeypatch, "Amber", "Amber revision" if undo else item.text):
        if change == "republish":
            await asyncio.to_thread(env.index.publish, [replace(item, actor_label="changed")])
        else:
            assert await asyncio.to_thread(
                env.index.apply_lifecycle, plan_id, None, lambda: True, undo=undo
            )
    _assert_delivery(env, sent=False)


@pytest.mark.parametrize("shared", [False, True])
async def test_bundle_ownership_changes_only_block_exclusive_sources(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, shared: bool
) -> None:
    installed = env.index.install_bundle(_make_bundle("first", _png()), "merge")
    async with _after_last_read(env, monkeypatch, "冰川", TEXT):
        if shared:
            await asyncio.to_thread(
                env.index.install_bundle, _make_bundle("second", _png()), "merge"
            )
        assert await asyncio.to_thread(
            env.index.set_bundle_installed, installed["installation_id"], False
        )
    _assert_delivery(env, sent=shared)


async def test_graph_evidence_changed_after_final_read(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    _graph(env)
    async with _after_last_read(env, monkeypatch, "Salt", "Grounded passage"):
        assert await asyncio.to_thread(env.index.update_resource, "history", 4, "Revised", None)
    _assert_delivery(env, sent=False)


async def test_extracted_fact_loses_original_after_final_read(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_vectors(env, monkeypatch)
    original = env.timeline.append("diary_written", "Original entry", ActorType.ME)
    env.index_more()
    batch = env.index.consolidation_batch(1)
    assert batch is not None
    assert env.index.save_consolidation(batch, [("fact", "Salt preference", batch.items[0])])
    [item] = [
        item
        for item in env.index.knowledge_missing("fake")
        if item.memory.text == "Salt preference"
    ]
    await env.index.publish_knowledge_vectors("fake", [item], [(1.0,)])
    [hit] = env.index.search_knowledge_vectors("fake", [1.0], 1)
    async with env.index.watch_resource_hits([hit]) as watch:
        assert await asyncio.to_thread(env.index.recheck_resource_hits, [hit]) == [hit]
        assert await asyncio.to_thread(
            env.index.set_resources_removed, [("live", original.id)], True
        )
        assert not await watch.claim(bool)


async def test_old_watch_cannot_claim_same_named_successor(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    env.organs.keywords = ["Cobalt"]
    rig = env.build()
    await _finish_draft(rig, "Cobalt")
    original = rig._thought
    assert original is not None
    async with _pause_adoption(rig, monkeypatch):
        rig.set_maintenance_paused(True)
        assert rig._maintenance_task is original.task
        rig.set_maintenance_paused(False)
        env.organs.keywords = None
        await rig.beat()
        await asyncio.wait_for(rig.wait_for_thought(), timeout=3)
        successor = rig._thought
        assert successor is not None and successor.task.done()
        assert successor.task is not original.task
        assert successor.task.get_name() == original.task.get_name()
        assert await asyncio.to_thread(env.index.set_resources_removed, [("live", note.id)], True)
    assert rig._thought is successor and successor.inbox_discard_reason is None
    _assert_delivery(env, sent=False)
    await rig.beat()
    assert len(env.sent) == len(env.records(EVENT_REPLY_REFERENCE)) == 1
    assert len(env.records(EVENT_PLANNING_INTERRUPTED)) == 1


async def test_observer_error_cannot_undo_committed_withdrawal(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    failure = RuntimeError("timing observer failed")

    def observe(timing: WriteTiming) -> None:
        if timing.operation == "memory.set_resources_removed":
            assert timing.result == "committed"
            assert timing.database not in resource_changes._committing
            raise failure

    async with _after_last_read(env, monkeypatch, "Cobalt", note.content):
        add_write_timing_observer(observe)
        try:
            with pytest.raises(RuntimeError) as caught:
                await asyncio.to_thread(env.index.set_resources_removed, [("live", note.id)], True)
            assert caught.value is failure
            assert not env.index.search(["Cobalt"], (), 1)
        finally:
            remove_write_timing_observer(observe)
    _assert_delivery(env, sent=False)


async def test_commit_check_error_reaches_reader_and_preserves_maintenance(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    failure = sqlite3.OperationalError("read failed during commit")

    def fail(connection: sqlite3.Connection, hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        raise failure

    rig = None
    with pytest.raises(sqlite3.OperationalError) as caught:
        async with _after_last_read(env, monkeypatch, "Cobalt", note.content) as rig:
            monkeypatch.setattr(env.index, "_current_resource_hits", fail)
            assert await asyncio.to_thread(
                env.index.set_resources_removed, [("live", note.id)], True
            )
    assert caught.value is failure and rig is not None and not rig.is_thinking
    await rig._flush_deferred_records()
    assert not env.index.search(["Cobalt"], (), 1)
    _assert_delivery(env, sent=False)


@pytest.mark.parametrize("stage", ["body", "commit", "no_change"])
async def test_rolled_back_or_empty_write_keeps_draft(
    env: MemoryEnv, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    checked: list[MemoryHit] = []
    check = env.index._current_resource_hits

    def track(connection: sqlite3.Connection, hits: Sequence[MemoryHit]) -> list[MemoryHit]:
        checked.extend(hits)
        return check(connection, hits)

    def write() -> None:
        with resource_changes.resource_transaction(env.database, operation="test.rollback") as conn:
            conn.execute(
                "INSERT INTO memory_edits(kind,entry_id,is_removed) VALUES ('live',?,1)", (note.id,)
            )
            if stage == "body":
                raise sqlite3.DatabaseError("body failed")
            conn.set_authorizer(
                lambda code, op, *_: (
                    sqlite3.SQLITE_DENY
                    if code == sqlite3.SQLITE_TRANSACTION and op == "COMMIT"
                    else sqlite3.SQLITE_OK
                )
            )

    async with _after_last_read(env, monkeypatch, "Cobalt", note.content):
        monkeypatch.setattr(env.index, "_current_resource_hits", track)
        if stage == "no_change":
            assert not await asyncio.to_thread(
                env.index.set_resources_removed, [("live", 999)], True
            )
        else:
            with pytest.raises(sqlite3.DatabaseError, match=r"body failed|not authorized"):
                await asyncio.to_thread(write)
        assert [hit.record_id for hit in checked] == ([note.id] if stage == "commit" else [])
        assert env.index.search(["Cobalt"], (), 1)
    _assert_delivery(env, sent=True)


async def test_registration_claim_and_cancellation_during_commit(env: MemoryEnv) -> None:
    note = env.timeline.append("diary_written", "Cobalt note", ActorType.ME)
    env.index_more()
    [hit] = env.index.search(["Cobalt"], (), 1)
    started, release = Event(), Event()

    def write() -> None:
        def pause(statement: str) -> None:
            if statement == "COMMIT":
                started.set()
                release.wait(timeout=10)

        with resource_changes.resource_transaction(env.database, operation="test.wait") as conn:
            conn.set_trace_callback(pause)
            conn.execute(
                "INSERT INTO memory_edits(kind,entry_id,is_removed) VALUES ('live',?,1)", (note.id,)
            )

    registering = asyncio.Event()
    registered = asyncio.Event()
    claiming = asyncio.Event()

    async def register() -> list[MemoryHit]:
        registering.set()
        async with env.index.watch_resource_hits([hit]):
            return await asyncio.to_thread(env.index.recheck_resource_hits, [hit])

    async def claim() -> bool:
        async with env.index.watch_resource_hits([hit]) as watch:
            registered.set()
            assert await asyncio.to_thread(started.wait, 5)
            claiming.set()
            return await watch.claim(bool)

    async with env.index.watch_resource_hits([hit]) as watch:
        abandoned = asyncio.create_task(claim())
        await asyncio.wait_for(registered.wait(), timeout=3)
        writer = asyncio.create_task(asyncio.to_thread(write))
        try:
            await asyncio.wait_for(claiming.wait(), timeout=5)
            later = asyncio.create_task(register())
            pending = asyncio.create_task(watch.claim(bool))
            await asyncio.wait_for(registering.wait(), timeout=3)
            assert not later.done() and not pending.done() and not abandoned.done()
            abandoned.cancel()
            with pytest.raises(asyncio.CancelledError):
                await abandoned
            assert resource_changes._active[env.index.database_path] == {watch}
            assert not resource_changes._committing[env.index.database_path].cancelled()
        finally:
            release.set()
            await asyncio.wait_for(writer, timeout=5)
        assert not await asyncio.wait_for(pending, timeout=3)
        assert await asyncio.wait_for(later, timeout=3) == []
