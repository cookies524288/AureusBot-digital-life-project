"""T2. Exercise D516 through real message storage, the idle worker and queued writes."""

import asyncio
import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from aureus.common import MemoryConfig
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
)
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat import summary_jobs
from aureus.heartbeat.memory_consolidation import MemoryConsolidator
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE, partition_for
from aureus.memory import HistoricalMemory, MemorySource, SummaryDelta, SummaryWindow
from aureus.memory.summary_store import WindowCheck
from aureus.memory.summary_work import (
    Partition,
    PreparedCheckpoint,
    WorkItem,
    get_work,
    paused_work,
    progress,
    ready_work,
)
from aureus.organs import OrganRequest, OrganResponse
from aureus.safety import BudgetExceededError
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_summary import _EMPTY, _PREFERENCE, Rig, _proposal
from tests.heartbeat.test_memory_summary import rig as rig
from tests.memory.summary_inputs import summary_inputs

pytestmark = pytest.mark.asyncio


def _restart(rig: Rig) -> None:
    rig.runner = MemoryConsolidator(rig.index, rig.runner.config, rig.clock, rig.timeline)
    rig.runner.source = rig.source
    rig.runner.has_organ = True
    rig.runner.restore()


def _originals(request: OrganRequest) -> list[str]:
    material = summary_inputs(request.prompt.rsplit("目录：\n", 1)[1])
    return [message["content"] for message in material["messages"] if message["can_be_evidence"]]


async def _empty(request: OrganRequest) -> OrganResponse:
    return OrganResponse(request.organ_id, _EMPTY)


async def test_cutover_ranges(rig: Rig) -> None:
    """Seed independent migration fences before either scope is authorized."""
    rig.source.timeline = rig.timeline
    rig.source.web_enabled = lambda: False
    rig.source.allows = lambda _: False

    def web(text: str) -> int:
        return rig.timeline.append(
            "message",
            text,
            ActorType.USER,
            actor_id="local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "trust": "verified_user"},
        ).id

    rig.add("old", "old answer")
    for i in range(3):
        web(f"old {i}")
    with closing(sqlite3.connect(rig.path)) as db, db:
        db.executemany(
            "UPDATE memory_summary_cutover SET sequence=? WHERE family=?",
            [(1, "inbox"), (3, "timeline")],
        )
    _restart(rig)
    rig.source.web_enabled = lambda: True
    rig.source.allows = lambda _: True
    rig.add("new1", "new answer")
    rig.add("new2", "new context")
    web("new answer")
    web("new context")
    sent = []

    async def answer(request: OrganRequest) -> OrganResponse:
        sent.append(_originals(request))
        return await _empty(request)

    for _ in range(2):
        assert (await rig.runner.run(answer, _PREFERENCE)).completed
    _restart(rig)
    rig.clock.advance(timedelta(days=1))
    assert not (await rig.runner.run(answer, _PREFERENCE)).completed
    assert sent == [["new answer", "new context"]] * 2
    with rig.index.read_connection() as conn:
        for scope, end in ((rig.scope, 3), (WEB_PRIVATE_SCOPE, 5)):
            state = progress(conn, partition_for(scope))
            assert state.resolved == state.scan == end
            assert rig.index.summary_cursor(conn, scope) == 0
            assert (
                conn.execute(
                    "SELECT count(*) FROM memory_summary_work WHERE lane='historical'"
                ).fetchone()[0]
                == 0
            )


async def test_partial_delta_does_not_consume_a_daytime_slot(rig: Rig) -> None:
    rig.runner.config = MemoryConfig(conversation_batch=10, semantic_deduplication_enabled=False)
    for i in range(1, 11):
        rig.add(f"source-{i}", f"我参加了活动{i}号。")
    attempts = 0

    async def propose(request: OrganRequest) -> OrganResponse:
        nonlocal attempts
        assert request.context["task"] == "memory_consolidation"
        attempts += 1
        facts = [
            {
                "id": f"F{i}",
                "subject": "U1",
                "predicate": "活动",
                "value": f"活动{i}号",
                "text": f"U1 参加活动{i}号",
                "evidence": [f"M{i}"],
                "time": "current",
            }
            for i in range(1, 11)
        ]
        if attempts == 1:
            for row in facts[-2:]:
                del row["predicate"]
        return OrganResponse(
            request.organ_id,
            json.dumps({"facts": facts, "summary": [], "entities": [], "relations": []}),
        )

    partial = await rig.runner.run(propose, _PREFERENCE, daytime=True)
    assert (
        not partial.completed
        and partial.facts_written == 8
        and not rig.runner.daytime_gate(rig.clock.now())
    )
    assert rig.index.summary_reference(rig.scope)[0] == 0
    with rig.index.read_connection() as conn:
        row = conn.execute(
            "SELECT pending_count,accepted_count FROM memory_summary_work"
        ).fetchone()
        assert tuple(row) == (2, 8)
    _restart(rig)
    rig.clock.advance(timedelta(seconds=60))
    success = await rig.runner.run(propose, _PREFERENCE, daytime=True)
    assert success.completed and success.facts_written == 2 and attempts == 2
    with rig.index.read_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM memory_fact_supports").fetchone()[0] == 10
    assert rig.index.summary_reference(rig.scope)[0] == 10


@pytest.mark.parametrize("size", [35, 36, 37])
async def test_full_window_and_quiet_hour(rig: Rig, size: int) -> None:
    rig.runner.config = MemoryConfig()
    for i in range(size):
        rig.add(str(i), f"synthetic {i}")
    rig.clock.advance(timedelta(minutes=59))
    result = await rig.runner.run(_empty, _PREFERENCE)
    assert result.completed == (size >= 36)
    assert rig.index.summary_reference(rig.scope)[0] == (36 if size >= 36 else 0)
    rig.clock.advance(timedelta(minutes=1))
    result = await rig.runner.run(_empty, _PREFERENCE)
    assert result.completed == (size != 36)
    assert rig.index.summary_reference(rig.scope)[0] == size


async def test_middle_hole(rig: Rig) -> None:
    rig.runner.config = MemoryConfig()
    for i in range(1, 109):
        rig.add(str(i), f"synthetic {i}")
    seen = []

    async def answer(request: OrganRequest) -> OrganResponse:
        seen.append(_originals(request)[0].removeprefix("synthetic "))
        if seen == ["1", "37"]:
            return OrganResponse(request.organ_id, "{}")
        return await _empty(request)

    for completed in (True, False, True):
        result = await rig.runner.run(answer, _PREFERENCE)
        rig.runner.finish(result, rig.clock.now())
        assert result.completed is completed
        assert rig.index.summary_reference(rig.scope)[0] == 36
    with rig.index.read_connection() as conn:
        state = progress(conn, partition_for(rig.scope))
        assert state.scan == 108 and state.resolved == 36
    _restart(rig)
    rig.clock.advance(timedelta(seconds=60))
    assert (await rig.runner.run(answer, _PREFERENCE)).completed
    assert seen == ["1", "37", "73", "37"]
    assert rig.index.summary_reference(rig.scope)[0] == 108
    assert not (await rig.runner.run(answer, _PREFERENCE)).completed


async def test_stage_cap_survives_restart(rig: Rig) -> None:
    rig.add("m1", "synthetic")
    rig.add("m2", "context")
    calls = 0

    async def invalid(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return OrganResponse(request.organ_id, '{"synthetic-private-key": "synthetic body"}')

    for seconds in (0, 59, 1, 60, 3600):
        _restart(rig)
        rig.clock.advance(timedelta(seconds=seconds))
        assert not (await rig.runner.run(invalid, _PREFERENCE)).completed
        assert calls == (1 if seconds in (0, 59) else 2)
    with rig.index.read_connection() as conn:
        [work] = paused_work(conn, partition_for(rig.scope))
        assert (work.attempts, work.reason) == (2, "format")
        assert work.field and "synthetic" not in work.field and work.checkpoint is None
    assert rig.index.summary_reference(rig.scope)[0] == 0
    await rig.index.resume_summary_work(
        work.key, work.revision, reviewed=True, allows=rig.source.allows_scope
    )
    assert (await rig.runner.run(_empty, _PREFERENCE)).completed
    with rig.index.read_connection() as conn:
        assert get_work(conn, work.key).attempts == 3


async def test_budget_wait_does_not_exhaust_attempts(rig: Rig) -> None:
    rig.add("m1", "synthetic")
    rig.add("m2", "context")

    async def blocked(request: OrganRequest) -> OrganResponse:
        raise BudgetExceededError(request.organ_id, "synthetic")

    for _ in range(3):
        result = await rig.runner.run(blocked, _PREFERENCE)
        assert not result.completed and result.reason == "BudgetExceededError"
        rig.clock.advance(timedelta(minutes=1))
    with rig.index.read_connection() as conn:
        work = ready_work(conn, partition_for(rig.scope), rig.clock.now())
        assert work and work.attempts == 0
    assert (await rig.runner.run(_empty, _PREFERENCE)).completed


async def test_fair_admission(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    for i in range(10):
        rig.add(f"busy-{i}", f"busy-{i}")
    rig.clock.advance(timedelta(seconds=1))
    for i in range(2):
        rig.add(f"other-{i}", f"other-{i}", recipient="301")
    rig.index.publish(
        [
            HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (i,)), f"diary {i}")
            for i in range(2)
        ]
    )
    assert rig.index.consolidation_batch(2) is not None
    seen = []

    async def answer(request: OrganRequest) -> OrganResponse:
        seen.append(_originals(request)[0])
        return await _empty(request)

    for _ in range(4):
        result = await rig.runner.run(answer, _PREFERENCE)
        rig.runner.finish(result, rig.clock.now())
        assert result.completed
    assert seen == ["busy-0", "other-0", "busy-2"]
    assert rig.index.consolidation_batch(2) is None


async def test_revoke_one_original_in_paused_window(rig: Rig) -> None:
    rig.add("m1", "synthetic")
    rig.add("m2", "I live in New Town.")

    async def invalid(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, _proposal("wrong", "M2"))

    assert (await rig.runner.run(invalid, _PREFERENCE)).reason == "evidence"
    partition = Partition("inbox", rig.scope)
    with rig.index.read_connection() as conn:
        [paused] = paused_work(conn, partition)
        assert paused.attempts == 1
    rig.inbox.mark_recalled(rig.key, "m1")

    async def valid(request: OrganRequest) -> OrganResponse:
        assert _originals(request) == ["I live in New Town."]
        return OrganResponse(request.organ_id, _proposal("New Town"))

    _restart(rig)
    assert (await rig.runner.run(valid, _PREFERENCE)).facts_written == 1
    with rig.index.read_connection() as conn:
        assert get_work(conn, paused.key).state == "invalidated"
        assert progress(conn, partition).resolved == 2


async def test_cancel_during_commit(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.add("m1", "I live in New Town.")
    rig.add("m2", "context")
    queue = DatabaseWriteQueue(rig.path)
    monkeypatch.setattr(rig.timeline, "_write_queue", queue)
    release = threading.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    original = rig.index.commit_summary_in_transaction

    def wait(
        conn: sqlite3.Connection, window: SummaryWindow, delta: SummaryDelta, check: WindowCheck
    ) -> int | None:
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            raise TimeoutError("synthetic commit blocked")
        return original(conn, window, delta, check)

    async def answer(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, _proposal("New Town"))

    monkeypatch.setattr(rig.index, "commit_summary_in_transaction", wait)
    try:
        async with asyncio.timeout(5):
            task = asyncio.create_task(rig.runner.run(answer, _PREFERENCE))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not rig.runner.due(rig.clock.now())
            release.set()
            await rig.timeline.audited_change(lambda _: (None, []))
        _restart(rig)
        assert not (await rig.runner.run(answer, _PREFERENCE)).completed
        cursor, _, facts = rig.index.summary_reference(rig.scope)
        assert cursor == 2 and len(facts) == 1
    finally:
        release.set()
        await asyncio.to_thread(queue.close)


@pytest.mark.parametrize("failure", [False, True])
async def test_checkpoint_receipt_owns_settlement(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, failure: bool
) -> None:
    """A started write can outlive its caller. Neither outcome needs a second write."""
    rig.add("m1", "synthetic")
    rig.add("m2", "context")
    queue = DatabaseWriteQueue(rig.path)
    monkeypatch.setattr(rig.timeline, "_write_queue", queue)
    release = threading.Event()
    started = asyncio.Event()
    loop = asyncio.get_running_loop()
    original = summary_jobs.checkpoint_delta
    calls = 0

    def wait(
        conn: sqlite3.Connection, work: WorkItem, value: PreparedCheckpoint, now: datetime
    ) -> WorkItem:
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            raise TimeoutError("synthetic checkpoint blocked")
        validated = original(conn, work, value, now)
        if failure:
            raise sqlite3.OperationalError("synthetic rollback")
        return validated

    async def answer(request: OrganRequest) -> OrganResponse:
        nonlocal calls
        calls += 1
        return await _empty(request)

    monkeypatch.setattr(summary_jobs, "checkpoint_delta", wait)
    try:
        async with asyncio.timeout(5):
            task = asyncio.create_task(rig.runner.run(answer, _PREFERENCE))
            await started.wait()
            if failure:
                release.set()
                assert (await task).reason == "error"
            else:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert not rig.runner.due(rig.clock.now())
                release.set()
                await rig.timeline.audited_change(lambda _: (None, []))
        _restart(rig)
        rig.clock.advance(timedelta(minutes=1))
        with rig.index.read_connection() as conn:
            work = ready_work(conn, partition_for(rig.scope), rig.clock.now())
            assert work and work.attempts == 1
            assert work.stage == ("pending" if failure else "validated")
            if failure:
                assert work.reason == "dispatched"
        monkeypatch.setattr(summary_jobs, "checkpoint_delta", original)
        assert (await rig.runner.run(answer, _PREFERENCE)).completed
        assert calls == (2 if failure else 1)
    finally:
        release.set()
        await asyncio.to_thread(queue.close)


@pytest.mark.parametrize("disabled", [False, True])
async def test_discard_pending_only(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, disabled: bool
) -> None:
    rig.add("m1", "I live in New Town.")
    rig.add("m2", "context")

    async def answer(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, _proposal("New Town"))

    assert (await rig.runner.run(answer, _PREFERENCE)).facts_written == 1
    rig.add("m3", "synthetic")
    rig.add("m4", "context")

    def fail(
        conn: sqlite3.Connection, window: SummaryWindow, delta: SummaryDelta, check: WindowCheck
    ) -> int | None:
        raise sqlite3.OperationalError("synthetic rollback")

    monkeypatch.setattr(rig.index, "commit_summary_in_transaction", fail)
    assert (await rig.runner.run(_empty, _PREFERENCE)).reason == "error"
    with rig.index.read_connection() as conn:
        work = ready_work(conn, partition_for(rig.scope), rig.clock.now())
        assert work and work.stage == "validated" and work.checkpoint
    if disabled:
        rig.runner.config = MemoryConfig(consolidation_extract_enabled=False)
    else:
        rig.source.allows = lambda _: False
    await rig.runner.discard_unavailable()
    rig.source.allows = lambda _: True
    with rig.index.read_connection() as conn:
        updated = get_work(conn, work.key)
        assert not updated.checkpoint and updated.attempts == 1
        assert updated.reason == ("disabled" if disabled else "source_changed")
    cursor, _, facts = rig.index.summary_reference(rig.scope)
    assert cursor == 2 and len(facts) == 1


async def test_dispatch_timeout_consumes_one_attempt(rig: Rig) -> None:
    rig.add("m1", "synthetic")
    rig.add("m2", "context")
    rig.runner.config = MemoryConfig(consolidation_batch=2, consolidation_attempt_limit=1)

    async def timeout(request: OrganRequest) -> OrganResponse:
        raise TimeoutError("synthetic timeout")

    assert (await rig.runner.run(timeout, _PREFERENCE)).reason == "TimeoutError"
    with rig.index.read_connection() as conn:
        [work] = paused_work(conn, partition_for(rig.scope))
        assert work.reason == "TimeoutError" and work.attempts == 1


async def test_writer_timing_and_daytime_marker(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.runner.config = MemoryConfig()
    for i in range(72):
        rig.add(str(i), f"synthetic {i}")
    samples: list[WriteTiming] = []
    queue = DatabaseWriteQueue(rig.path)
    monkeypatch.setattr(rig.timeline, "_write_queue", queue)
    add_write_timing_observer(samples.append)
    try:
        assert (await rig.runner.run(_empty, _PREFERENCE, daytime=True)).completed
        _restart(rig)
        rig.clock.advance(timedelta(seconds=59))
        assert rig.runner.daytime_gate(rig.clock.now())
        rig.clock.advance(timedelta(seconds=1))
        assert not rig.runner.daytime_gate(rig.clock.now())
        assert (await rig.runner.run(_empty, _PREFERENCE, daytime=True)).completed
    finally:
        remove_write_timing_observer(samples.append)
        await asyncio.to_thread(queue.close)
    assert samples and all(sample.queued and sample.result == "committed" for sample in samples)
    peak = max(sample.held_seconds for sample in samples)
    delay = max(sample.caller_seconds for sample in samples if sample.caller_seconds is not None)
    print(f"T2 writes={len(samples)} peak={peak * 1000:.3f} ms caller={delay * 1000:.3f} ms")
    assert peak < 0.250
