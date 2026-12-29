"""P8. Upgrade vector metadata without assigning identities to legacy rows."""

from contextlib import closing
from io import StringIO
from pathlib import Path
from sqlite3 import Connection, connect

import pytest
from alembic import command

from aureus.common import AureusPaths, ManualClock
from aureus.common.image_vector_schema import IMAGE_VECTOR_OBJECTS, open_image_vectors
from aureus.common.sqlite import open_connection
from aureus.common.sqlite_script import normalize_sql
from aureus.core import migrations
from aureus.core.migration_schema import create_schema, validate_schema
from tests.heartbeat.image_memory_cases import ASKED

BEFORE = "0041_image_memory"
VERSION = "0042_image_vector_meta"


def legacy(home: AureusPaths) -> None:
    home.data_dir.mkdir(parents=True)
    migrations._upgrade_database(home.database_file, "0040_sent_media")
    with closing(open_connection(home.database_file)) as db, db:
        db.execute(
            "INSERT INTO inbox_conversations VALUES(1,'qq','bot','group','dst','','room',NULL,NULL)"
        )
        db.execute(
            """INSERT INTO inbox_messages
                (id,conversation_id,message_id,sender_id,sender_name,content,visibility,
                 trust,mentioned,timestamp,direction)
                VALUES(42,1,'7','reader','reader','[图片]','group','verified_contact',0,?,
                       'incoming')""",
            (ASKED.isoformat(),),
        )
        db.execute("INSERT INTO inbox_image_vectors VALUES(101,42,'photo','route','[0,1]')")
    migrations._upgrade_database(home.database_file, BEFORE)
    assert migrations.current_version(home) == BEFORE


def check_legacy(db: Connection) -> None:
    assert [tuple(row) for row in db.execute("SELECT * FROM inbox_image_vectors")] == [
        (101, 42, "photo", "route", "[0,1]")
    ]


@pytest.mark.parametrize("existing", [False, True])
def test_vector_schema_matches_after_upgrade_and_reopen(tmp_path: Path, existing: bool) -> None:
    home = AureusPaths(tmp_path)
    if existing:
        legacy(home)
    for first in (True, False):
        result = migrations.prepare_database(home, ManualClock(ASKED))
        assert result.fresh == (first and not existing)
        assert migrations.current_version(home) == migrations.target_version()
        with closing(open_connection(home.database_file)) as db, db:
            open_image_vectors(db, validate_only=True)
            open_image_vectors(db)
            for (kind, name), sql in IMAGE_VECTOR_OBJECTS.items():
                row = db.execute(
                    "SELECT sql FROM sqlite_schema WHERE type=? AND name=?", (kind, name)
                ).fetchone()
                assert normalize_sql(row[0]) == normalize_sql(sql)
            assert not db.execute("SELECT 1 FROM inbox_image_vector_meta").fetchone()
            if existing:
                check_legacy(db)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_unversioned_schema_accepts_standalone_vector_objects() -> None:
    with closing(connect(":memory:")) as db:
        create_schema(db)
        open_image_vectors(db)
        validate_schema(db)
        db.execute("DROP INDEX ix_inbox_vector_space")
        db.execute("CREATE INDEX ix_inbox_vector_space ON inbox_image_vector_meta(digest)")
        with pytest.raises(ValueError, match="ix_inbox_vector_space"):
            validate_schema(db)


def test_collision_restores_before_version(tmp_path: Path) -> None:
    home = AureusPaths(tmp_path)
    legacy(home)
    with closing(open_connection(home.database_file)) as db, db:
        db.execute("CREATE TABLE inbox_image_vector_meta(original TEXT)")
        db.execute("INSERT INTO inbox_image_vector_meta VALUES('untouched')")
    with pytest.raises(migrations.MigrationError) as failure:
        migrations.prepare_database(home, ManualClock(ASKED))
    assert "Unexpected table definition" in str(failure.value.__cause__)
    assert migrations.current_version(home) == BEFORE
    with closing(open_connection(home.database_file, read_only=True)) as db:
        check_legacy(db)
        assert (
            db.execute("SELECT original FROM inbox_image_vector_meta").fetchone()[0] == "untouched"
        )


def test_downgrade_protects_bindings_and_retains_vectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = AureusPaths(tmp_path)
    legacy(home)
    monkeypatch.setenv("AUREUS_DB_PATH", str(home.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, VERSION)
    command.downgrade(config, BEFORE)
    with closing(open_connection(home.database_file)) as db:
        check_legacy(db)
        assert not db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name='inbox_image_vector_meta'"
        ).fetchone()
    command.upgrade(config, VERSION)
    with closing(open_connection(home.database_file)) as db, db:
        db.execute(
            "INSERT INTO inbox_image_vector_meta VALUES(101,?,?,'{}',?,?)",
            ("a" * 64, "sha256:" + "b" * 64, "c" * 64, "d" * 64),
        )
    with pytest.raises(ValueError, match="图片向量"):
        command.downgrade(config, BEFORE)
    assert migrations.current_version(home) == VERSION
    with closing(open_connection(home.database_file)) as db, db:
        check_legacy(db)
        assert db.execute("SELECT digest FROM inbox_image_vector_meta").fetchone()[0] == "a" * 64
        db.execute("DROP INDEX ix_inbox_vector_digest")
        db.execute("CREATE INDEX ix_inbox_vector_digest ON inbox_image_vector_meta(binding)")
    with pytest.raises(ValueError, match="Unexpected index definition"):
        command.downgrade(config, BEFORE)
    assert migrations.current_version(home) == VERSION


def test_offline_downgrade_refuses_to_drop_unchecked_rows() -> None:
    config = migrations._alembic_config()
    config.set_main_option("sqlalchemy.url", "sqlite://")
    output = StringIO()
    config.output_buffer = output
    with pytest.raises(ValueError, match="离线"):
        command.downgrade(config, f"{VERSION}:{BEFORE}", sql=True)
    assert "DROP " not in output.getvalue()
