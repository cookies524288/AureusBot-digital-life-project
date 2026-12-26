"""Persistent memo storage: no age expiry and LRU eviction by updated_at (D501)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command

from aureus.agenda.memos import MAX_MEMO_CONTENT, MemoRevisionConflict, MemoStore
from aureus.common import ManualClock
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


def test_list_memos_prunes_overflow_when_limit_is_reduced(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock, max_items=5)
    first = store.add_memo("最早")
    clock.advance(timedelta(minutes=1))
    second = store.add_memo("中间")
    clock.advance(timedelta(minutes=1))
    third = store.add_memo("最新")
    clock.advance(timedelta(minutes=1))
    store.update_memo(first.id, "最早但刚更新", revision=first.revision)

    reduced = MemoStore(database, clock, max_items=2)
    assert [m.id for m in reduced.list_memos()] == [first.id, third.id]
    assert second.id not in {m.id for m in store.list_memos()}


def test_reduced_limit_waits_for_enabled_read_and_breaks_ties_by_id(database: Path) -> None:
    clock = ManualClock(NOW)
    original = MemoStore(database, clock, max_items=3)
    first, second, third = (original.add_memo(title) for title in ("一", "二", "三"))
    assert first.updated_at == second.updated_at == third.updated_at

    disabled = MemoStore(database, clock, enabled=False, max_items=2)
    assert disabled.list_memos() == ()
    reduced = MemoStore(database, clock, max_items=2)
    assert original.list_memos() == (third, second, first)
    assert reduced.list_memos() == (third, second)
    reopened = MemoStore(database, clock, max_items=3)
    assert reopened.list_memos() == (third, second)


def test_edit_before_first_read_changes_survivors_and_insert_prunes(database: Path) -> None:
    clock = ManualClock(NOW)
    original = MemoStore(database, clock, max_items=3)
    first, second, third = (original.add_memo(title) for title in ("一", "二", "三"))
    reduced = MemoStore(database, clock, max_items=2)
    clock.advance(timedelta(minutes=1))
    edited = reduced.update_memo(first.id, "一（更新）", revision=first.revision)
    assert edited is not None
    # Inspect through the original limit so observation cannot trigger pruning.
    assert original.list_memos() == (edited, third, second)
    clock.advance(timedelta(minutes=1))
    fourth = reduced.add_memo("四")
    assert original.list_memos() == (fourth, edited)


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
