"""Persistent memo storage: no age expiry and LRU eviction by updated_at (D501)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Event

import pytest
from alembic import command

from aureus.agenda.memos import (
    MAX_MEMO_CONTENT,
    MemoCapacityPreview,
    MemoCleanupError,
    MemoOverCapacityError,
    MemoRevisionConflict,
    MemoStore,
    MemoUnavailable,
)
from aureus.common import ManualClock
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
    write_transaction,
)
from aureus.core.migrations import _alembic_config

NOW = datetime(2026, 12, 23, tzinfo=UTC)


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "memos.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    return path


def test_add_update_list_delete_and_no_age_expiry(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock)
    first = store.add_memo("  推进周报整理  ")
    clock.advance(timedelta(minutes=5))
    second = store.add_memo("跟进插件接口改造")
    assert [m.id for m in store.list_memos()] == [second.id, first.id]
    assert first.content == "推进周报整理"

    clock.advance(timedelta(days=45))
    assert [m.id for m in store.list_memos()] == [second.id, first.id]

    updated = store.update_memo(first.id, "周报整理已完成初稿", revision=first.revision)
    assert updated is not None
    assert first.revision == 1 and updated.revision == 2
    assert updated.content == "周报整理已完成初稿"
    assert updated.created_at == first.created_at
    assert updated.updated_at == clock.now()
    assert [m.id for m in store.list_memos()] == [first.id, second.id]

    assert store.update_memo(999, "不存在", revision=1) is None
    assert not store.delete_memo(999, revision=1)
    assert store.delete_memo(second.id, revision=second.revision)
    assert [m.id for m in store.list_memos()] == [first.id]


def test_lru_eviction_keeps_recently_updated_entries(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock, max_items=2)
    first = store.add_memo("事项一")
    clock.advance(timedelta(minutes=1))
    second = store.add_memo("事项二")
    clock.advance(timedelta(minutes=1))
    # Updating the oldest item bumps its updated_at so second becomes LRU.
    store.update_memo(first.id, "事项一（有进展）", revision=first.revision)
    clock.advance(timedelta(minutes=1))
    third = store.add_memo("事项三")
    assert [m.id for m in store.list_memos()] == [third.id, first.id]
    assert second.id not in {m.id for m in store.list_memos()}


def test_existing_overflow_pauses_additions_only(database: Path) -> None:
    clock = ManualClock(NOW)
    original = MemoStore(database, clock, max_items=30)
    rows = [original.add_memo(f"合成记录{n}") for n in range(30)]
    reduced = MemoStore(database, clock, max_items=20)
    writes: list[WriteTiming] = []
    add_write_timing_observer(writes.append)
    try:
        snapshot = reduced.snapshot()
        assert snapshot.enabled and snapshot.max_items == 20 and snapshot.over_capacity
        assert reduced.list_memos() == snapshot.items == tuple(reversed(rows))
        assert MemoStore(database, clock, max_items=20).snapshot() == snapshot
        assert not MemoStore(database, clock, max_items=30).snapshot().over_capacity
    finally:
        remove_write_timing_observer(writes.append)
    assert writes == []
    with pytest.raises(MemoOverCapacityError):
        reduced.add_memo("超限")
    assert reduced.snapshot() == snapshot
    clock.advance(timedelta(minutes=1))
    changed = reduced.update_memo(rows[0].id, "首条更新", revision=1)
    assert changed is not None
    assert reduced.list_memos() == (changed, *reversed(rows[1:]))
    for row in rows[-10:]:
        assert reduced.delete_memo(row.id, revision=row.revision)
    assert not reduced.snapshot().over_capacity
    added = reduced.add_memo("满额替换")
    assert added.id == rows[-1].id + 1
    assert reduced.list_memos() == (added, changed, *reversed(rows[2:20]))


@pytest.mark.parametrize("limit", [1, 100])
def test_full_capacity_replaces_oldest_existing_row_after_clock_rollback(
    database: Path, limit: int
) -> None:
    original = MemoStore(database, ManualClock(NOW), max_items=limit)
    rows = [original.add_memo(str(n)) for n in range(limit)]
    restarted = MemoStore(database, ManualClock(NOW - timedelta(days=1)), max_items=limit)
    added = restarted.add_memo("新记录")
    assert restarted.list_memos() == (*reversed(rows[1:]), added)


def test_validation_and_disabled_store(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock)
    with pytest.raises(ValueError):
        store.add_memo("   ")
    with pytest.raises(ValueError):
        store.add_memo("x" * (MAX_MEMO_CONTENT + 1))

    saved = store.add_memo("保留事项")
    with pytest.raises(ValueError):
        store.update_memo(saved.id, "", revision=saved.revision)

    disabled = MemoStore(database, clock, enabled=False)
    assert disabled.list_memos() == ()
    with pytest.raises(RuntimeError):
        disabled.add_memo("禁用写入")
    with pytest.raises(RuntimeError):
        disabled.update_memo(saved.id, "改写", revision=saved.revision)
    with pytest.raises(RuntimeError):
        disabled.delete_memo(saved.id, revision=saved.revision)
    assert store.list_memos() == (saved,)

    with pytest.raises(ValueError):
        MemoStore(database, clock, max_items=0)


def test_revision_distinguishes_same_tick_and_repeated_content(database: Path) -> None:
    store = MemoStore(database, ManualClock(NOW))
    original = store.add_memo("A")
    for revision, text in enumerate(("B", "A", "A"), start=1):
        saved = store.update_memo(original.id, text, revision=revision)
        assert saved is not None and saved.revision == revision + 1
        assert saved.updated_at == original.updated_at
    with pytest.raises(MemoRevisionConflict) as stale:
        store.update_memo(original.id, "C", revision=original.revision)
    with pytest.raises(MemoRevisionConflict) as deleting:
        store.delete_memo(original.id, revision=original.revision)
    assert stale.value.current == deleting.value.current == store.list_memos()[0]
    assert stale.value.current.content == "A" and stale.value.current.revision == 4


@pytest.mark.parametrize("second", ["edit", "delete"])
def test_only_one_writer_can_commit_a_memo_revision(database: Path, second: str) -> None:
    store = MemoStore(database, ManualClock(NOW))
    original = store.add_memo("original")
    start = Barrier(2, timeout=10)

    def mutate(action: str) -> str:
        start.wait()
        try:
            if action == "delete":
                assert store.delete_memo(original.id, revision=original.revision)
            elif store.update_memo(original.id, action, revision=original.revision) is None:
                return "absent"
        except MemoRevisionConflict as conflict:
            assert conflict.current.revision == 2
            return "conflict"
        return action

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = set(pool.map(mutate, ("first", second)))
    rows = store.list_memos()
    if "delete" in outcomes:
        assert outcomes == {"delete", "absent"} and rows == ()
    else:
        assert len(rows) == 1 and rows[0].revision == 2
        assert outcomes == {rows[0].content, "conflict"}


def test_capacity_review_order_and_non_destructive_raise(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock, max_items=4)
    rows = [store.add_memo(str(n)) for n in range(4)]
    clock.advance(timedelta(minutes=1))
    changed = store.update_memo(rows[0].id, "最近更新", revision=1)
    assert changed is not None
    preview = store.preview_capacity(2)
    assert preview == MemoCapacityPreview(4, 2, 4, (rows[1], rows[2]))
    assert store.preview_capacity(5).candidates == ()
    assert store.list_memos() == (changed, rows[3], rows[2], rows[1])

    reduced = MemoStore(database, clock, max_items=1)
    reviews: list[MemoCapacityPreview] = []
    with pytest.raises(ValueError, match="调高"):
        reduced.apply_capacity(2, save=reviews.append, cleanup=True)
    assert not reviews and reduced.max_items == 1
    reduced.apply_capacity(2, save=reviews.append, cleanup=False)
    assert reduced.snapshot().over_capacity and reduced.list_memos() == store.list_memos()
    cleanup = reduced.apply_capacity(2, save=reviews.append, cleanup=True)
    assert cleanup == reviews[-1] == MemoCapacityPreview(2, 2, 4, preview.candidates)
    assert reduced.list_memos() == (changed, rows[3])
    assert not reduced.snapshot().over_capacity


def test_unavailable_and_invalid_capacity_are_rejected_before_save(database: Path) -> None:
    clock = ManualClock(NOW)
    disabled = MemoStore(database, clock, enabled=False)
    with pytest.raises(MemoUnavailable):
        disabled.preview_capacity(1)
    with pytest.raises(MemoUnavailable):
        disabled.apply_capacity(1, save=lambda _: pytest.fail("inactive"), cleanup=True)
    store = MemoStore(database, clock)
    for limit in (0, 101, True):
        with pytest.raises(ValueError):
            store.apply_capacity(limit, save=lambda _: pytest.fail("invalid limit"), cleanup=True)


def test_capacity_save_failure_and_intervening_external_edit(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock, max_items=3)
    first, second, third = (store.add_memo(str(n)) for n in range(3))
    initial = store.snapshot()

    def fail_save(_preview: MemoCapacityPreview) -> None:
        raise OSError("synthetic file replacement failure")

    with pytest.raises(OSError, match="replacement failure"):
        store.apply_capacity(1, save=fail_save, cleanup=True)
    assert store.snapshot() == initial

    def edit_during_save(preview: MemoCapacityPreview) -> None:
        assert preview.candidates == (first, second)
        other = MemoStore(database, clock)
        # A separate writer could commit an edit after the review, even at the same tick.
        assert other.update_memo(second.id, second.content, revision=second.revision)

    with pytest.raises(MemoCleanupError, match="重新预览"):
        store.apply_capacity(1, save=edit_during_save, cleanup=True)
    assert store.max_items == 1 and store.snapshot().over_capacity
    remaining = store.list_memos()
    assert remaining[0] == third and remaining[-1] == first and remaining[1].revision == 2


def test_incomplete_batch_rolls_back_and_post_commit_failure_does_not_request_retry(
    database: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = MemoStore(database, ManualClock(NOW), max_items=3)
    first, second, third = (store.add_memo(str(n)) for n in range(3))
    with write_transaction(database, operation="test.skip_second") as conn:
        conn.execute(
            "CREATE TRIGGER skip_second BEFORE DELETE ON memos WHEN OLD.id=2 "
            "BEGIN SELECT RAISE(IGNORE); END"
        )
    with pytest.raises(MemoCleanupError):
        store.apply_capacity(1, save=lambda _: None, cleanup=True)
    assert store.max_items == 1 and store.list_memos() == (third, second, first)
    with write_transaction(database, operation="test.resume") as conn:
        conn.execute("DROP TRIGGER skip_second")

    def fail_after_commit(timing: WriteTiming) -> None:
        if timing.operation == "memos.cleanup":
            raise RuntimeError("synthetic private detail")

    add_write_timing_observer(fail_after_commit)
    try:
        reviewed = store.apply_capacity(1, save=lambda _: None, cleanup=True)
    finally:
        remove_write_timing_observer(fail_after_commit)
    assert reviewed.candidates == (first, second) and store.list_memos() == (third,)
    assert "清理已提交" in caplog.text and "synthetic private detail" not in caplog.text


def test_save_serializes_additions_without_holding_database_write_gate(database: Path) -> None:
    store = MemoStore(database, ManualClock(NOW), max_items=3)
    first, second, third = (store.add_memo(str(n)) for n in range(3))
    saving, release, started = Event(), Event(), Event()

    def pause_save(preview: MemoCapacityPreview) -> None:
        assert store.max_items == 3 and preview.candidates == (first,)
        with write_transaction(database, operation="test.unrelated") as conn:
            assert conn.execute("SELECT COUNT(*) FROM memos").fetchone()[0] == 3
        saving.set()
        assert release.wait(timeout=10)

    def add_after_review() -> None:
        started.set()
        store.add_memo("新增")

    with ThreadPoolExecutor(max_workers=2) as pool:
        changing = pool.submit(store.apply_capacity, 2, save=pause_save, cleanup=True)
        try:
            assert saving.wait(timeout=5)
            adding = pool.submit(add_after_review)
            assert started.wait(timeout=5)
            assert not adding.done()
        finally:
            release.set()
        assert changing.result().target_limit == 2
        adding.result()
    added, retained = store.list_memos()
    assert retained == third and added.content == "新增"
    assert second not in store.list_memos() and store.max_items == 2
