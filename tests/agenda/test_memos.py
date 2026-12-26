"""Persistent memo storage: no age expiry and LRU eviction by updated_at (D501)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command

from aureus.agenda.memos import (
    MAX_MEMO_CONTENT,
    MemoOverCapacityError,
    MemoRevisionConflict,
    MemoStore,
)
from aureus.common import ManualClock
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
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
