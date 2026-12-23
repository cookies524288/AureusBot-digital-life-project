"""Persistent memo storage: no age expiry and LRU eviction by updated_at (D501)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.agenda.memos import MAX_MEMO_CONTENT, MemoStore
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

    updated = store.update_memo(first.id, "周报整理已完成初稿")
    assert updated is not None
    assert updated.content == "周报整理已完成初稿"
    assert updated.created_at == first.created_at
    assert updated.updated_at == clock.now()
    assert [m.id for m in store.list_memos()] == [first.id, second.id]

    assert store.update_memo(999, "不存在") is None
    assert not store.delete_memo(999)
    assert store.delete_memo(second.id)
    assert [m.id for m in store.list_memos()] == [first.id]


def test_lru_eviction_keeps_recently_updated_entries(database: Path) -> None:
    clock = ManualClock(NOW)
    store = MemoStore(database, clock, max_items=2)
    first = store.add_memo("事项一")
    clock.advance(timedelta(minutes=1))
    second = store.add_memo("事项二")
    clock.advance(timedelta(minutes=1))
    # Updating the oldest item bumps its updated_at so second becomes LRU.
    store.update_memo(first.id, "事项一（有进展）")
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
    store.update_memo(first.id, "最早但刚更新")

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
    edited = reduced.update_memo(first.id, "一（更新）")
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
        store.update_memo(saved.id, "")

    disabled = MemoStore(database, clock, enabled=False)
    assert disabled.list_memos() == ()
    with pytest.raises(RuntimeError):
        disabled.add_memo("禁用写入")
    with pytest.raises(RuntimeError):
        disabled.update_memo(saved.id, "改写")
    with pytest.raises(RuntimeError):
        disabled.delete_memo(saved.id)
    assert store.list_memos() == (saved,)

    with pytest.raises(ValueError):
        MemoStore(database, clock, max_items=0)
