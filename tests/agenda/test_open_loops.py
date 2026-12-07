"""未完之事迁移、容量和时钟衰减。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.agenda.open_loops import OpenLoopDraft, OpenLoopStore
from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import _alembic_config

NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agenda.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0013_open_loops")
    return path


def test_add_deduplicate_scope_and_close(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock)
    first = store.add(OpenLoopDraft("查木卫二", "curiosity", "subagent", target_scope="qq"))
    assert first is not None
    clock.advance(timedelta(hours=2))
    updated = store.add(OpenLoopDraft(
        "  查木卫二 ", "curiosity", "subagent", target_scope="qq", passion=0.9,
    ))
    assert updated is not None and updated.id == first.id
    assert updated.passion == 0.9 and updated.last_touched_at == clock.now()
    assert store.list_active() == () and store.list_active(scope="qq") == (updated,)
    assert not store.close(first.id, "done", scope="web")
    assert store.close(first.id, "done", scope="qq")
    second = store.add(OpenLoopDraft("去公园", "personal", "subagent"))
    assert second is not None and store.close(second.id, "dropped", scope=None)
    assert store.list_active(all_scopes=True) == ()


def test_capacity_half_life_and_grace(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock, max_active=2, decay_hours=48)
    store.add(OpenLoopDraft("最旧", "personal", "subagent", passion=0.5))
    clock.advance(timedelta(hours=1))
    store.add(OpenLoopDraft("稍新", "personal", "subagent", passion=0.8))
    store.add(OpenLoopDraft("明确日期", "personal", "reflection", due_at=clock.now()))
    assert [item.title for item in store.list_active()] == ["稍新", "明确日期"]
    clock.advance(timedelta(hours=48))
    [remaining] = store.list_active()
    assert remaining.title == "稍新" and remaining.passion == pytest.approx(0.4)
    clock.advance(timedelta(hours=96))
    assert store.list_active() == ()
    with write_transaction(database, operation="test.open_loops") as connection:
        count = connection.execute("SELECT COUNT(*) FROM open_loops WHERE status = 'dropped'")
        assert count.fetchone()[0] == 3


def test_disabled_store_has_no_effect(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock)
    first = store.add(OpenLoopDraft("继续读", "personal", "subagent"))
    assert first is not None
    disabled = OpenLoopStore(database, clock, enabled=False)
    assert disabled.add(OpenLoopDraft("另一件事", "personal", "subagent")) is None
    assert disabled.list_active(all_scopes=True) == ()
    assert not disabled.close(first.id, "done", scope=None)
    assert store.list_active() == (first,)
