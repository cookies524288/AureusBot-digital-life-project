"""Preserve native cutovers and authoritative history when installing D516."""

from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command

from aureus.common import AureusPaths, ManualClock
from aureus.common.conversation_episode_schema import EPISODE_OBJECTS
from aureus.common.fact_version_schema import FACT_VERSION_OBJECTS
from aureus.common.history_job_schema import HISTORY_JOB_OBJECTS
from aureus.common.sqlite import open_connection
from aureus.common.summary_work_schema import SUMMARY_WORK_OBJECTS
from aureus.core.migration_schema import create_schema, validate_schema
from aureus.core.migrations import (
    MigrationError,
    _alembic_config,
    _upgrade_database,
    current_version,
    prepare_database,
)
from aureus.memory.summary_work import Partition, cutover, progress

NOW = datetime(2026, 12, 20, tzinfo=UTC)
PREVIOUS = "0033_memo_revisions"


@pytest.mark.parametrize("existing", [False, True])
def test_cutover_ranges(tmp_path: Path, existing: bool) -> None:
    paths = AureusPaths(tmp_path / "synthetic")
    paths.data_dir.mkdir(parents=True)
    scope = ("synthetic", "group")
    if existing:
        _upgrade_database(paths.database_file, PREVIOUS)
        with closing(open_connection(paths.database_file)) as db, db:
            db.execute("INSERT INTO memory_summary_cursors VALUES (?, ?, 3)", scope)
            db.execute("INSERT INTO inbox_message_sequence VALUES (1, 91)")
            db.execute(
                """INSERT INTO timeline(id,timestamp,actor_type,event_type,visibility)
                   VALUES (20, ?, 'user', 'message', 'user_only')""",
                (NOW.isoformat(),),
            )
    result = prepare_database(paths, ManualClock(NOW))
    assert result.fresh == (not existing)
    if existing:
        assert result.from_version == PREVIOUS and result.backup_path
        with closing(open_connection(result.backup_path, read_only=True)) as before:
            assert (
                before.execute("SELECT high_water FROM inbox_message_sequence").fetchone()[0] == 91
            )
            assert not before.execute(
                "SELECT 1 FROM sqlite_master WHERE name='memory_summary_work'"
            ).fetchall()
    with closing(open_connection(paths.database_file)) as db, db:
        assert cutover(db, "inbox") == (91 if existing else 0)
        assert cutover(db, "timeline") == (20 if existing else 0)
        assert not db.execute("SELECT * FROM memory_summary_progress").fetchall()
        assert not db.execute("SELECT * FROM memory_summary_work").fetchall()
        for key in (
            SUMMARY_WORK_OBJECTS | FACT_VERSION_OBJECTS | EPISODE_OBJECTS | HISTORY_JOB_OBJECTS
        ):
            assert db.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?", key).fetchone()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        db.execute(
            """INSERT INTO timeline(timestamp,actor_type,event_type,visibility)
               VALUES (?, 'user', 'message', 'user_only')""",
            (NOW.isoformat(),),
        )
        db.execute("UPDATE inbox_message_sequence SET high_water=97")
    assert prepare_database(paths, ManualClock(NOW)).backup_path is None
    with closing(open_connection(paths.database_file, read_only=True)) as db:
        assert progress(db, Partition("inbox", scope)).scan == (91 if existing else 0)
        assert progress(db, Partition("inbox", scope, "historical")).scan == (3 if existing else 0)
        assert progress(db, Partition("timeline", ("late", "user_only"))).scan == (
            20 if existing else 0
        )


def test_bad_work_definition_restores_previous_database(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "synthetic")
    paths.data_dir.mkdir(parents=True)
    _upgrade_database(paths.database_file, PREVIOUS)
    with closing(open_connection(paths.database_file)) as db, db:
        db.execute("CREATE TABLE memory_summary_work (synthetic INTEGER)")
        db.execute("INSERT INTO memory_summary_work VALUES (71)")
    with pytest.raises(MigrationError) as failure:
        prepare_database(paths, ManualClock(NOW))
    assert "Unexpected table definition" in str(failure.value.__cause__)
    assert current_version(paths) == PREVIOUS
    with closing(open_connection(paths.database_file)) as db:
        assert db.execute("SELECT * FROM memory_summary_work").fetchone()[0] == 71
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='memory_summary_cutover'"
        ).fetchall()
    with closing(open_connection(tmp_path / "unversioned.db")) as db:
        create_schema(db)
        db.execute("CREATE TABLE memory_summary_work (synthetic INTEGER)")
        with pytest.raises(ValueError, match="memory_summary_work"):
            validate_schema(db)


def test_legacy_evidence_survives_fact_version_upgrade(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "versions")
    paths.data_dir.mkdir(parents=True)
    _upgrade_database(paths.database_file, "0035_fact_supports")
    with closing(open_connection(paths.database_file)) as db, db:
        db.execute(
            """INSERT INTO memory_summary_deltas
            VALUES(1, 'synthetic', 'group', '', '[]', '[]', ?)""",
            (NOW.isoformat(),),
        )
        db.execute("""INSERT INTO memory_summary_facts
            VALUES(1,1,'F1','synthetic','property','value','actor','[]',2),
                  (2,1,'F2','replacement','property','value2','actor','[]',NULL)""")
    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version == "0035_fact_supports" and result.backup_path
    with closing(open_connection(paths.database_file)) as db:
        assert [
            tuple(row)
            for row in db.execute("SELECT id,superseded_by FROM memory_summary_facts ORDER BY id")
        ] == [(1, 2), (2, None)]
        for kind, name in FACT_VERSION_OBJECTS:
            if kind == "table":
                assert not db.execute(f"SELECT * FROM {name}").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_conversation_upgrade_does_not_schedule_legacy_evidence(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "episodes")
    paths.data_dir.mkdir(parents=True)
    _upgrade_database(paths.database_file, "0037_memory_tokens")
    with closing(open_connection(paths.database_file)) as db, db:
        db.execute(
            """INSERT INTO memory_summary_deltas
               VALUES(10,'legacy','group','synthetic','[]','[]',?)""",
            (NOW.isoformat(),),
        )
    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version == "0037_memory_tokens" and result.backup_path
    with closing(open_connection(paths.database_file)) as db:
        assert (
            db.execute("SELECT summary FROM memory_summary_deltas WHERE id=10").fetchone()[0]
            == "synthetic"
        )
        for kind, name in EPISODE_OBJECTS:
            if kind == "table":
                assert not db.execute(f"SELECT 1 FROM {name}").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_pending_episode_input_rejects_downgrade_before_any_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "pending.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = _alembic_config()
    command.upgrade(config, "0038_conversation_episodes")
    with closing(open_connection(database)) as db, db:
        db.execute("""INSERT INTO memory_episode_inputs
            (route,visibility,kind,entry_id,observation,observed_at,next_check)
            VALUES('synthetic','group','summary',1,'pending',1,1)""")
    with pytest.raises(ValueError, match="会话事件"):
        command.downgrade(config, "0037_memory_tokens")
    with closing(open_connection(database)) as db:
        for key in EPISODE_OBJECTS:
            assert db.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?", key).fetchone()
        assert (
            db.execute("SELECT observation FROM memory_episode_inputs").fetchone()[0] == "pending"
        )
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == (
            "0038_conversation_episodes"
        )
