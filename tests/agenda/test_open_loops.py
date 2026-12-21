"""未完之事迁移、容量和时钟衰减。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.agenda.findings import FindingStore
from aureus.agenda.open_loops import OPEN_LOOP_DUE_GRACE, OpenLoopDraft, OpenLoopStore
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
    store = OpenLoopStore(database, clock)
    first = store.add(OpenLoopDraft("查木卫二", "curiosity", "subagent", target_scope="qq"))
    assert first is not None
    clock.advance(timedelta(hours=2))
    updated = store.add(
        OpenLoopDraft(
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


def _todo(title: str) -> OpenLoopDraft:
    return OpenLoopDraft(title, "share", "reflection", intent="say", thought_record_id=7)


def _stored_statuses(database: Path) -> dict[str, str]:
    with write_transaction(database, operation="test.open_loops") as connection:
        return dict(connection.execute("SELECT title, status FROM open_loops"))


def test_todo_age_uses_creation_even_after_refresh_and_preserves_history(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock)
    for status in ("done", "dropped"):
        item = store.add(_todo(status))
        assert item and store.close(item.id, status, scope=None)
    draft = _todo("pending")
    first = store.add(draft)
    clock.advance(timedelta(days=2))
    refreshed = store.add(replace(draft, importance=5))
    assert first and refreshed and refreshed.id == first.id
    clock.advance(timedelta(days=1))
    assert store.list_active() == (refreshed,)
    clock.advance(timedelta(microseconds=1))
    assert store.list_active() == ()
    assert _stored_statuses(database) == {"done": "done", "dropped": "dropped"}
    assert not store.close(first.id, "done", scope=None)


def test_todo_default_capacity_is_independent_of_ordinary_loops(database: Path) -> None:
    store = OpenLoopStore(database, ManualClock(NOW), max_active=1)
    store.add(OpenLoopDraft("ordinary", "personal", "subagent"))
    store.add(replace(_todo("oldest"), importance=5))
    for index in range(30):
        store.add(_todo(str(index)))
    expected = {str(index): "open" for index in range(30)}
    assert _stored_statuses(database) == {"ordinary": "open", **expected}
    store.add(OpenLoopDraft("new", "personal", "subagent"))
    assert _stored_statuses(database) == {"ordinary": "dropped", "new": "open", **expected}


def test_reduced_todo_limit_applies_across_scopes_before_projection(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock)
    first = replace(_todo("old"), importance=5, target_scope="chat")
    store.add(first)
    clock.advance(timedelta(hours=1))
    store.add(replace(_todo("private"), internal_only=True))
    store.add(replace(_todo("other"), target_scope="other", intent="ask"))
    clock.advance(timedelta(hours=1))
    store.add(first)
    reduced = OpenLoopStore(database, clock, thought_todo_max_pending=2)
    assert reduced.list_active(scope="chat") == ()
    assert _stored_statuses(database) == {"private": "open", "other": "open"}


def test_todo_custom_lifetime_ignores_ordinary_decay_and_grace(database: Path) -> None:
    clock = ManualClock(NOW)
    store = OpenLoopStore(database, clock, thought_todo_retention_days=7, decay_hours=1)
    item = store.add(replace(_todo("pending"), due_at=NOW))
    clock.advance(timedelta(days=6))
    assert item and store.list_active() == (item,)
    clock.advance(timedelta(days=2))
    disabled = OpenLoopStore(database, clock, enabled=False)
    assert disabled.list_active() == ()
    assert not store.close(item.id, "done", scope=None, authorized=lambda: False)
    assert store.add(_todo("denied"), authorized=lambda: False) is None
    assert _stored_statuses(database) == {"pending": "open"}
    assert not store.close(item.id, "done", scope=None)
    assert _stored_statuses(database) == {}


def test_todo_capacity_prefers_creation_time_over_id(database: Path) -> None:
    newer = OpenLoopStore(database, ManualClock(NOW + timedelta(hours=1)))
    newer.add(_todo("first"))
    earlier = OpenLoopStore(database, ManualClock(NOW), thought_todo_max_pending=1)
    assert earlier.add(_todo("second")) is None
    assert _stored_statuses(database) == {"first": "open"}


def test_duplicate_retains_higher_passion_and_refreshes_metadata(database: Path) -> None:
    store = OpenLoopStore(database, ManualClock(NOW))
    first = store.add(OpenLoopDraft("查木卫二", "curiosity", "subagent", passion=0.9))
    due = NOW + timedelta(hours=5)
    updated = store.add(
        OpenLoopDraft(
            "查木卫二",
            "curiosity",
            "subagent",
            passion=0.2,
            due_at=due,
            detail="新线索",
        )
    )
    assert first and updated and first.id == updated.id
    assert (updated.passion, updated.detail, updated.due_at) == (0.9, "新线索", due)


def test_preexisting_loop_survives_upgrade_and_same_title_intents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "previous.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "0019_profile_retention")
    with write_transaction(path, operation="test.legacy") as db:
        db.execute(
            """INSERT INTO open_loops (title, kind, source, detail, target_scope, passion,
               status, created_at, last_touched_at) VALUES
               ('键盘', 'share', 'exploration', 'finding:1', 'chat', 0.7, 'open', ?, ?)""",
            (NOW.isoformat(), NOW.isoformat()),
        )
    command.upgrade(_alembic_config(), "head")
    store = OpenLoopStore(path, ManualClock(NOW))
    [original] = store.list_active(scope="chat")
    draft = OpenLoopDraft(
        "键盘",
        "follow_up",
        "reflection",
        target_scope="chat",
        intent="ask",
        importance=5,
        thought_record_id=7,
    )
    first = store.add(draft)
    assert first is not None
    updated = store.add(replace(draft, importance=2, thought_record_id=8))
    assert updated is not None
    assert (updated.id, updated.importance, updated.thought_record_id) == (first.id, 5, 8)
    said = store.add(replace(draft, intent="say", importance=2))
    assert list(store.list_active(scope="chat")) == [updated, original, said]
    assert original.intent is None and original.detail == "finding:1"
    assert store.list_active(scope="other") == ()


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
        loop = OpenLoopStore(paths.database_file, clock).add(
            OpenLoopDraft("冰下海洋", "curiosity", "exploration")
        )
        assert loop is not None
        finding = store.add(None, "新收获", "新页", "https://example.com/new", open_loop_id=loop.id)
        assert finding.interest_id is None and finding.open_loop_id == loop.id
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
    store = OpenLoopStore(database, clock)
    selected = store.add(OpenLoopDraft("item", "curiosity", "subagent", due_at=NOW))
    assert selected is not None
    with write_transaction(database, operation="test.admission") as connection:
        tick = timedelta(microseconds=1)
        clock.advance(OPEN_LOOP_DUE_GRACE - tick)
        assert store.current_curiosity(connection, selected)
        clock.advance(tick)
        assert store.current_curiosity(connection, selected)
        clock.advance(tick)
        assert not store.current_curiosity(connection, selected)
    with (
        write_transaction(database.with_name("other.db"), operation="test.other") as other,
        pytest.raises(ValueError, match="open-loop database"),
    ):
        store.current_curiosity(other, selected)
