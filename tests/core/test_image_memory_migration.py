"""T2. A stopped upgrade can be restored and never consumes an old Inbox."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path

import pytest
from alembic import command

from aureus.common import AureusPaths, ManualClock
from aureus.common.fact_support_schema import open_fact_supports
from aureus.common.image_memory_schema import (
    IMAGE_MEMORY_OBJECTS,
    IMAGE_MEMORY_SHADOWS,
    IMAGE_SUPPORT_INDEXES,
    open_image_memory,
)
from aureus.common.sqlite import open_connection
from aureus.common.sqlite_script import normalize_sql
from aureus.core import migrations
from aureus.core.migration_schema import create_schema, validate_schema
from aureus.memory.image_occurrences import image_cutover

NOW = datetime(2026, 12, 26, tzinfo=UTC)
PREVIOUS = "0040_sent_media"
REVISION = "0041_image_memory"


def _definitions(db: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {
        (kind, name): normalize_sql(sql)
        for kind, name, sql in db.execute(
            """SELECT type,name,sql FROM sqlite_master
               WHERE name GLOB 'memory_image_*' OR name GLOB 'ix_image_*'"""
        )
    }


def test_fresh_upgrade_and_standalone_match(tmp_path: Path) -> None:
    expected = {
        k: normalize_sql(v) for k, v in (IMAGE_MEMORY_OBJECTS | IMAGE_MEMORY_SHADOWS).items()
    }
    with closing(sqlite3.connect(":memory:")) as db:
        create_schema(db)
        open_fact_supports(db)
        open_image_memory(db)
        assert _definitions(db) == expected
        validate_schema(db)
        assert image_cutover(db) == 0
        db.execute("DROP TABLE memory_image_fts_idx")
        with pytest.raises(ValueError, match="memory_image_fts_idx"):
            validate_schema(db)
    for existing in (False, True):
        home = AureusPaths(tmp_path / str(existing))
        home.data_dir.mkdir(parents=True)
        if existing:
            migrations._upgrade_database(home.database_file, PREVIOUS)
            with closing(open_connection(home.database_file)) as db, db:
                db.execute(
                    "INSERT INTO inbox_conversations "
                    "VALUES(1,'qq','bot','group','dst','','room',NULL,NULL)"
                )
                db.execute(
                    """INSERT INTO inbox_messages
                    (id,conversation_id,message_id,sender_id,sender_name,content,visibility,
                     trust,mentioned,timestamp,direction)
                    VALUES(42,1,'7','bot','bot','[图片]','group','verified_contact',0,?,
                           'outgoing')""",
                    (NOW.isoformat(),),
                )
                db.execute(
                    """INSERT INTO inbox_sent_media(message_id,component_position,kind,digest)
                       VALUES(42,1,'sticker',?)""",
                    ("a" * 64,),
                )
        result = migrations.prepare_database(home, ManualClock(NOW))
        assert result.fresh == (not existing)
        with closing(open_connection(home.database_file)) as db, db:
            assert _definitions(db) == expected
            assert image_cutover(db) == (42 if existing else 0)
            assert db.execute("SELECT count(*) FROM inbox_sent_media").fetchone()[0] == int(
                existing
            )
            for kind, table in IMAGE_MEMORY_OBJECTS:
                if kind == "table" and table != "memory_image_cutover":
                    assert not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            db.execute("INSERT INTO inbox_message_sequence VALUES(1,90)")
            open_image_memory(db)
            assert image_cutover(db) == (42 if existing else 0)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_standalone_support_indexes_follow_their_owner() -> None:
    with closing(sqlite3.connect(":memory:")) as db:
        open_image_memory(db)
        assert not _definitions(db).keys() & IMAGE_SUPPORT_INDEXES.keys()
        open_fact_supports(db)
        open_image_memory(db)
        for position, (_, name) in enumerate(IMAGE_SUPPORT_INDEXES):
            plan = db.execute(
                f"""EXPLAIN QUERY PLAN SELECT 1 FROM memory_fact_supports
                    WHERE route=? AND visibility=? AND json_extract(locations,'$[{position}][0]')=?
                    LIMIT 1""",
                ("room", "group", 3),
            )
            assert any(name in row[3] and "<expr>=?" in row[3] for row in plan)


@pytest.mark.parametrize(
    "definition",
    [
        "CREATE TABLE memory_image_work(work_key TEXT PRIMARY KEY)",
        "CREATE VIEW memory_image_history_positions AS SELECT 1",
        "CREATE VIRTUAL TABLE memory_image_fts USING fts5(terms)",
        "CREATE INDEX ix_image_support_source ON memory_fact_supports(route)",
    ],
)
def test_unexpected_definition_restores_previous_home(tmp_path: Path, definition: str) -> None:
    home = AureusPaths(tmp_path)
    home.data_dir.mkdir(parents=True)
    migrations._upgrade_database(home.database_file, PREVIOUS)
    with closing(open_connection(home.database_file)) as db, db:
        db.execute(definition)
        expected = _definitions(db)
    with pytest.raises(migrations.MigrationError) as failure:
        migrations.prepare_database(home, ManualClock(NOW))
    kind = "index" if "CREATE INDEX" in definition else "table"
    assert f"Unexpected {kind} definition" in str(failure.value.__cause__)
    assert migrations.current_version(home) == PREVIOUS
    with closing(open_connection(home.database_file, read_only=True)) as db:
        assert _definitions(db) == expected
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_interrupted_upgrade_recovers_then_reopens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = AureusPaths(tmp_path)
    home.data_dir.mkdir(parents=True)
    migrations._upgrade_database(home.database_file, PREVIOUS)
    upgrade = migrations._upgrade_database

    def interrupt(path: Path, revision: str) -> None:
        upgrade(path, revision)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "_upgrade_database", interrupt)
        with pytest.raises(KeyboardInterrupt):
            migrations.prepare_database(home, ManualClock(NOW))
    assert migrations.current_version(home) == PREVIOUS
    with closing(open_connection(home.database_file, read_only=True)) as db:
        assert not _definitions(db)
    assert migrations.prepare_database(home, ManualClock(NOW)).from_version == PREVIOUS
    assert migrations.prepare_database(home, ManualClock(NOW)).backup_path is None


@pytest.mark.parametrize(
    "populate",
    [
        "UPDATE memory_image_cutover SET sequence=1",
        "INSERT INTO memory_image_grants(owner_key,revision) VALUES('global',0)",
        "INSERT INTO memory_image_forward_sources VALUES(1,'owner','card','allowed')",
        "INSERT INTO memory_image_exclusions VALUES('" + "a" * 64 + "')",
        """INSERT INTO memory_image_work(
               work_key,purpose,location_key,source_revision,witness,generation,stage,
               due_at,created_at,updated_at)
           VALUES('w','live','[]','revision','{}','v1','acquire',0,0,0)""",
        """INSERT INTO memory_image_occurrences(
               location_key,family,owner_key,row_id,position_kind,path,source_revision,origin,
               kind,attachment_id,visibility,message_id,grant_revision,recorded_at,state)
           VALUES('["package","i","r","import","0"]','package','i','r','import','0',
               'revision','imported','image','a','import','','',0,'pending')""",
        """INSERT INTO memory_image_history_jobs(
               job_key,reference,tier,selection,limits,state,created_at,updated_at)
           VALUES('j','reviewed',1,'{}','{}','paused',0,0)""",
    ],
)
def test_downgrade_checks_all_tables_before_any_drop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, populate: str
) -> None:
    home = AureusPaths(tmp_path)
    home.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(home.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, REVISION)
    command.downgrade(config, PREVIOUS)
    with closing(open_connection(home.database_file)) as db:
        assert not _definitions(db)
    command.upgrade(config, REVISION)
    with closing(open_connection(home.database_file)) as db, db:
        db.execute(populate)
        expected = _definitions(db)
    with pytest.raises(ValueError, match="图片记忆"):
        command.downgrade(config, PREVIOUS)
    assert migrations.current_version(home) == REVISION
    with closing(open_connection(home.database_file, read_only=True)) as db:
        assert _definitions(db) == expected
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_offline_downgrade_cannot_drop_unchecked_evidence() -> None:
    config = migrations._alembic_config()
    config.set_main_option("sqlalchemy.url", "sqlite://")
    output = StringIO()
    config.output_buffer = output
    with pytest.raises(ValueError, match="离线"):
        command.downgrade(config, f"{REVISION}:{PREVIOUS}", sql=True)
    assert "DROP " not in output.getvalue()
