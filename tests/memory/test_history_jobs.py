"""Use the normal source adapter and the writer with synthetic pre-upgrade originals."""

import asyncio
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from sqlite3 import Connection

import pytest

from aureus.common import MemoryConfig
from aureus.common.sqlite import open_connection
from aureus.heartbeat.memory_summary_source import PlatformSummarySource
from aureus.memory import MemoryIndex, SummaryDelta
from aureus.memory.fact_supports import ScopeCheck
from aureus.memory.history_jobs import (
    HistoryBatch,
    HistoryRequest,
    HistorySelection,
    covered_sequences,
    history_batch_current,
    history_current,
    invalidate_history,
    reserve_history,
)
from aureus.memory.summary_work import (
    Partition,
    StaleWorkError,
    checkpoint_delta,
    get_work,
    prepare_checkpoint,
    progress,
    record_dispatch,
    summary_cursor,
)
from tests.heartbeat.test_memory_summary import Rig
from tests.heartbeat.test_memory_summary import rig as rig


def _fence(rig: Rig) -> None:
    rig.index.summary_scope_allowed = rig.source.allows_scope
    rig.index.summary_person_for_claim = lambda _c, _s, account: 9 if account == "200" else 8
    with closing(open_connection(rig.path)) as conn, conn:
        conn.execute("""UPDATE memory_summary_cutover
            SET sequence=(SELECT max(id) FROM inbox_messages) WHERE family='inbox'""")


def _publish_empty(rig: Rig, batch: HistoryBatch) -> None:
    with closing(open_connection(rig.path)) as conn, conn:
        window = rig.source.history.restore(conn, batch)
        assert window
        delta = SummaryDelta(summary="", entities=[], facts=[], relations=[])
        work = reserve_history(conn, batch, window, rig.clock.now())
        work = record_dispatch(conn, work, rig.clock.now(), 2)
        work = checkpoint_delta(
            conn, work, prepare_checkpoint(work, window, delta), rig.clock.now()
        )
        assert (
            rig.index.commit_summary_in_transaction(
                conn, replace(window, work=work), delta, rig.source.check_window
            )
            == 0
        )


@pytest.mark.asyncio
async def test_history_prefix_cannot_cover_unselected_sender(rig: Rig) -> None:
    allows = rig.source.allows_scope
    for i, account in enumerate(("200", "300", "200")):
        rig.add(f"m{i}", "不同人的合成材料", sender=account)
    _fence(rig)
    rig.add("new", "新材料留给实时通道")
    requested = HistoryRequest("selected", person_id=9)
    preview = rig.index.preview_history(requested, allows)
    assert (preview.eligible, preview.windows, preview.excluded) == (2, 2, 1)
    jobs = await asyncio.gather(
        *(rig.index.start_history(preview.reference, 2, allows) for _ in range(2))
    )
    assert jobs[0] == jobs[1]
    historical = Partition("inbox", rig.scope, "historical")
    for seq in (1, 3):
        batch = await rig.index.ready_history(allows)
        assert batch and batch.until == seq
        _publish_empty(rig, batch)
        with closing(open_connection(rig.path)) as conn:
            assert summary_cursor(conn, rig.scope) == 1
            assert tuple(covered_sequences(conn, historical)) == (3,)
    [finished] = rig.index.history_jobs(allows)
    assert finished.state == "completed" and finished.processed == 2 and not finished.outstanding
    rest = rig.index.preview_history(HistoryRequest("all"), allows)
    assert rest.eligible == rest.windows == 1
    await rig.index.start_history(rest.reference, 1, allows)
    missing = await rig.index.ready_history(allows)
    assert missing and missing.until == 2
    _publish_empty(rig, missing)
    with closing(open_connection(rig.path)) as conn:
        assert summary_cursor(conn, rig.scope) == 3
        assert progress(conn, historical).resolved == 3
        assert not tuple(covered_sequences(conn, historical))
        assert not list(
            conn.execute("""SELECT 1 FROM memory_history_windows
            WHERE refs<>'[]' OR earlier<>'[]' OR work_key IS NOT NULL""")
        )
        assert conn.execute("SELECT count(*) FROM memory_summary_work").fetchone()[0] == 1
        assert tuple(
            conn.execute("""SELECT completed,attempts FROM memory_summary_progress
            WHERE lane='historical'""").fetchone()
        ) == (3, 3)
        assert not list(conn.execute("PRAGMA foreign_key_check"))
    assert not rig.index.preview_history(HistoryRequest("all"), allows).eligible


@pytest.mark.asyncio
async def test_history_closed_during_dispatch(rig: Rig) -> None:
    allows = rig.source.allows_scope
    rig.add("old", "合成待处理")
    _fence(rig)
    preview = rig.index.preview_history(HistoryRequest("all"), allows)
    job = await rig.index.start_history(preview.reference, 1, allows)
    batch = await rig.index.ready_history(allows)
    assert batch
    with closing(open_connection(rig.path)) as conn, conn:
        current = rig.source.history.restore(conn, batch)
        assert current
        work = reserve_history(conn, batch, current, rig.clock.now())
        charged = record_dispatch(conn, work, rig.clock.now(), 2)
        assert history_current(conn, charged)
    paused = await rig.index.control_history(job.key, job.revision, "pause", allows)
    assert paused.state == "paused" and not await rig.index.ready_history(allows)
    with pytest.raises(StaleWorkError):
        await rig.index.control_history(job.key, job.revision, "cancel", allows)
    resumed = await rig.index.control_history(job.key, paused.revision, "resume", allows)
    with closing(open_connection(rig.path)) as conn:
        assert not history_current(conn, charged)
        assert not history_batch_current(conn, batch)
        assert get_work(conn, charged.key).attempts == 1
    rig.clock.advance(timedelta(minutes=1))
    batch = await rig.index.ready_history(allows)
    assert batch and batch.work and batch.work.attempts == 1
    rig.index.recover_interrupted_history()
    [restart] = rig.index.history_jobs(allows)
    assert restart.state == "paused" and restart.revision > resumed.revision
    assert not await rig.index.ready_history(allows)
    cancelled = await rig.index.control_history(job.key, restart.revision, "cancel", allows)
    assert cancelled.state == "cancelled" and not cancelled.processed
    assert await rig.index.start_history(preview.reference, 1, allows) == cancelled
    next_plan = rig.index.preview_history(HistoryRequest("all"), allows)
    await rig.index.start_history(next_plan.reference, 1, allows)
    fresh = await rig.index.ready_history(allows)
    assert fresh and fresh.work and fresh.work.attempts == 1


@pytest.mark.asyncio
async def test_stale_after_confirmation_never_replaces_input(rig: Rig) -> None:
    allows = rig.source.allows_scope
    rig.add("old", "历史原件")
    _fence(rig)
    preview = rig.index.preview_history(HistoryRequest("all"), allows)
    with pytest.raises(StaleWorkError):
        await rig.index.start_history(preview.reference, 2, allows)
    assert not rig.index.history_jobs(allows)
    job = await rig.index.start_history(preview.reference, 1, allows)
    batch = await rig.index.ready_history(allows)
    assert batch
    rig.inbox.mark_recalled(rig.key, "old")
    rig.add("replacement", "不在确认范围内的替代原件")
    with closing(open_connection(rig.path)) as conn, conn:
        assert rig.source.history.restore(conn, batch) is None
        invalidate_history(conn, batch, rig.clock.now())
    [done] = rig.index.history_jobs(allows)
    assert done.key == job.key and done.state == "completed" and done.excluded == 1
    assert not done.processed and not await rig.index.ready_history(allows)


@pytest.mark.asyncio
async def test_page_revisions_bound_real_window_size(rig: Rig) -> None:
    for i in range(37):
        rig.add(f"old-{i}", f"第{i}项合成材料")
    _fence(rig)
    allows = rig.source.allows_scope
    index = MemoryIndex(
        rig.path,
        rig.timeline,
        rig.clock,
        config=MemoryConfig(consolidation_batch=64, conversation_batch=36),
    )
    index.open()
    try:
        source = PlatformSummarySource(rig.inbox, index, clock=rig.clock)
        source.allows = rig.source.allows
        before = rig.index.history_jobs(allows)
        plan = index.preview_history(HistoryRequest("all"), allows)
        assert before == rig.index.history_jobs(allows) == ()
        assert plan.windows == 2 and plan.eligible == 37
        job = await index.start_history(plan.reference, 37, allows)
        batch = await index.ready_history(allows)
        assert batch and len(batch.refs) == 36
        assert (await rig.index.start_history(plan.reference, 37, allows)) == job
        with pytest.raises(StaleWorkError):
            await index.start_history(plan.reference, 36, allows)
        with pytest.raises(KeyError):
            await index.start_history(plan.reference, 37, lambda _: False)
    finally:
        index.close()


@pytest.mark.asyncio
async def test_withdrawn_while_staging_does_not_activate(rig: Rig) -> None:
    rig.add("old", "撤回测试")
    _fence(rig)
    allows = rig.source.allows_scope
    plan = rig.index.preview_history(HistoryRequest("all"), allows)
    select = rig.source.history.select

    def changing(
        conn: Connection, request: HistoryRequest, allows: ScopeCheck, size: int
    ) -> Iterator[HistorySelection]:
        yield from select(conn, request, allows, size)
        with closing(open_connection(rig.path)) as reader:
            if reader.execute("SELECT 1 FROM memory_history_windows").fetchone():
                rig.inbox.mark_recalled(rig.key, "old")

    rig.index.history_selector = changing
    with pytest.raises(StaleWorkError):
        await rig.index.start_history(plan.reference, 1, allows)
    assert not rig.index.history_jobs(allows) and not await rig.index.ready_history(allows)
    with closing(open_connection(rig.path)) as conn:
        assert not list(conn.execute("SELECT * FROM memory_history_windows"))
        assert not list(conn.execute("PRAGMA foreign_key_check"))


@pytest.mark.asyncio
async def test_narrower_permissions_leave_control_without_disclosing_counts(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    rig.add("one", "保留的会话")
    rig.add("two", "已失去权限的会话", recipient="301")
    rig.add("three", "其他文字", recipient="301")
    _fence(rig)
    allows = rig.source.allows_scope
    plan = rig.index.preview_history(HistoryRequest("all"), allows)
    assert plan.total == 2 and plan.windows == 2 and plan.eligible == 3
    job = await rig.index.start_history(plan.reference, 3, allows)
    rig.source.allows = lambda key: key == rig.key
    [visible] = rig.index.history_jobs(allows)
    assert visible.outstanding == visible.windows == 1 and not visible.excluded
    with pytest.raises(KeyError):
        await rig.index.start_history(plan.reference, 3, allows)
    paused = await rig.index.control_history(job.key, job.revision, "pause", allows)
    assert paused.state == "paused" and paused.windows == 1
    cancelled = await rig.index.control_history(job.key, paused.revision, "cancel", allows)
    assert cancelled.state == "cancelled" and cancelled.windows == 1
    assert (cancelled.processed, cancelled.outstanding, cancelled.excluded) == (0, 0, 1)
    assert not rig.index.history_jobs(lambda _: False)


@pytest.mark.asyncio
async def test_job_counts_never_reveal_a_fully_excluded_conversation(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    for i in range(7):
        rig.add(f"selected-{i}", "已确认的会话")
    rig.add("filtered", "已撤权的会话从未入选", recipient="301", sender="999")
    _fence(rig)
    allows = rig.source.allows_scope
    preview = rig.index.preview_history(HistoryRequest("selected", person_id=9), allows)
    assert (preview.eligible, preview.excluded, preview.total) == (7, 1, 1)
    job = await rig.index.start_history(preview.reference, preview.eligible, allows)
    assert (job.processed, job.outstanding, job.excluded) == (0, 7, 0)
    rig.source.allows = lambda key: key == rig.key
    assert rig.index.history_jobs(allows) == (job,)
    assert await rig.index.start_history(preview.reference, 7, allows) == job
    first = await rig.index.ready_history(allows)
    assert first
    _publish_empty(rig, first)
    lost = await rig.index.ready_history(allows)
    assert lost
    rig.inbox.mark_recalled(rig.key, "selected-2")
    with closing(open_connection(rig.path)) as conn, conn:
        assert not rig.source.history.restore(conn, lost)
        invalidate_history(conn, lost, rig.clock.now())
    [active] = rig.index.history_jobs(allows)
    assert (active.processed, active.outstanding, active.excluded) == (2, 3, 2)
    cancelled = await rig.index.control_history(job.key, active.revision, "cancel", allows)
    assert (cancelled.processed, cancelled.outstanding, cancelled.excluded) == (2, 0, 5)
    assert rig.index.history_jobs(allows) == (cancelled,)


@pytest.mark.asyncio
async def test_preview_large_selection_is_read_only_and_untruncated(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    for n in range(67):
        rig.add(f"item-{n}", "会话资料", recipient=str(300 + n))
    _fence(rig)
    allows = rig.source.allows_scope
    with closing(open_connection(rig.path, read_only=True)) as observer:
        before = observer.execute("PRAGMA data_version").fetchone()[0]
        plan = rig.index.preview_history(HistoryRequest("all"), allows)
        page = rig.index.history_bounds(plan.reference, allows, 60, 20)
        assert len(plan.bounds) == 20 and len(page) == 7
        assert all(b.start + 1 == b.end for b in (*plan.bounds, *page))
        assert plan.windows == plan.eligible == plan.total == 67 and not plan.truncated
        assert observer.execute("PRAGMA data_version").fetchone()[0] == before
    job = await rig.index.start_history(plan.reference, 67, allows)
    assert job.outstanding == job.windows == 67


@pytest.mark.asyncio
async def test_history_rotates_partitions_without_reordering_scope(rig: Rig) -> None:
    rig.source.allows = lambda _: True
    for seq in range(1, 6):
        rig.add(f"a{seq}", "较长的群聊", recipient="300")
    rig.add("b", "另一人的会话", recipient="301")
    _fence(rig)
    allows = rig.source.allows_scope
    preview = rig.index.preview_history(HistoryRequest("all"), allows)
    await rig.index.start_history(preview.reference, 6, allows)
    seen = []
    while batch := await rig.index.ready_history(allows):
        seen.append(batch.until)
        _publish_empty(rig, batch)
    assert seen == [2, 6, 4, 5]
    rig.index.recover_interrupted_history()
    assert not await rig.index.ready_history(allows)
    finished = await rig.index.start_history(preview.reference, 6, allows)
    assert finished.processed == 6 and finished.windows == 4
    assert finished.state == "completed"
    assert not await rig.index.ready_history(allows)
    [subset] = rig.index.history_jobs(rig.scope.__eq__)
    assert subset.windows == 3 and subset.processed == 5
    with closing(open_connection(rig.path)) as conn:
        rows = conn.execute("""SELECT route,count(*) FROM memory_summary_work
            WHERE lane='historical' GROUP BY route""").fetchall()
        assert len(rows) == 2 and all(r[1] == 1 for r in rows)
        assert not list(conn.execute("PRAGMA foreign_key_check"))


@pytest.mark.asyncio
async def test_large_sparse_suffix_compacts_without_charging_or_rewriting_each_range(
    rig: Rig,
) -> None:
    rig.add("earlier", "先留一个未选的洞", sender="300")
    for n in range(72):
        rig.add(f"later-{n}", "稍后写入的原件")
    _fence(rig)
    allows = rig.source.allows_scope
    p = Partition("inbox", rig.scope, "historical")
    selected = rig.index.preview_history(HistoryRequest("selected", person_id=9), allows)
    assert selected.windows == 36 and selected.eligible == 72
    await rig.index.start_history(selected.reference, 72, allows)
    while batch := await rig.index.ready_history(allows):
        _publish_empty(rig, batch)
    with closing(open_connection(rig.path)) as db:
        assert progress(db, p).resolved == 0
        assert list(covered_sequences(db, p)) == list(range(2, 74))
        assert not list(
            db.execute("""SELECT 1 FROM memory_history_windows w,
            json_each(w.refs) r WHERE json_array_length(r.value)<>1 OR w.earlier<>'[]' """)
        )
    tail = rig.index.preview_history(HistoryRequest("all"), allows)
    assert tail.eligible == tail.windows == 1
    await rig.index.start_history(tail.reference, 1, allows)
    hole = await rig.index.ready_history(allows)
    assert hole and hole.until == 1
    _publish_empty(rig, hole)
    with closing(open_connection(rig.path)) as db:
        assert progress(db, p).resolved == 73 and not list(covered_sequences(db, p))
        assert (
            db.execute("SELECT count(*) FROM memory_history_windows WHERE refs<>'[]'").fetchone()[0]
            == 5
        )
        assert tuple(
            db.execute("SELECT completed,attempts FROM memory_summary_progress").fetchone()
        ) == (37, 37)
        assert db.execute("SELECT count(*) FROM memory_summary_work").fetchone()[0] == 1
        assert not list(db.execute("PRAGMA foreign_key_check"))
    assert not rig.index.preview_history(HistoryRequest("all"), allows).eligible
    assert (await rig.index.start_history(selected.reference, 72, allows)).processed == 72
