"""Short-term thought migrations, capacity cap, and enthusiasm decay (D343, D501)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.agenda.findings import FindingStore
from aureus.agenda.thoughts import (
    ASSOCIATIVE_THOUGHT_PASSION,
    THOUGHT_DUE_GRACE,
    ThoughtDraft,
    ThoughtStore,
)
from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import _alembic_config, prepare_database, target_version

NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "agenda.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    return path


def test_add_deduplicate_scope_and_close(database: Path) -> None:
    clock = ManualClock(NOW)
    store = ThoughtStore(database, clock)
    first = store.add_thought(ThoughtDraft("查木卫二", "curiosity", "subagent", target_scope="qq"))
    assert first is not None
    clock.advance(timedelta(hours=2))
    updated = store.add_thought(
        ThoughtDraft(
            "  查木卫二 ",
            "curiosity",
            "subagent",
            target_scope="qq",
            passion=0.9,
        )
    )
    assert updated is not None and updated.id == first.id
    assert updated.passion == 0.9 and updated.last_touched_at == clock.now()
    assert store.list_active() == () and store.list_active(scope="qq") == (updated,)
    assert not store.close_thought(first.id, "done", scope="web")
    assert store.close_thought(first.id, "done", scope="qq")
    second = store.add_thought(ThoughtDraft("去公园", "personal", "subagent"))
    assert second is not None and store.close_thought(second.id, "dropped", scope=None)
    assert store.list_active(all_scopes=True) == ()


def test_capacity_half_life_and_grace(database: Path) -> None:
    clock = ManualClock(NOW)
    store = ThoughtStore(database, clock, max_active=2, decay_hours=48)
    store.add_thought(ThoughtDraft("最旧", "personal", "subagent", passion=0.5))
    clock.advance(timedelta(hours=1))
    store.add_thought(ThoughtDraft("稍新", "personal", "subagent", passion=0.8))
    store.add_thought(ThoughtDraft("明确日期", "personal", "reflection", due_at=clock.now()))
    assert [item.title for item in store.list_active()] == ["稍新", "明确日期"]
    clock.advance(timedelta(hours=48))
    [remaining] = store.list_active()
    assert remaining.title == "稍新" and remaining.passion == pytest.approx(0.4)
    clock.advance(timedelta(hours=96))
    assert store.list_active() == ()
    with write_transaction(database, operation="test.thoughts") as connection:
        count = connection.execute("SELECT COUNT(*) FROM open_loops WHERE status = 'dropped'")
        assert count.fetchone()[0] == 3


def test_disabled_store_has_no_effect(database: Path) -> None:
    clock = ManualClock(NOW)
    store = ThoughtStore(database, clock)
    first = store.add_thought(ThoughtDraft("继续读", "personal", "subagent"))
    assert first is not None
    disabled = ThoughtStore(database, clock, enabled=False)
    assert disabled.add_thought(ThoughtDraft("另一件事", "personal", "subagent")) is None
    assert disabled.list_active(all_scopes=True) == ()
    assert not disabled.close_thought(first.id, "done", scope=None)
    assert store.list_active() == (first,)


def test_duplicate_retains_higher_passion_and_refreshes_metadata(database: Path) -> None:
    store = ThoughtStore(database, ManualClock(NOW))
    first = store.add_thought(ThoughtDraft("查木卫二", "curiosity", "subagent", passion=0.9))
    due = NOW + timedelta(hours=5)
    updated = store.add_thought(
        ThoughtDraft(
            "查木卫二",
            "curiosity",
            "subagent",
            passion=ASSOCIATIVE_THOUGHT_PASSION,
            due_at=due,
            detail="新线索",
        )
    )
    assert first and updated and first.id == updated.id
    assert (updated.passion, updated.detail, updated.due_at) == (0.9, "新线索", due)


def test_associative_thought_passion_and_legacy_intent_rows_are_ignored(database: Path) -> None:
    clock = ManualClock(NOW)
    store = ThoughtStore(database, clock)
    item = store.add_thought(
        ThoughtDraft(
            "顺手查下卫星轨道",
            "curiosity",
            "reflection",
            passion=ASSOCIATIVE_THOUGHT_PASSION,
        )
    )
    assert item is not None and item.passion == pytest.approx(0.55)
    assert item.thought_record_id is None
    with write_transaction(database, operation="test.legacy_intent") as connection:
        connection.execute(
            """INSERT INTO open_loops (title, kind, source, detail, target_scope, passion,
               status, created_at, last_touched_at, intent, importance, thought_record_id,
               internal_only)
               VALUES ('legacy', 'share', 'reflection', '', NULL, 0.9, 'open',
                       ?, ?, 'say', 5, 1, 0)""",
            (NOW.isoformat(), NOW.isoformat()),
        )
    assert [row.title for row in store.list_active(all_scopes=True)] == ["顺手查下卫星轨道"]


@pytest.mark.parametrize("existing", [True, False])
def test_curiosity_findings_migrate_through_production_bootstrap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    existing: bool,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    clock = ManualClock(NOW)
    store = FindingStore(paths.database_file, clock)
    original = None
    if existing:
        command.upgrade(_alembic_config(), "0013_open_loops")
        store.open()
        original = store.add(7, "旧收获", "旧页", "https://example.com/old")
        store.mark_shared(original.id, 12, NOW)
        store.close()
    result = prepare_database(paths, clock)
    assert result.to_version == target_version()
    store.open()
    try:
        if original is not None:
            with write_transaction(paths.database_file, operation="test.finding.migration") as db:
                saved = db.execute(
                    "SELECT id, interest_id, shared_record_id, shared_at, open_loop_id "
                    "FROM findings"
                ).fetchone()
                assert saved is not None
                assert tuple(saved) == (
                    original.id,
                    7,
                    12,
                    NOW.isoformat(timespec="microseconds"),
                    None,
                )
        thought = ThoughtStore(paths.database_file, clock).add_thought(
            ThoughtDraft("冰下海洋", "curiosity", "exploration")
        )
        assert thought is not None
        finding = store.add(
            None, "新收获", "新页", "https://example.com/new", open_loop_id=thought.id
        )
        assert finding.interest_id is None and finding.open_loop_id == thought.id
    finally:
        store.close()
    with pytest.raises(ValueError, match="无法表示已有的好奇探索收获"):
        command.downgrade(_alembic_config(), "0013_open_loops")


def test_legacy_curiosity_share_skips_scoped_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "legacy.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0014_curiosity_findings")
    with write_transaction(path, operation="test.legacy") as connection:
        for item_id, scope in [(1, "private"), (2, None)]:
            connection.execute(
                """INSERT INTO open_loops
                   (id, title, kind, detail, target_scope, passion, source, status, created_at,
                    last_touched_at, closed_at)
                   VALUES (?, 'topic', 'curiosity', '', ?, 1, 'subagent', 'done', ?, ?, ?)""",
                (item_id, scope, *(NOW.isoformat() for _ in range(3))),
            )
    findings = FindingStore(path, ManualClock(NOW))
    findings.open()
    try:
        findings.add(None, "private", "page", "https://example.com", open_loop_id=1)
        public = findings.add(None, "other", "page", "https://example.com", open_loop_id=2)
        assert findings.oldest_unshared(NOW) == public
        assert len(findings.recent(2)) == 2
    finally:
        findings.close()


def test_admission_checks_expiry_in_the_owner_transaction(database: Path) -> None:
    clock = ManualClock(NOW)
    store = ThoughtStore(database, clock)
    selected = store.add_thought(ThoughtDraft("item", "curiosity", "subagent", due_at=NOW))
    assert selected is not None
    with write_transaction(database, operation="test.admission") as connection:
        tick = timedelta(microseconds=1)
        clock.advance(THOUGHT_DUE_GRACE - tick)
        assert store.current_curiosity(connection, selected)
        clock.advance(tick)
        assert store.current_curiosity(connection, selected)
        clock.advance(tick)
        assert not store.current_curiosity(connection, selected)
    with (
        write_transaction(database.with_name("other.db"), operation="test.other") as other,
        pytest.raises(ValueError, match="thought database"),
    ):
        store.current_curiosity(other, selected)
