"""迁移基础只读版本表并在合成 SQLite 库上验证在线备份。"""

import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.exc import OperationalError

from aureus.common import AureusPaths, BudgetCalendar, ManualClock
from aureus.common.inbox_message_schema import HEARD_OBJECTS
from aureus.common.inbox_sent_media_schema import SENT_MEDIA_OBJECTS
from aureus.core import migrations
from aureus.core.database_operation import DatabaseOperationBusyError, database_operation_lock
from aureus.core.migration_schema import (
    _LEGACY_TABLE_DEFINITIONS,
    CANONICAL_OBJECTS,
    OPTIONAL,
    POST_BASELINE_OBJECTS,
    REQUIRED,
    _normalize_sql,
    create_schema,
    validate_schema,
)
from aureus.core.migrations import (
    DatabaseVersionError,
    MigrationError,
    backup_database,
    current_version,
    prepare_database,
    stamp_baseline,
    target_version,
)
from aureus.core.open_loops_schema import (
    CURIOSITY_FINDINGS_TABLE,
    CURIOSITY_FINDINGS_TRIGGER,
    INTERNAL_THOUGHT_OBJECTS,
)
from aureus.core.portability import export_data, import_data
from aureus.core.runtime import open_core
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.memory import MemoryEntry, MemoryIndex
from aureus.safety import Ledger
from aureus.timeline import ActorType, TimelineDatabase
from aureus.timeline.focus_memory import FocusMemoryStore

NOW = datetime(2026, 12, 1, tzinfo=UTC)
BACKGROUND_OBJECTS = {
    ("table", "background_jobs"),
    ("table", "read_models"),
    ("index", "ix_background_jobs_claim"),
    ("index", "ix_background_jobs_lease"),
    ("index", "ix_read_models_status"),
    ("index", "ux_background_jobs_active_unique"),
}
POST_BASELINE_MIGRATION_OBJECTS = set(POST_BASELINE_OBJECTS)
VITAL_SIGNS_COLUMNS = ("social_battery", "circadian_vitality", "global_boredom")
SYNTHETIC_MIGRATION_PARAMETER = "synthetic private migration value"
SYNTHETIC_MIGRATION_SQL = "INSERT INTO missing_migration_table VALUES (?)"
HISTORICAL_BUNDLE_VECTORS_DDL = """CREATE TABLE IF NOT EXISTS memory_bundle_vectors (
    installation_id TEXT NOT NULL, space TEXT NOT NULL, fingerprint TEXT NOT NULL,
    source_key TEXT NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY (installation_id, space, source_key)
) WITHOUT ROWID"""
HISTORICAL_LANGUAGE_PACKAGE_CORPUS_DDL = """CREATE TABLE language_package_corpus (
    digest TEXT PRIMARY KEY NOT NULL REFERENCES language_package_rows(digest)
)"""
LANGUAGE_PACKAGE_CORPUS_REVERSED_DDL = """CREATE TABLE language_package_corpus (
    digest TEXT NOT NULL PRIMARY KEY REFERENCES language_package_rows(digest)
)"""
LANGUAGE_PACKAGE_CORPUS_WRONG_REFERENCE_DDL = """CREATE TABLE language_package_corpus (
    digest TEXT PRIMARY KEY NOT NULL REFERENCES other_language_package_rows(digest)
)"""
MEMORY_EDITS_ORIGINAL_DDL = """CREATE TABLE memory_edits (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    entry_id INTEGER NOT NULL,
    edited_content TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    UNIQUE(kind, entry_id)
)"""
MEMORY_EDITS_WITH_REMOVED_DDL = """CREATE TABLE memory_edits (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    entry_id INTEGER NOT NULL,
    edited_content TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    is_removed INTEGER NOT NULL DEFAULT 0,
    UNIQUE(kind, entry_id)
)"""
MEMORY_EDITS_ADD_COLUMN_SQL = {
    "is_removed": "ALTER TABLE memory_edits ADD COLUMN is_removed INTEGER NOT NULL DEFAULT 0",
    "revision": "ALTER TABLE memory_edits ADD COLUMN revision INTEGER NOT NULL DEFAULT 0",
    "is_bundle_removed": (
        "ALTER TABLE memory_edits ADD COLUMN is_bundle_removed INTEGER NOT NULL DEFAULT 0"
    ),
}
MEMORY_EDITS_HISTORICAL_LAYOUTS = (
    ("52c8 original CREATE", MEMORY_EDITS_ORIGINAL_DDL, ()),
    ("83406 fresh CREATE", MEMORY_EDITS_WITH_REMOVED_DDL, ()),
    ("83406 adds removed to original CREATE", MEMORY_EDITS_ORIGINAL_DDL, ("is_removed",)),
    (
        "original create, then removed, bundle, revision ALTERs",
        MEMORY_EDITS_ORIGINAL_DDL,
        ("is_removed", "is_bundle_removed", "revision"),
    ),
    (
        "83406 fresh CREATE, then bundle and revision ALTERs",
        MEMORY_EDITS_WITH_REMOVED_DDL,
        ("is_bundle_removed", "revision"),
    ),
    (
        "original create, then removed, revision, bundle ALTERs",
        MEMORY_EDITS_ORIGINAL_DDL,
        ("is_removed", "revision", "is_bundle_removed"),
    ),
    (
        "original create, then removed and bundle ALTERs",
        MEMORY_EDITS_ORIGINAL_DDL,
        ("is_removed", "is_bundle_removed"),
    ),
    (
        "83406 fresh CREATE, then revision and bundle ALTERs",
        MEMORY_EDITS_WITH_REMOVED_DDL,
        ("revision", "is_bundle_removed"),
    ),
    (
        "83406 fresh CREATE, then bundle ALTER",
        MEMORY_EDITS_WITH_REMOVED_DDL,
        ("is_bundle_removed",),
    ),
)


def _database(paths: AureusPaths) -> sqlite3.Connection:
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(paths.database_file)


def _replace_memory_edits_with_historical_layout(
    connection: sqlite3.Connection,
    *,
    create_sql: str,
    added_columns: tuple[str, ...],
) -> dict[str, object]:
    connection.execute("DROP TABLE memory_edits")
    connection.execute(create_sql)
    for column in added_columns:
        connection.execute(MEMORY_EDITS_ADD_COLUMN_SQL[column])
    for trigger_name in ("memory_edits_insert", "memory_edits_update"):
        statement = CANONICAL_OBJECTS["trigger", trigger_name]
        assert statement is not None
        connection.execute(statement)

    row = {
        "id": 717,
        "kind": "live",
        "entry_id": 51,
        "edited_content": "保留的合成修正",
        "is_enabled": 0,
        "is_removed": 1,
        "revision": 23,
        "is_bundle_removed": 1,
    }
    columns = {result[1] for result in connection.execute("PRAGMA table_info(memory_edits)")}
    inserted_columns = [name for name in row if name in columns]
    connection.execute(
        f"INSERT INTO memory_edits ({', '.join(inserted_columns)}) "
        f"VALUES ({', '.join('?' for _ in inserted_columns)})",
        [row[name] for name in inserted_columns],
    )
    return {name: row[name] for name in inserted_columns}


def test_current_version_returns_none_without_database_or_version_table(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    assert current_version(paths) is None
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE synthetic (value TEXT)")
    assert current_version(paths) is None


def test_current_version_rejects_unknown_and_multiple_revisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    revision_dir = _revision_directory(tmp_path)
    monkeypatch.setattr(
        migrations,
        "_alembic_config",
        lambda: Config(str(revision_dir / "alembic.ini")),
    )
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('unknown_revision')")
    with pytest.raises(DatabaseVersionError, match="无法识别"):
        current_version(paths)

    with closing(sqlite3.connect(paths.database_file)) as connection, connection:
        connection.execute("DELETE FROM alembic_version")
        connection.executemany("INSERT INTO alembic_version VALUES (?)", [("first",), ("second",)])
    with pytest.raises(DatabaseVersionError, match="多个版本"):
        current_version(paths)


@pytest.mark.parametrize("revision", ["abc", "head"])
def test_current_version_rejects_revision_aliases_and_prefixes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, revision: str
) -> None:
    revision_dir = _revision_directory(tmp_path)
    monkeypatch.setattr(
        migrations,
        "_alembic_config",
        lambda: Config(str(revision_dir / "alembic.ini")),
    )
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
    with pytest.raises(DatabaseVersionError, match="无法识别"):
        current_version(paths)


def test_alembic_config_resolves_migrations_from_another_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = migrations._alembic_config()
    monkeypatch.chdir(tmp_path)
    script_location = config.get_main_option("script_location")
    assert script_location is not None and Path(script_location).is_absolute()
    assert ScriptDirectory.from_config(config).dir == str(
        Path(migrations.__file__).resolve().parents[2] / "migrations"
    )


@pytest.mark.parametrize("revision", ["baseline", "incremental"])
def test_current_version_accepts_head_and_historical_revisions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, revision: str
) -> None:
    revision_dir = _revision_directory(tmp_path)
    monkeypatch.setattr(
        migrations,
        "_alembic_config",
        lambda: Config(str(revision_dir / "alembic.ini")),
    )
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
    assert current_version(paths) == revision


def test_backup_database_uses_sqlite_online_backup_and_unique_names(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("CREATE TABLE synthetic (value TEXT NOT NULL)")
        connection.execute("INSERT INTO synthetic VALUES ('preserved')")
        connection.commit()
        assert paths.database_file.with_suffix(".db-wal").stat().st_size > 0
        first = backup_database(paths, ManualClock(NOW))
        second = backup_database(paths, ManualClock(NOW))
    assert first.is_file() and second.is_file() and first != second
    with closing(sqlite3.connect(first)) as connection:
        assert connection.execute("SELECT value FROM synthetic").fetchone() == ("preserved",)


def test_backup_database_requires_existing_source_database(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with pytest.raises(MigrationError, match="不存在"):
        backup_database(paths, ManualClock(NOW))


@pytest.mark.parametrize("entry", ["environment", "connection", "transaction"])
def test_online_env_executes_revisions_with_explicit_database_or_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    config = _online_revision_config(tmp_path)
    database = tmp_path / "explicit # database.db"
    if entry == "environment":
        monkeypatch.setenv("AUREUS_DB_PATH", str(database))
        command.upgrade(config, "head")
    else:
        monkeypatch.delenv("AUREUS_DB_PATH", raising=False)
        engine = create_engine(URL.create("sqlite", database=str(database)))
        try:
            with engine.connect() as connection:
                if entry == "transaction":
                    with connection.begin():
                        config.attributes["connection"] = connection
                        command.upgrade(config, "head")
                        assert connection.in_transaction()
                else:
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
                    assert not connection.in_transaction()
        finally:
            engine.dispose()
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT value FROM synthetic").fetchall() == [
            ("preserved",),
            ("incremental",),
        ]
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "incremental",
        )


def test_current_version_encodes_path_and_closes_read_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home # encoded % directory")
    revision_dir = _revision_directory(tmp_path)
    monkeypatch.setattr(
        migrations, "_alembic_config", lambda: Config(str(revision_dir / "alembic.ini"))
    )
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE alembic_version (version_num TEXT)")
        connection.execute("INSERT INTO alembic_version VALUES ('baseline')")
    connections = _track_connections(monkeypatch)
    assert current_version(paths) == "baseline"
    assert len(connections) == 1
    _assert_closed(connections)


def test_backup_uses_readonly_source_and_closes_both_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home # backup")
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE synthetic (value TEXT)")
        connection.execute("INSERT INTO synthetic VALUES ('preserved')")
    connections = _track_connections(monkeypatch)
    backup = backup_database(paths, ManualClock(NOW))
    assert backup.is_file()
    assert len(connections) == 2
    _assert_closed(connections)


def test_backup_collision_keeps_other_file_and_uses_exclusive_next_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        connection.execute("CREATE TABLE synthetic (value TEXT)")
    original_open = Path.open
    occupied: list[Path] = []

    def collide(path: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode == "xb" and not occupied:
            occupied.append(path)
            with original_open(path, "wb") as other_file:
                other_file.write(b"other process snapshot")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", collide)
    backup = backup_database(paths, ManualClock(NOW))
    assert backup != occupied[0]
    assert occupied[0].read_bytes() == b"other process snapshot"


def test_backup_directory_failure_is_reported_with_original_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)):
        pass
    original_mkdir = Path.mkdir
    failure = PermissionError("synthetic unwritable snapshots")

    def denied(path: Path, *args: Any, **kwargs: Any) -> None:
        if path == paths.snapshots_dir:
            raise failure
        original_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", denied)
    with pytest.raises(MigrationError) as captured:
        backup_database(paths, ManualClock(NOW))
    assert captured.value.__cause__ is failure


def test_canonical_baseline_creates_full_schema(tmp_path: Path) -> None:
    database = tmp_path / "canonical.db"
    with closing(sqlite3.connect(database)) as connection:
        create_schema(connection)
        validate_schema(connection)
        actual = {
            (row[0], row[1])
            for row in connection.execute(
                "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            )
        }
    assert actual == set(CANONICAL_OBJECTS)
    assert REQUIRED | OPTIONAL.keys() == CANONICAL_OBJECTS.keys()


def test_canonical_baseline_accepts_ledger_budget_index(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
    ledger = Ledger(paths.database_file, ManualClock(NOW), calendar=BudgetCalendar(UTC))
    ledger.open()
    ledger.close()
    with closing(_database(paths)) as connection:
        validate_schema(connection)
        assert connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_ledger_month_tokens'"
        ).fetchone() == (
            "CREATE INDEX idx_ledger_month_tokens "
            "ON ledger(timestamp, prompt_tokens, completion_tokens, organ_id)",
        )


def test_alembic_upgrade_head_builds_canonical_and_background_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "fresh.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    command.upgrade(migrations._alembic_config(), "head")
    with closing(sqlite3.connect(database)) as connection:
        actual = {
            (row[0], row[1])
            for row in connection.execute(
                "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                "AND name <> 'alembic_version'"
            )
        }
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            target_version(),
        )
    assert actual == set(CANONICAL_OBJECTS) | BACKGROUND_OBJECTS | POST_BASELINE_MIGRATION_OBJECTS


def test_visible_incoming_index_upgrade_backup_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    previous = "0023_jargon_support"
    revision = "0024_visible_incoming"
    monkeypatch.setattr(migrations, "target_version", lambda: revision)
    index = ("index", "inbox_messages_visible_incoming")
    migrations._upgrade_database(paths.database_file, previous)
    with closing(_database(paths)) as database, database:
        database.execute("""
            INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
                temporary_group_id, name, first_read_id, last_read_id)
            VALUES (1, 'qq', 'bot', 'group', 'room', '', 'Room', 1, 1)
        """)
        database.executemany(
            """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id, sender_name,
                   content, visibility, trust, mentioned, timestamp, direction)
               VALUES (?, 1, ?, 'sender', 'Sender', 'original', ?, 'unverified', 0, ?, ?)""",
            [
                (1, "a", "group", NOW.isoformat(), "incoming"),
                (2, "b", "private", NOW.isoformat(), "incoming"),
                (3, "c", "public", NOW.isoformat(), "recalled"),
                (4, "d", "user_only", NOW.isoformat(), "incoming"),
            ],
        )
        original = database.execute("SELECT * FROM inbox_messages ORDER BY id").fetchall()
    before = _database_snapshot(paths.database_file)
    assert index not in before
    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version == previous and result.to_version == revision
    assert result.backup_path is not None and _database_snapshot(result.backup_path) == before
    assert _database_snapshot(paths.database_file) == {
        **before,
        index: POST_BASELINE_OBJECTS[index],
    }
    # Opening today's standalone store also installs columns newer than this pinned migration.
    standalone = tmp_path / "standalone.db"
    with closing(_database(paths)) as source, closing(sqlite3.connect(standalone)) as copy:
        source.backup(copy)
    store = InboxStore(standalone, ManualClock(NOW))
    assert store.list_conversations(visible_to_user=True)[0].unread_count == 1
    assert store.list_conversations()[0].unread_count == 2
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    command.downgrade(migrations._alembic_config(), previous)
    assert current_version(paths) == previous and _database_snapshot(paths.database_file) == before
    for path in (paths.database_file, result.backup_path):
        with closing(sqlite3.connect(path)) as connection:
            assert (
                connection.execute("SELECT * FROM inbox_messages ORDER BY id").fetchall()
                == original
            )
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    # A standalone store can add the index before Alembic upgrades a versioned database.
    InboxStore(paths.database_file, ManualClock(NOW))
    command.upgrade(migrations._alembic_config(), revision)
    assert current_version(paths) == revision
    assert _database_snapshot(paths.database_file)[index] == POST_BASELINE_OBJECTS[index]


def test_qq_sender_nickname_preserves_old_rows_and_standalone_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    previous = "0024_visible_incoming"
    revision = "0025_qq_sender_nickname"
    migrations._upgrade_database(paths.database_file, previous)
    with closing(_database(paths)) as database, database:
        database.execute("""
            INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
                temporary_group_id, name, first_read_id, last_read_id)
            VALUES (1, 'qq', 'bot', 'group', 'room', '', '测试群', 1, 1)
        """)
        database.execute(
            """
            INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id, sender_name,
                content, visibility, trust, mentioned, timestamp)
            VALUES (1, 1, 'old', 'friend', '旧群名片', '原件', 'group', 'verified_contact', 0, ?)
        """,
            (NOW.isoformat(),),
        )
    before = _database_snapshot(paths.database_file)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, revision)
    with closing(_database(paths)) as database:
        assert database.execute(
            "SELECT sender_name, sender_nickname FROM inbox_messages"
        ).fetchall() == [("旧群名片", None)]
    # Today's standalone schema also installs 0026. Keep the downgrade pinned to 0025.
    standalone = tmp_path / "standalone.db"
    with closing(_database(paths)) as source, closing(sqlite3.connect(standalone)) as copy:
        source.backup(copy)
    old = InboxStore(standalone, ManualClock(NOW)).get_message_by_id(1)
    assert old and old.bot_sender_name == old.sender_name == "旧群名片"
    assert old.perception.sender_nickname is None and old.perception.sender_group_card is None
    assert old.status == "read"
    command.downgrade(config, previous)
    assert _database_snapshot(paths.database_file) == before
    InboxStore(paths.database_file, ManualClock(NOW))
    command.upgrade(config, revision)
    assert current_version(paths) == revision


def test_heard_upgrade_never_infers_intake_from_read_cursor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    previous, revision = "0025_qq_sender_nickname", "0026_inbox_heard"
    monkeypatch.setattr(migrations, "target_version", lambda: revision)
    migrations._upgrade_database(paths.database_file, previous)
    with closing(_database(paths)) as database, database:
        database.execute("""
            INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
                temporary_group_id, name, first_read_id, last_read_id)
            VALUES (1, 'qq', 'bot', 'group', 'room', '', 'Room', 1, 1)
        """)
        database.execute(
            """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id,
                sender_name, sender_nickname, content, visibility, trust, mentioned, timestamp)
            VALUES (1, 1, 'old', 'friend', 'Card', 'Nick', 'Old', 'group',
                'verified_contact', 0, ?)""",
            (NOW.isoformat(),),
        )
    before = _database_snapshot(paths.database_file)
    result = prepare_database(paths, ManualClock(NOW))
    assert (result.from_version, result.to_version) == (previous, revision)
    assert result.backup_path and _database_snapshot(result.backup_path) == before
    assert _database_snapshot(paths.database_file) == {**before, **HEARD_OBJECTS}
    with closing(_database(paths)) as database, database:
        assert database.execute("SELECT * FROM inbox_heard").fetchall() == []
        database.execute("INSERT INTO inbox_heard VALUES (1)")
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.downgrade(config, previous)
    assert _database_snapshot(paths.database_file) == before
    with closing(_database(paths)) as database:
        assert database.execute(
            "SELECT sender_name, sender_nickname, content FROM inbox_messages"
        ).fetchall() == [("Card", "Nick", "Old")]
    InboxStore(paths.database_file, ManualClock(NOW))
    command.upgrade(config, revision)
    assert current_version(paths) == revision
    # The current standalone Inbox installed 0040 independently of the pinned migration.
    assert _database_snapshot(paths.database_file) == {
        **before,
        **HEARD_OBJECTS,
        **SENT_MEDIA_OBJECTS,
    }


def test_maintenance_migration_preserves_standalone_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    previous, revision = "0026_inbox_heard", "0027_language_maintenance"
    monkeypatch.setattr(migrations, "target_version", lambda: revision)
    migrations._upgrade_database(paths.database_file, previous)
    before = _database_snapshot(paths.database_file)
    result = prepare_database(paths, ManualClock(NOW))
    assert (result.from_version, result.to_version) == (previous, revision)
    assert result.backup_path and _database_snapshot(result.backup_path) == before
    assert _database_snapshot(paths.database_file).keys() - before.keys() == {
        ("table", "language_maintenance")
    }
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.downgrade(config, previous)
    assert _database_snapshot(paths.database_file) == before
    with closing(_database(paths)) as database, database:
        database.execute(POST_BASELINE_OBJECTS[("table", "language_maintenance")])
        database.execute(
            "INSERT INTO language_maintenance(id,started_at) VALUES(1,?)", (NOW.isoformat(),)
        )
    command.upgrade(config, revision)
    with closing(_database(paths)) as database:
        assert database.execute("SELECT started_at FROM language_maintenance").fetchone() == (
            NOW.isoformat(),
        )


def test_heard_upgrade_rejects_an_unrecognized_table(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    migrations._upgrade_database(paths.database_file, "0025_qq_sender_nickname")
    with closing(_database(paths)) as database, database:
        database.execute("CREATE TABLE inbox_heard (message_id TEXT)")
    before = _database_snapshot(paths.database_file)
    with pytest.raises(MigrationError) as raised:
        prepare_database(paths, ManualClock(NOW))
    assert isinstance(raised.value.__cause__, ValueError)
    assert "inbox_heard" in str(raised.value.__cause__)
    assert current_version(paths) == "0025_qq_sender_nickname"
    assert _database_snapshot(paths.database_file) == before


def test_visible_incoming_index_rejects_conflicting_definition(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    migrations._upgrade_database(paths.database_file, "0023_jargon_support")
    with closing(_database(paths)) as database, database:
        database.execute(
            "CREATE INDEX inbox_messages_visible_incoming ON inbox_messages(sender_id)"
        )
    before = _database_snapshot(paths.database_file)
    with pytest.raises(MigrationError) as raised:
        prepare_database(paths, ManualClock(NOW))
    assert isinstance(raised.value.__cause__, ValueError)
    assert "inbox_messages_visible_incoming" in str(raised.value.__cause__)
    assert current_version(paths) == "0023_jargon_support"
    assert _database_snapshot(paths.database_file) == before


def test_ledger_budget_index_migration_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "ledger-index.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = migrations._alembic_config()
    command.upgrade(config, "0015_working_memory_focus")
    command.upgrade(config, "0016_ledger_budget_index")
    with closing(sqlite3.connect(database)) as connection:
        index_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' "
            "AND name = 'idx_ledger_month_tokens'"
        ).fetchone()
        assert index_sql is not None
        assert "ON ledger(timestamp, prompt_tokens, completion_tokens, organ_id)" in index_sql[0]
    command.downgrade(config, "0015_working_memory_focus")
    with closing(sqlite3.connect(database)) as connection:
        assert (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' "
                "AND name = 'idx_ledger_month_tokens'"
            ).fetchone()
            is None
        )


def test_focus_memory_source_kind_migration_preserves_timeline_items_and_rejects_data_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "focus-source-kind.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(database))
    config = migrations._alembic_config()
    command.upgrade(config, "0016_ledger_budget_index")
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "INSERT INTO working_memory_focus_items VALUES (1, 'focus', '旧精选', '群聊', ?)",
            (NOW.isoformat(),),
        )
        connection.execute(
            "INSERT INTO working_memory_focus_seen VALUES (1, ?)", (NOW.isoformat(),)
        )
        connection.execute("INSERT INTO working_memory_focus_archive VALUES (1, 99)")
    command.upgrade(config, "head")
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(
            "SELECT source_kind, record_id, why FROM working_memory_focus_items"
        ).fetchall() == [("timeline", 1, "旧精选")]
        assert connection.execute(
            "SELECT source_kind, record_id, seen_at FROM working_memory_focus_seen"
        ).fetchall() == [("timeline", 1, NOW.isoformat())]
        assert connection.execute(
            "SELECT source_kind, record_id, summary_id FROM working_memory_focus_archive"
        ).fetchall() == [("timeline", 1, 99)]
        connection.execute(
            "INSERT INTO working_memory_focus_items "
            "VALUES ('inbox', 1, 'focus', '收件箱精选', '群聊', ?)",
            (NOW.isoformat(),),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO working_memory_focus_items "
                "VALUES ('timeline', 1, 'focus', '重复', '群聊', ?)",
                (NOW.isoformat(),),
            )
    with pytest.raises(ValueError, match="旧版无法表示"):
        command.downgrade(config, "0016_ledger_budget_index")
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute(
            "SELECT source_kind, record_id FROM working_memory_focus_items ORDER BY source_kind"
        ).fetchall() == [("inbox", 1), ("timeline", 1)]


def test_focus_memory_source_kind_migration_matches_post_baseline(tmp_path: Path) -> None:
    database = tmp_path / "focus-source-kind-schema.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        create_schema(connection)
    FocusMemoryStore(database).open()
    with closing(sqlite3.connect(database)) as connection:
        validate_schema(connection)


def test_expression_index_migration_seeds_active_version_from_legacy_rows(
    tmp_path: Path,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        connection.execute(
            "INSERT INTO expression_runtime_vectors VALUES (?, ?, ?, ?, ?, ?)",
            ("synthetic-space", "synthetic:01", "fingerprint-1", "[1.0, 0.0]", 2, 0),
        )
        connection.execute(
            "INSERT INTO expression_runtime_generations VALUES (?, ?)",
            ("synthetic-space", 7),
        )
    stamp_baseline(paths)
    result = prepare_database(paths, ManualClock(NOW))
    assert result.to_version == current_version(paths) == target_version()
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute(
            "SELECT space, version, state FROM expression_runtime_versions"
        ).fetchall() == [("synthetic-space", 1, "published")]
        assert connection.execute(
            "SELECT space, version FROM expression_runtime_active_versions"
        ).fetchall() == [("synthetic-space", 1)]
        assert connection.execute(
            "SELECT entry_key, fingerprint, dimension FROM expression_runtime_version_vectors"
        ).fetchall() == [("synthetic:01", "fingerprint-1", 2)]
        assert connection.execute(
            "SELECT generation FROM expression_runtime_generations WHERE space = ?",
            ("synthetic-space",),
        ).fetchone() == (7,)
        assert connection.execute(
            "SELECT entry_key FROM expression_runtime_vectors"
        ).fetchall() == [("synthetic:01",)]


def test_open_core_upgrades_qq_group_badges_and_preserves_original(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    clock = ManualClock(NOW)
    _write_synthetic_home(paths)
    migrations._upgrade_database(paths.database_file, "0009_profile_refresh")
    with closing(_database(paths)) as database, database:
        database.execute("""
            INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
                temporary_group_id, name, first_read_id, last_read_id)
            VALUES (1, 'qq', '1', 'group', '2', '', '合成群', 1, 1)
        """)
        database.execute("""
            INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id, sender_name,
                content, visibility, trust, mentioned, timestamp)
            VALUES (1, 1, '3', '4', '旧群名片', '原件', 'group', 'unverified', 0,
                    '2026-01-02T00:00:00+00:00')
        """)
    with open_core(paths, fake_organs=True, clock=clock, to_console=False):
        assert current_version(paths) == target_version()
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("""
            SELECT m.id, m.sender_id, m.sender_name, m.content, m.sender_group_title,
                   m.sender_group_level, c.first_read_id, c.last_read_id
            FROM inbox_messages m JOIN inbox_conversations c ON c.id = m.conversation_id
        """).fetchone() == (1, "4", "旧群名片", "原件", None, None, 1, 1)
    assert any(paths.snapshots_dir.iterdir())


def test_wheel_configuration_includes_alembic_script_assets() -> None:
    root = Path(__file__).resolve().parents[2]
    config = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert (
        'force-include = { "alembic.ini" = "alembic.ini", "migrations" = "migrations" }' in config
    )
    assert (root / "alembic.ini").is_file()
    assert (root / "migrations" / "env.py").is_file()
    assert (root / "migrations" / "script.py.mako").is_file()
    assert (root / "migrations" / "versions" / "0001_baseline.py").is_file()
    assert (root / "migrations" / "versions" / "0002_background_jobs_read_models.py").is_file()
    assert (root / "migrations" / "versions" / "0003_expression_runtime_versions.py").is_file()


def test_prepare_database_builds_fresh_schema_after_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    original = migrations.command.upgrade

    def assert_backup_precedes_upgrade(config: Config, revision: str) -> None:
        assert list(paths.snapshots_dir.glob("aureus-before-migration-*.db"))
        original(config, revision)

    monkeypatch.setattr(migrations.command, "upgrade", assert_backup_precedes_upgrade)
    result = prepare_database(paths, ManualClock(NOW))
    assert result.fresh
    assert result.from_version is None
    assert result.to_version == target_version()
    assert result.backup_path is not None and result.backup_path.is_file()
    with closing(sqlite3.connect(paths.database_file)) as database:
        objects = {
            (row[0], row[1])
            for row in database.execute(
                "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                "AND name <> 'alembic_version'"
            )
        }
    assert objects == set(CANONICAL_OBJECTS) | BACKGROUND_OBJECTS | POST_BASELINE_MIGRATION_OBJECTS
    assert ("table", "memory_bundle_vectors") not in objects
    assert ("table", "language_package_corpus") not in objects
    with closing(sqlite3.connect(result.backup_path)) as backup:
        assert backup.execute("SELECT name FROM sqlite_master").fetchall() == []


def test_prepare_database_stamps_existing_rows_unchanged(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(
            "INSERT INTO timeline(timestamp, actor_type, actor_id, event_type, content, visibility)"
            " VALUES ('now', 'user', 'synthetic', 'message', 'keep row', 'user_only')"
        )
    before = _database_snapshot(paths.database_file)
    _expect_qq_sender_columns(before)
    _expect_curiosity_findings(before)
    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version is None
    assert result.to_version == target_version()
    assert result.backup_path is not None
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("SELECT content FROM timeline").fetchone() == ("keep row",)
        assert database.execute("SELECT version_num FROM alembic_version").fetchone() == (
            target_version(),
        )
    after = _database_snapshot(paths.database_file)
    _strip_vital_signs_columns(after)
    assert {
        key: sql
        for key, sql in after.items()
        if key != ("table", "alembic_version")
        and key not in BACKGROUND_OBJECTS
        and key not in POST_BASELINE_MIGRATION_OBJECTS
    } == before
    assert after.keys() >= BACKGROUND_OBJECTS | POST_BASELINE_MIGRATION_OBJECTS
    assert ("table", "alembic_version") in after


def test_prepare_database_preserves_retired_bundle_vectors(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    row = ("synthetic-installation", "text", "synthetic-fingerprint", "paragraph:1", b"\x00\x01")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(HISTORICAL_BUNDLE_VECTORS_DDL)
        database.execute("INSERT INTO memory_bundle_vectors VALUES (?, ?, ?, ?, ?)", row)

    before = _database_snapshot(paths.database_file)
    _expect_qq_sender_columns(before)
    _expect_curiosity_findings(before)
    result = prepare_database(paths, ManualClock(NOW))

    assert result.from_version is None
    assert current_version(paths) == result.to_version == target_version()
    assert result.backup_path is not None
    after = _database_snapshot(paths.database_file)
    del after[("table", "alembic_version")]
    for key in BACKGROUND_OBJECTS:
        del after[key]
    for key in POST_BASELINE_MIGRATION_OBJECTS:
        del after[key]
    _strip_vital_signs_columns(after)
    assert after == before
    for database_file in (paths.database_file, result.backup_path):
        with closing(sqlite3.connect(database_file)) as database:
            assert database.execute("SELECT * FROM memory_bundle_vectors").fetchall() == [row]


def test_prepare_database_rejects_mismatched_retired_bundle_vectors(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(HISTORICAL_BUNDLE_VECTORS_DDL.removesuffix(" WITHOUT ROWID"))

    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match=r"基线不匹配.*memory_bundle_vectors"):
        prepare_database(paths, ManualClock(NOW))

    assert paths.database_file.read_bytes() == before
    assert current_version(paths) is None
    assert not paths.snapshots_dir.exists()


def test_prepare_database_preserves_retired_language_package_corpus(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(
            "INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "synthetic-digest",
                "expression",
                "合成表达",
                "",
                "",
                1,
                "合成来源",
                "{}",
            ),
        )
        database.execute(HISTORICAL_LANGUAGE_PACKAGE_CORPUS_DDL)
        database.execute("INSERT INTO language_package_corpus VALUES (?)", ("synthetic-digest",))

    before = _database_snapshot(paths.database_file)
    _expect_qq_sender_columns(before)
    _expect_curiosity_findings(before)
    result = prepare_database(paths, ManualClock(NOW))

    assert result.from_version is None
    assert current_version(paths) == result.to_version == target_version()
    assert result.backup_path is not None
    after = _database_snapshot(paths.database_file)
    del after[("table", "alembic_version")]
    for key in BACKGROUND_OBJECTS | POST_BASELINE_MIGRATION_OBJECTS:
        del after[key]
    _strip_vital_signs_columns(after)
    assert after == before
    for database_file in (paths.database_file, result.backup_path):
        with closing(sqlite3.connect(database_file)) as database:
            assert database.execute("SELECT * FROM language_package_corpus").fetchall() == [
                ("synthetic-digest",)
            ]


def test_stamp_baseline_accepts_retired_language_package_corpus(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(
            "INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "synthetic-digest",
                "expression",
                "合成表达",
                "",
                "",
                1,
                "合成来源",
                "{}",
            ),
        )
        database.execute(HISTORICAL_LANGUAGE_PACKAGE_CORPUS_DDL)
        database.execute("INSERT INTO language_package_corpus VALUES (?)", ("synthetic-digest",))

    stamp_baseline(paths)

    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("SELECT * FROM language_package_corpus").fetchall() == [
            ("synthetic-digest",)
        ]


@pytest.mark.parametrize(
    "create_sql",
    [LANGUAGE_PACKAGE_CORPUS_REVERSED_DDL, LANGUAGE_PACKAGE_CORPUS_WRONG_REFERENCE_DDL],
)
def test_prepare_database_rejects_mismatched_retired_language_package_corpus(
    tmp_path: Path, create_sql: str
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(create_sql)

    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match=r"基线不匹配.*language_package_corpus"):
        prepare_database(paths, ManualClock(NOW))

    assert paths.database_file.read_bytes() == before
    assert current_version(paths) is None
    assert not paths.snapshots_dir.exists()


def test_open_core_accepts_retired_language_package_corpus(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths)
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(
            "INSERT INTO language_package_rows VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "synthetic-digest",
                "expression",
                "合成表达",
                "",
                "",
                1,
                "合成来源",
                "{}",
            ),
        )
        database.execute(HISTORICAL_LANGUAGE_PACKAGE_CORPUS_DDL)
        database.execute("INSERT INTO language_package_corpus VALUES (?)", ("synthetic-digest",))

    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.language is not None
        with closing(sqlite3.connect(paths.database_file)) as database:
            assert database.execute("SELECT * FROM language_package_corpus").fetchall() == [
                ("synthetic-digest",)
            ]

    assert current_version(paths) == target_version()


@pytest.mark.parametrize(
    ("already_has_components", "has_unique_constraint"),
    [(True, True), (False, True), (True, False)],
)
def test_existing_inbox_altered_by_store_survives_import_and_baseline(
    tmp_path: Path, already_has_components: bool, has_unique_constraint: bool
) -> None:
    paths = AureusPaths(tmp_path / "old")
    clock = ManualClock(NOW)
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute("DROP TABLE inbox_messages")
        components_sql = "components TEXT NOT NULL DEFAULT '[]'," if already_has_components else ""
        unique_sql = ", UNIQUE (conversation_id, message_id)" if has_unique_constraint else ""
        database.execute(f"""
            CREATE TABLE inbox_messages (
                id INTEGER PRIMARY KEY,
                conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
                message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
                content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
                mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
                source_message_id TEXT, timestamp TEXT NOT NULL,
                attachments TEXT NOT NULL DEFAULT '[]',
                {components_sql}
                direction TEXT NOT NULL DEFAULT 'incoming'{unique_sql}
            )
        """)
        database.execute("""
            INSERT INTO inbox_conversations (
                id, platform, account_id, kind, recipient_id, temporary_group_id, name
            ) VALUES (1, 'qq', 'receiver', 'group', 'group-id', '', 'Synthetic')
        """)
        database.execute("""
            INSERT INTO inbox_messages (
                id, conversation_id, message_id, sender_id, sender_name, content,
                visibility, trust, mentioned, timestamp
            ) VALUES (1, 1, 'message-id', 'sender-id', 'Sender', '旧收件箱消息',
                      'group', 'unverified', 0, '2026-01-02T00:00:00+00:00')
        """)
    inbox = InboxStore(paths.database_file, clock)
    conversation = ConversationKey("qq", "receiver", "group", "group-id", "")
    before = inbox.list_messages(conversation)
    assert [message.perception.content for message in before] == ["旧收件箱消息"]
    archive = tmp_path / "old.zip"
    export_data(paths, archive, clock)
    imported = AureusPaths(tmp_path / "imported")
    import_data(imported, archive, clock)
    assert current_version(imported) is None
    original_sql = _database_snapshot(imported.database_file)
    if not has_unique_constraint:
        with pytest.raises(MigrationError, match=r"基线不匹配.*inbox_messages"):
            prepare_database(imported, clock)
        assert not imported.snapshots_dir.exists()
        return

    result = prepare_database(imported, clock)
    assert result.to_version == current_version(imported) == target_version()
    assert result.backup_path is not None
    upgraded_sql = _database_snapshot(imported.database_file)
    upgraded_sql.pop(("table", "alembic_version"))
    for key in BACKGROUND_OBJECTS:
        upgraded_sql.pop(key)
    for key in POST_BASELINE_MIGRATION_OBJECTS - original_sql.keys():
        upgraded_sql.pop(key)
    _strip_vital_signs_columns(upgraded_sql)
    _expect_curiosity_findings(original_sql)
    assert original_sql == upgraded_sql
    assert InboxStore(imported.database_file, clock).list_messages(conversation) == before


def test_fresh_database_indexes_timeline_and_reopens_without_resetting_cursor(
    tmp_path: Path,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    clock = ManualClock(NOW)
    prepare_database(paths, clock)
    timeline = TimelineDatabase(paths.database_file, clock)
    index = MemoryIndex(paths.database_file, timeline, clock)
    timeline.open()
    try:
        index.open()
        entry = timeline.append("diary_written", "木卫二有冰下海洋", ActorType.USER)
        assert index.index_more(10, lambda record: MemoryEntry("用户", record.content)) == 1
        assert [hit.record_id for hit in index.search(["冰下海洋"], (), 5)] == [entry.id]
        index.close()
        index.open()
        assert index.index_more(10, lambda record: MemoryEntry("用户", record.content)) == 0
    finally:
        index.close()
        timeline.close()


@pytest.fixture(params=[None, "0001_baseline"], ids=["unversioned", "stamped"])
def legacy_database(tmp_path: Path, request: pytest.FixtureRequest) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute(
            "INSERT INTO timeline(timestamp, actor_type, actor_id, event_type, content, visibility)"
            " VALUES ('now', 'user', 'synthetic', 'message', 'keep row', 'user_only')"
        )
    if request.param == "0001_baseline":
        stamp_baseline(paths)
    return paths


def _add_incremental_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fail_after_ddl: type[Exception] | type[KeyboardInterrupt] | None = None,
) -> None:
    config = migrations._alembic_config()
    script_location = config.get_main_option("script_location")
    assert script_location is not None
    script_dir = Path(script_location)
    test_script_dir = tmp_path / "migration_scripts"
    versions = test_script_dir / "versions"
    versions.mkdir(parents=True)
    shutil.copyfile(script_dir / "env.py", test_script_dir / "env.py")
    shutil.copyfile(script_dir / "versions" / "0001_baseline.py", versions / "0001_baseline.py")
    revision = (
        "from alembic import op\n"
        "revision = '0002_test_incremental'\n"
        "down_revision = '0001_baseline'\n"
        "def upgrade():\n"
        '    op.execute("ALTER TABLE timeline ADD COLUMN migrated_flag INTEGER DEFAULT 1")\n'
        '    op.execute("CREATE INDEX timeline_migrated_flag ON timeline (migrated_flag)")\n'
    )
    if fail_after_ddl is OperationalError:
        revision += (
            f"    op.get_bind().exec_driver_sql({SYNTHETIC_MIGRATION_SQL!r}, "
            f"({SYNTHETIC_MIGRATION_PARAMETER!r},))\n"
        )
    elif fail_after_ddl is not None:
        revision += f"    raise {fail_after_ddl.__name__}('synthetic incremental failure')\n"
    (versions / "0002_test_incremental.py").write_text(revision, encoding="utf-8")
    config.set_main_option("script_location", str(test_script_dir))
    monkeypatch.setattr(migrations, "_alembic_config", lambda: config)


def test_incremental_migration_preserves_rows(
    tmp_path: Path, legacy_database: AureusPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_version = current_version(legacy_database)
    _add_incremental_revision(tmp_path, monkeypatch)

    result = prepare_database(legacy_database, ManualClock(NOW))

    assert result.from_version == original_version
    assert result.to_version == current_version(legacy_database) == "0002_test_incremental"
    assert result.backup_path is not None
    with closing(sqlite3.connect(result.backup_path)) as backup:
        assert backup.execute("SELECT content FROM timeline").fetchall() == [("keep row",)]
    with closing(sqlite3.connect(legacy_database.database_file)) as database:
        assert database.execute("SELECT content, migrated_flag FROM timeline").fetchall() == [
            ("keep row", 1)
        ]
    assert ("index", "timeline_migrated_flag") in _database_snapshot(legacy_database.database_file)


@pytest.mark.parametrize(
    ("failure", "propagated_error"),
    [
        (OperationalError, MigrationError),
        (KeyboardInterrupt, KeyboardInterrupt),
    ],
)
def test_incremental_migration_failure_restores_original_rows_and_revision(
    tmp_path: Path,
    legacy_database: AureusPaths,
    monkeypatch: pytest.MonkeyPatch,
    failure: type[Exception] | type[KeyboardInterrupt],
    propagated_error: type[Exception] | type[KeyboardInterrupt],
) -> None:
    original_version = current_version(legacy_database)
    before = _database_snapshot(legacy_database.database_file)
    _add_incremental_revision(tmp_path, monkeypatch, fail_after_ddl=failure)

    with pytest.raises(propagated_error) as raised:
        prepare_database(legacy_database, ManualClock(NOW))

    if failure is OperationalError:
        (backup_path,) = legacy_database.snapshots_dir.glob("aureus-before-migration-*.db")
        message = str(raised.value)
        assert message == (
            f"数据库迁移失败（{original_version or '未初始化'} → "
            "0002_test_incremental，OperationalError），"
            f"已从迁移前备份恢复：{backup_path}"
        )
        assert SYNTHETIC_MIGRATION_SQL not in message
        assert SYNTHETIC_MIGRATION_PARAMETER not in message
        cause = raised.value.__cause__
        assert isinstance(cause, OperationalError)
        assert cause.statement == SYNTHETIC_MIGRATION_SQL
        assert cause.params == (SYNTHETIC_MIGRATION_PARAMETER,)
    else:
        assert str(raised.value) == "synthetic incremental failure"

    assert current_version(legacy_database) == original_version
    assert _database_snapshot(legacy_database.database_file) == before
    with closing(sqlite3.connect(legacy_database.database_file)) as database:
        assert database.execute("SELECT content FROM timeline").fetchall() == [("keep row",)]


@pytest.mark.parametrize(
    "stop_after",
    [
        "ALTER TABLE open_loops ADD COLUMN internal_only",
        "CREATE UNIQUE INDEX uq_open_loops_active",
        "UPDATE alembic_version SET version_num",
    ],
)
def test_migration_process_exit_rolls_back_sqlite_ddl_and_allows_retry(
    tmp_path: Path,
    stop_after: str,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    migrations._upgrade_database(paths.database_file, "0020_thought_todos")
    with closing(sqlite3.connect(paths.database_file)) as database, database:
        database.execute(
            "INSERT INTO people(id, kind, name, first_seen) VALUES (991, 'user', 'Synthetic', ?)",
            (NOW.isoformat(),),
        )
        database.execute(
            "INSERT INTO open_loops(title, kind, detail, target_scope, passion, source, status, "
            "created_at, due_at, last_touched_at, closed_at, intent, importance, "
            "thought_record_id) "
            "VALUES ('synthetic-thought', 'personal', '', NULL, 0.5, 'reflection', 'open', ?, "
            "NULL, ?, NULL, 'say', 3, 1)",
            (NOW.isoformat(), NOW.isoformat()),
        )
        database.execute(
            "INSERT INTO open_loops(title, kind, detail, target_scope, passion, source, status, "
            "created_at, due_at, last_touched_at, closed_at, intent, importance, "
            "thought_record_id) "
            "VALUES ('synthetic-ordinary-thought', 'personal', '', NULL, 0.7, 'reflection', "
            "'open', ?, NULL, ?, NULL, NULL, 3, NULL)",
            (NOW.isoformat(), NOW.isoformat()),
        )

    before = _database_snapshot(paths.database_file)
    exit_code = 73
    script = """
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from sqlalchemy import Engine, event
from aureus.common import AureusPaths, ManualClock
from aureus.core import migrations

home, stop_after, code = sys.argv[1:]

@event.listens_for(Engine, 'after_cursor_execute')
def exit_after_boundary(connection, cursor, statement, parameters, context, executemany):
    if statement.startswith(stop_after):
        os._exit(int(code))

migrations.prepare_database(AureusPaths(Path(home)), ManualClock(datetime(2026, 12, 1, tzinfo=UTC)))
"""
    child = subprocess.run(
        [sys.executable, "-c", script, str(paths.home), stop_after, str(exit_code)],
        check=False,
        cwd=Path(__file__).resolve().parents[2],
        timeout=60,
    )
    assert child.returncode == exit_code
    assert current_version(paths) == "0020_thought_todos"
    assert _database_snapshot(paths.database_file) == before
    (backup,) = paths.snapshots_dir.glob("aureus-before-migration-*.db")
    assert _database_snapshot(backup) == before
    backup_bytes = backup.read_bytes()
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        columns = {row[1] for row in database.execute("PRAGMA table_info(open_loops)")}
        assert "internal_only" not in columns
        assert database.execute(
            "SELECT title, intent FROM open_loops WHERE title = 'synthetic-thought'"
        ).fetchall() == [("synthetic-thought", "say")]
        assert database.execute("SELECT name FROM people WHERE id = 991").fetchall() == [
            ("Synthetic",)
        ]

    result = prepare_database(paths, ManualClock(NOW))
    assert result.to_version == current_version(paths) == target_version()
    assert backup.read_bytes() == backup_bytes
    assert result.backup_path is not None and _database_snapshot(result.backup_path) == before
    index = ("index", "uq_open_loops_active")
    assert _database_snapshot(paths.database_file)[index] == INTERNAL_THOUGHT_OBJECTS[index]
    with closing(sqlite3.connect(paths.database_file)) as database:
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert database.execute(
            "SELECT title, intent, internal_only FROM open_loops ORDER BY title"
        ).fetchall() == [("synthetic-ordinary-thought", None, 0)]
        assert database.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='memos'"
        ).fetchall() == [("memos",)]
        assert database.execute("SELECT name FROM people WHERE id = 991").fetchall() == [
            ("Synthetic",)
        ]
        assert "internal_only" in {
            row[1] for row in database.execute("PRAGMA table_info(open_loops)")
        }
        assert database.execute("SELECT version_num FROM alembic_version").fetchall() == [
            (target_version(),)
        ]


def test_prepare_database_recovers_hot_journal_before_reading_version(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    old_version = "0020_thought_todos"
    migrations._upgrade_database(paths.database_file, old_version)
    names = [(str(index).zfill(4096),) for index in range(128)]
    with closing(sqlite3.connect(paths.database_file)) as database, database:
        assert database.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        database.executemany(
            "INSERT INTO people(kind, name, first_seen) VALUES ('contact', ?, 'now')", names
        )

    script = """
import os
import sqlite3
import sys

database = sqlite3.connect(sys.argv[1])
database.execute('PRAGMA cache_size=8')
database.execute('BEGIN IMMEDIATE')
database.execute("UPDATE people SET name = 'unfinished'")
os._exit(73)
"""
    child = subprocess.run([sys.executable, "-c", script, str(paths.database_file)], timeout=60)
    assert child.returncode == 73
    with pytest.raises(MigrationError) as raised:
        current_version(paths)
    assert isinstance(raised.value.__cause__, sqlite3.Error)
    assert raised.value.__cause__.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK

    result = prepare_database(paths, ManualClock(NOW))
    assert result.from_version == old_version
    assert result.backup_path is not None
    for path, version in (
        (result.backup_path, old_version),
        (paths.database_file, target_version()),
    ):
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
            assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert database.execute("SELECT version_num FROM alembic_version").fetchall() == [
                (version,)
            ]
            assert database.execute("SELECT name FROM people ORDER BY id").fetchall() == names


def _assert_stamped_schema(
    paths: AureusPaths, before: dict[tuple[str, str], str | None], original_version: str | None
) -> None:
    actual = _database_snapshot(paths.database_file)
    if original_version is None:
        actual.pop(("table", "alembic_version"))
    assert actual == before
    assert current_version(paths) == (original_version or "0001_baseline")


@pytest.mark.parametrize("restore_failure", [PermissionError, sqlite3.OperationalError])
def test_failed_restore_reports_both_errors_and_preserves_backup(
    tmp_path: Path,
    legacy_database: AureusPaths,
    monkeypatch: pytest.MonkeyPatch,
    restore_failure: type[PermissionError] | type[sqlite3.OperationalError],
) -> None:
    original_version = current_version(legacy_database)
    before = _database_snapshot(legacy_database.database_file)
    _add_incremental_revision(tmp_path, monkeypatch, fail_after_ddl=OperationalError)
    connect = sqlite3.connect
    restore = migrations._restore_database
    failure = restore_failure("synthetic restore failure")
    restore_attempts: list[Path] = []

    def fail_restore_connection(backup_path: Path, database_path: Path) -> None:
        def connect_with_restore_failure(
            database: str | Path, *args: Any, **kwargs: Any
        ) -> sqlite3.Connection:
            if database == database_path:
                raise failure
            return connect(database, *args, **kwargs)

        restore_attempts.append(backup_path)
        with pytest.raises(DatabaseOperationBusyError), database_operation_lock(database_path):
            pytest.fail("恢复数据库时必须持有阶段锁")
        with monkeypatch.context() as restore_patch:
            restore_patch.setattr(sqlite3, "connect", connect_with_restore_failure)
            restore(backup_path, database_path)

    monkeypatch.setattr(migrations, "_restore_database", fail_restore_connection)

    with pytest.raises(MigrationError, match="恢复迁移前备份失败") as raised:
        prepare_database(legacy_database, ManualClock(NOW), max_snapshot_bytes=1)

    (backup_path,) = restore_attempts
    message = str(raised.value)
    assert str(backup_path) in message
    assert f"{original_version or '未初始化'} → 0002_test_incremental" in message
    assert "0002_test_incremental，OperationalError" in message
    assert f"恢复迁移前备份失败（{restore_failure.__name__}）" in message
    assert SYNTHETIC_MIGRATION_SQL not in message
    assert SYNTHETIC_MIGRATION_PARAMETER not in message
    assert str(failure) not in message
    assert "已从迁移前备份恢复" not in message
    assert raised.value.__cause__ is failure
    cause = failure.__context__
    assert isinstance(cause, OperationalError)
    assert cause.statement == SYNTHETIC_MIGRATION_SQL
    assert cause.params == (SYNTHETIC_MIGRATION_PARAMETER,)
    assert _database_snapshot(backup_path) == before
    with closing(connect(backup_path)) as backup:
        assert backup.execute("SELECT content FROM timeline").fetchall() == [("keep row",)]
    _assert_stamped_schema(legacy_database, before, original_version)
    with database_operation_lock(legacy_database.database_file):
        pass


def test_restore_interrupted_after_copying_wal_database_page(
    tmp_path: Path,
    legacy_database: AureusPaths,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = legacy_database.database_file
    with closing(sqlite3.connect(database_path)) as database:
        assert database.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    before = _database_snapshot(database_path)
    original_version = current_version(legacy_database)
    _add_incremental_revision(tmp_path, monkeypatch, fail_after_ddl=OperationalError)
    connect = sqlite3.connect
    restore = migrations._restore_database
    interruption = sqlite3.OperationalError("synthetic interruption during backup")
    attempts: list[tuple[Path, bytes]] = []
    progress: list[tuple[int, int, int]] = []

    def interrupt(status: int, remaining: int, total: int) -> None:
        progress.append((status, remaining, total))
        with pytest.raises(DatabaseOperationBusyError), database_operation_lock(database_path):
            pytest.fail("复制恢复页时必须持有阶段锁")
        raise interruption

    class InterruptedBackupSource(sqlite3.Connection):
        def backup(self, target: sqlite3.Connection, **_options: Any) -> None:
            assert target.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            super().backup(target, pages=1, progress=interrupt)

    def restore_with_interrupt(backup_path: Path, target_path: Path) -> None:
        attempts.append((backup_path, backup_path.read_bytes()))
        source_uri = f"{backup_path.as_uri()}?mode=ro"

        def connect_restore(database: str | Path, *args: Any, **kwargs: Any) -> sqlite3.Connection:
            if database == source_uri:
                return connect(database, *args, factory=InterruptedBackupSource, **kwargs)
            return connect(database, *args, **kwargs)

        with monkeypatch.context() as restore_patch:
            restore_patch.setattr(sqlite3, "connect", connect_restore)
            restore(backup_path, target_path)

    monkeypatch.setattr(migrations, "_restore_database", restore_with_interrupt)
    with pytest.raises(MigrationError, match="恢复迁移前备份失败") as raised:
        prepare_database(legacy_database, ManualClock(NOW))

    ((status, remaining, total),) = progress
    assert status == sqlite3.SQLITE_OK and remaining == total - 1 and remaining > 0
    ((backup_path, backup_bytes),) = attempts
    message = str(raised.value)
    assert str(backup_path) in message
    assert "已从迁移前备份恢复" not in message
    assert str(interruption) not in message
    assert raised.value.__cause__ is interruption
    assert backup_path.read_bytes() == backup_bytes
    assert _database_snapshot(backup_path) == before
    with closing(connect(backup_path)) as backup:
        assert backup.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert backup.execute("SELECT content FROM timeline").fetchall() == [("keep row",)]
    with database_operation_lock(database_path), closing(connect(database_path)) as database:
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert database.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert database.execute("SELECT content FROM timeline").fetchall() == [("keep row",)]
        _assert_stamped_schema(legacy_database, before, original_version)


def test_prepare_database_rejects_invalid_schema_without_backup_or_ddl(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        database.execute("CREATE TABLE synthetic_unknown (value TEXT)")
    before = _database_snapshot(paths.database_file)
    with pytest.raises(MigrationError, match="未知 schema"):
        prepare_database(paths, ManualClock(NOW))
    assert _database_snapshot(paths.database_file) == before
    assert not paths.snapshots_dir.exists()


@pytest.mark.parametrize("has_baseline", [False, True])
def test_prepare_database_rejects_sqlitex_table_as_unknown(
    tmp_path: Path, has_baseline: bool
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        if has_baseline:
            create_schema(database)
        database.execute("CREATE TABLE sqliteX_unknown (value TEXT)")
    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match=r"未知 schema.*sqliteX_unknown"):
        prepare_database(paths, ManualClock(NOW))
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_prepare_database_rejects_history_fts_without_external_content_view(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        database.execute("DROP VIEW memory_history_indexable")
    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match=r"缺少必需 schema.*memory_history_indexable"):
        prepare_database(paths, ManualClock(NOW))
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


@pytest.mark.parametrize(
    ("kind", "name", "original", "altered"),
    [
        ("index", "one_user", "'user'", "'USER'"),
        ("table", "people", "'user'", "'USER'"),
        ("view", "memory_history_indexable", "'mai_messages'", "'MAI_MESSAGES'"),
    ],
)
def test_baseline_requires_exact_sql_literals(
    tmp_path: Path, kind: str, name: str, original: str, altered: str
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as database, database:
        create_schema(database)
        sql = CANONICAL_OBJECTS[kind, name]
        assert sql is not None and original in sql
        database.execute("PRAGMA writable_schema=ON")
        database.execute(
            "UPDATE sqlite_master SET sql = ? WHERE type = ? AND name = ?",
            (sql.replace(original, altered), kind, name),
        )
        database.execute("PRAGMA writable_schema=OFF")
    with pytest.raises(MigrationError, match=rf"基线不匹配.*{name}"):
        prepare_database(paths, ManualClock(NOW))
    assert not paths.snapshots_dir.exists()


def test_normalize_sql_preserves_escaped_and_whitespace_sensitive_literals() -> None:
    formatted = " SELECT  ( 'A''B (  c, d)' )  ; "
    assert _normalize_sql(formatted) == _normalize_sql("select('A''B (  c, d)')")
    assert _normalize_sql(formatted) != _normalize_sql("select('A''B ( c,d)')")
    assert _normalize_sql(formatted) != _normalize_sql("select('a''b (  c, d)')")


def test_prepare_database_restores_backup_after_upgrade_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    before: dict[tuple[str, str], str | None] = {}
    original = migrations.command.upgrade

    def fail_after_partial_upgrade(config: Config, revision: str) -> None:
        connection = config.attributes["connection"]
        connection.exec_driver_sql("CREATE TABLE partial_upgrade (id INTEGER)")
        raise RuntimeError("synthetic upgrade failure")

    monkeypatch.setattr(migrations.command, "upgrade", fail_after_partial_upgrade)
    with pytest.raises(MigrationError, match="已从迁移前备份恢复"):
        prepare_database(paths, ManualClock(NOW))
    assert _database_snapshot(paths.database_file) == before
    monkeypatch.setattr(migrations.command, "upgrade", original)


@pytest.mark.parametrize(
    ("layout_name", "create_sql", "added_columns"), MEMORY_EDITS_HISTORICAL_LAYOUTS
)
def test_stamp_baseline_accepts_historical_memory_edits_layouts(
    tmp_path: Path,
    layout_name: str,
    create_sql: str,
    added_columns: tuple[str, ...],
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        expected_row = _replace_memory_edits_with_historical_layout(
            connection,
            create_sql=create_sql,
            added_columns=added_columns,
        )
        connection.execute(
            "INSERT INTO timeline(timestamp, actor_type, actor_id, event_type, content, visibility)"
            " VALUES ('now', 'user', 'synthetic', 'message', 'preserve me', 'user_only')"
        )
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT content FROM timeline").fetchone() == ("preserve me",)
        columns = [row[1] for row in connection.execute("PRAGMA table_info(memory_edits)")]
        actual_row = dict(
            zip(
                columns,
                connection.execute(
                    "SELECT " + ", ".join(columns) + " FROM memory_edits"
                ).fetchone(),
                strict=True,
            )
        )
        assert actual_row == expected_row, layout_name

    invalid_paths = AureusPaths(tmp_path / "invalid")
    with closing(_database(invalid_paths)) as connection, connection:
        create_schema(connection)
        connection.execute("CREATE TABLE unknown_schema (id INTEGER)")
    with pytest.raises(MigrationError, match="未知 schema"):
        stamp_baseline(invalid_paths)
    assert current_version(invalid_paths) is None


def test_stamp_baseline_rejects_unseen_memory_edits_column_order(
    tmp_path: Path,
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_memory_edits_with_historical_layout(
            connection,
            create_sql=MEMORY_EDITS_ORIGINAL_DDL,
            added_columns=("is_bundle_removed", "is_removed"),
        )

    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match=r"基线不匹配.*memory_edits"):
        prepare_database(paths, ManualClock(NOW))
    assert paths.database_file.read_bytes() == before
    assert current_version(paths) is None
    assert not paths.snapshots_dir.exists()


@pytest.mark.parametrize(
    ("layout_name", "create_sql", "added_columns"), MEMORY_EDITS_HISTORICAL_LAYOUTS
)
def test_open_core_upgrades_historical_memory_edits_without_losing_row(
    tmp_path: Path,
    layout_name: str,
    create_sql: str,
    added_columns: tuple[str, ...],
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(
        "[facts]\nname='synthetic'\nbirthday='2000-01-01'\n"
        "[user]\nname='synthetic-user'\n[persona]\nimmutable='synthetic'\n",
        encoding="utf-8",
    )
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        expected_row = _replace_memory_edits_with_historical_layout(
            connection,
            create_sql=create_sql,
            added_columns=added_columns,
        )

    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.memory is not None, layout_name
        with closing(sqlite3.connect(paths.database_file)) as connection:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(memory_edits)")]
            values = connection.execute(
                "SELECT " + ", ".join(columns) + " FROM memory_edits"
            ).fetchone()
            actual_row = dict(zip(columns, values, strict=True))
        if expected_row.get("is_removed"):
            expected_row.update(is_enabled=0, is_removed=0)
        assert all(actual_row[name] == value for name, value in expected_row.items()), layout_name
        assert all(
            actual_row[name] == 0
            for name in ("is_removed", "revision", "is_bundle_removed")
            if name not in expected_row
        ), layout_name
    assert current_version(paths) == target_version()


def _legacy_definition(key: tuple[str, str]) -> str:
    return _LEGACY_TABLE_DEFINITIONS[key][0]


def _write_synthetic_home(paths: AureusPaths, *, qq: bool = False) -> None:
    paths.ensure_directories()
    paths.identity_file.write_text(
        "[facts]\nname='synthetic'\nbirthday='2000-01-01'\n"
        "[user]\nname='synthetic-user'\n[persona]\nimmutable='synthetic'\n",
        encoding="utf-8",
    )
    if qq:
        paths.runtime_config_file.write_text(
            '[qq]\nenabled = true\nendpoint = "ws://127.0.0.1:9"\naccount_id = "123456"\n',
            encoding="utf-8",
        )


def _replace_emoji_assets(connection: sqlite3.Connection, create_sql: str) -> None:
    connection.execute("DROP TABLE emoji_assets")
    connection.execute(create_sql)
    trigger = CANONICAL_OBJECTS[("trigger", "emoji_registration_update")]
    assert trigger is not None
    connection.execute(trigger)
    connection.execute(
        """INSERT INTO emoji_assets
           (digest, description, tags, is_registered, is_banned, collection_count, use_count)
           VALUES ('synthetic-digest', '旧表情', '["猫"]', 1, 0, 2, 3)"""
    )


def _replace_memory_history(
    connection: sqlite3.Connection, *, create_sql: str | None = None
) -> None:
    connection.execute("DROP VIEW IF EXISTS memory_history_indexable")
    connection.execute("DROP TRIGGER IF EXISTS memory_history_insert")
    connection.execute("DROP TRIGGER IF EXISTS memory_history_update")
    connection.execute("DROP TABLE IF EXISTS memory_history_fts")
    connection.execute("DROP TABLE IF EXISTS memory_history")
    connection.execute(create_sql or _legacy_definition(("table", "memory_history")))
    connection.execute(
        "CREATE INDEX memory_history_person_time ON memory_history(person_key, recorded_at)"
    )
    connection.execute(_legacy_definition(("table", "memory_history_fts")))
    for name in ("memory_history_insert", "memory_history_update"):
        connection.execute(_legacy_definition(("trigger", name)))
    connection.execute(
        """INSERT INTO memory_history
           (id, source_key, content, actor_label, status, evidence)
           VALUES (1, '["a", "b", "c"]', '旧记忆', '合成', 'active', '[]')"""
    )


def _replace_people_history(
    connection: sqlite3.Connection, *, create_sql: str | None = None
) -> None:
    connection.execute("DROP TABLE people_history")
    connection.execute(create_sql or _legacy_definition(("table", "people_history")))
    connection.execute("CREATE INDEX people_history_subject ON people_history(person_id)")
    connection.execute("CREATE INDEX people_history_other ON people_history(other_person_id)")
    connection.execute(
        """INSERT INTO people_history (id, instance, kind, source_key, record)
           VALUES (1, 'synthetic', 'person_profile_snapshots', 'source', '{}')"""
    )


def _replace_memory_index(connection: sqlite3.Connection, *, with_person_key: bool) -> None:
    connection.execute("DROP TABLE memory_index")
    connection.execute("DROP TABLE memory_index_state")
    fts_sql = (
        CANONICAL_OBJECTS[("table", "memory_index")]
        if with_person_key
        else _legacy_definition(("table", "memory_index"))
    )
    assert fts_sql is not None
    connection.execute(fts_sql)
    connection.execute(_legacy_definition(("table", "memory_index_state")))
    if with_person_key:
        connection.execute(
            """INSERT INTO memory_index
               (content, actor_label, record_id, recorded_at, visibility, person_key)
               VALUES ('旧索引', '合成', 1, '2026-01-01T00:00:00+00:00', 'user_only', 'person')"""
        )
    else:
        connection.execute(
            """INSERT INTO memory_index
               (content, actor_label, record_id, recorded_at, visibility)
               VALUES ('旧索引', '合成', 1, '2026-01-01T00:00:00+00:00', 'user_only')"""
        )
    connection.execute("INSERT INTO memory_index_state (id, indexed_through) VALUES (1, 0)")


def _replace_inbox_messages(connection: sqlite3.Connection, create_sql: str) -> None:
    connection.execute("DROP TABLE inbox_messages")
    connection.execute("DROP TABLE inbox_conversations")
    has_is_read = "is_read" in create_sql
    conversations_sql = (
        _legacy_definition(("table", "inbox_conversations"))
        if has_is_read
        else CANONICAL_OBJECTS[("table", "inbox_conversations")]
    )
    assert conversations_sql is not None
    connection.execute(conversations_sql)
    connection.execute(create_sql)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(inbox_messages)")}
    if has_is_read:
        connection.execute(_legacy_definition(("index", "inbox_messages_unread")))
    connection.execute(
        """INSERT INTO inbox_conversations
           (id, platform, account_id, kind, recipient_id, temporary_group_id, name)
           VALUES (1, 'qq', 'receiver', 'group', 'group-id', '', '合成会话')"""
    )
    values = {
        "id": 1,
        "conversation_id": 1,
        "message_id": "message-id",
        "sender_id": "sender-id",
        "sender_name": "发送者",
        "content": "旧收件箱消息",
        "visibility": "group",
        "trust": "unverified",
        "mentioned": 0,
        "timestamp": "2026-01-02T00:00:00+00:00",
        "is_read": 0,
    }
    inserted = [name for name in values if name in columns]
    connection.execute(
        f"INSERT INTO inbox_messages ({', '.join(inserted)}) "
        f"VALUES ({', '.join('?' for _ in inserted)})",
        [values[name] for name in inserted],
    )


LEGACY_EMOJI_ASSETS_DDLS = _LEGACY_TABLE_DEFINITIONS[("table", "emoji_assets")]
LEGACY_INBOX_MESSAGE_DDLS = _LEGACY_TABLE_DEFINITIONS[("table", "inbox_messages")]
LEGACY_INBOX_MESSAGE_IDS = (
    "db978918 is_read",
    "4e9928f1 is_read and attachments",
    "2481b69c attachments without direction",
    "b1f5eb58 direction",
    "e521238d components",
    "9fdbd8b7 received_at",
    "b1f5eb58 then later ALTERs",
    "e521238d then later ALTERs",
)


@pytest.mark.parametrize(
    "create_sql",
    LEGACY_EMOJI_ASSETS_DDLS,
    ids=("4d537b41 original", "aa7db23c emotion and content tags"),
)
def test_stamp_baseline_accepts_historical_emoji_assets(tmp_path: Path, create_sql: str) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_emoji_assets(connection, create_sql)
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT description, tags FROM emoji_assets").fetchone() == (
            "旧表情",
            '["猫"]',
        )


def test_stamp_baseline_accepts_historical_memory_history_shape(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_memory_history(connection)
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT content FROM memory_history").fetchone() == ("旧记忆",)


def test_stamp_baseline_accepts_historical_people_history_shape(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_people_history(connection)
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT record FROM people_history").fetchone() == ("{}",)


@pytest.mark.parametrize("with_person_key", [False, True], ids=("2eece004", "d8f97983"))
def test_stamp_baseline_accepts_historical_memory_index_shapes(
    tmp_path: Path, with_person_key: bool
) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_memory_index(connection, with_person_key=with_person_key)
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT count(*) FROM memory_index").fetchone() == (1,)


@pytest.mark.parametrize("create_sql", LEGACY_INBOX_MESSAGE_DDLS, ids=LEGACY_INBOX_MESSAGE_IDS)
def test_stamp_baseline_accepts_historical_inbox_shapes(tmp_path: Path, create_sql: str) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_inbox_messages(connection, create_sql)
    stamp_baseline(paths)
    assert current_version(paths) == "0001_baseline"
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT content FROM inbox_messages").fetchone() == (
            "旧收件箱消息",
        )


@pytest.mark.parametrize(
    "create_sql",
    LEGACY_EMOJI_ASSETS_DDLS,
    ids=("4d537b41 original", "aa7db23c emotion and content tags"),
)
def test_open_core_repairs_historical_emoji_assets(tmp_path: Path, create_sql: str) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths)
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_emoji_assets(connection, create_sql)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.emoji_store is not None
    with closing(sqlite3.connect(paths.database_file)) as connection:
        row = connection.execute(
            "SELECT tags, emotion_tags, content_tags, media_type FROM emoji_assets"
        ).fetchone()
    expected_content = '["猫"]' if "content_tags" not in create_sql else "[]"
    assert row == ('["猫"]', "[]", expected_content, None)


def test_open_core_repairs_historical_memory_history_shape(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths)
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_memory_history(connection)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.memory is not None
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute("SELECT content, received_at FROM memory_history").fetchone() == (
            "旧记忆",
            None,
        )
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'view' AND name = 'memory_history_indexable'"
        ).fetchone() == (1,)
        fts_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'memory_history_fts'"
        ).fetchone()[0]
        assert "memory_history_indexable" in fts_sql


def test_open_core_repairs_historical_people_history_shape(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths)
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_people_history(connection)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.people is not None
    with closing(sqlite3.connect(paths.database_file)) as connection:
        assert connection.execute(
            "SELECT record, bundle_disabled FROM people_history"
        ).fetchone() == ("{}", 0)


@pytest.mark.parametrize("with_person_key", [False, True], ids=("2eece004", "d8f97983"))
def test_open_core_repairs_historical_memory_index_shapes(
    tmp_path: Path, with_person_key: bool
) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths)
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_memory_index(connection, with_person_key=with_person_key)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.memory is not None
    with closing(sqlite3.connect(paths.database_file)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(memory_index)")}
        assert "person_key" in columns
        assert connection.execute(
            "SELECT indexed_through, stable_rowid FROM memory_index_state"
        ).fetchone() == (0, 1)
        assert connection.execute("SELECT count(*) FROM memory_index").fetchone() == (
            1 if with_person_key else 0,
        )


@pytest.mark.parametrize("create_sql", LEGACY_INBOX_MESSAGE_DDLS, ids=LEGACY_INBOX_MESSAGE_IDS)
def test_open_core_repairs_historical_inbox_shapes(tmp_path: Path, create_sql: str) -> None:
    paths = AureusPaths(tmp_path / "home")
    _write_synthetic_home(paths, qq=True)
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        _replace_inbox_messages(connection, create_sql)
    with open_core(paths, fake_organs=True, clock=ManualClock(NOW), to_console=False) as core:
        assert core.inbox_store is not None
    with closing(sqlite3.connect(paths.database_file)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(inbox_messages)")}
        assert "direction" in columns and "is_read" not in columns
        assert connection.execute(
            "SELECT content, direction, attachments, components, received_at, image_notes,"
            " visibility FROM inbox_messages"
        ).fetchone() == ("旧收件箱消息", "incoming", "[]", "[]", None, "{}", "group")
        conversation_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(inbox_conversations)")
        }
        assert {"first_read_id", "last_read_id"} <= conversation_columns
        indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
                " AND tbl_name = 'inbox_messages'"
            )
        }
        assert "inbox_messages_unread" not in indexes
        assert {
            "inbox_messages_by_conversation",
            "inbox_messages_conversation_visibility",
            "inbox_messages_mentioned",
            "inbox_messages_visible_incoming",
        } <= indexes


@pytest.mark.parametrize(
    "mutate",
    (
        lambda connection: _replace_emoji_assets(
            connection,
            """CREATE TABLE emoji_assets (
                digest TEXT PRIMARY KEY, tags TEXT NOT NULL, description TEXT NOT NULL,
                is_registered INTEGER NOT NULL, is_banned INTEGER NOT NULL,
                collection_count INTEGER NOT NULL, use_count INTEGER NOT NULL,
                first_collected_at REAL, last_used_at REAL
            )""",
        ),
        lambda connection: _replace_memory_history(
            connection,
            create_sql="""CREATE TABLE memory_history (
                id INTEGER PRIMARY KEY, source_key TEXT NOT NULL UNIQUE,
                content TEXT NOT NULL, actor_label TEXT NOT NULL, person_key TEXT,
                recorded_at REAL, time_precision TEXT,
                status TEXT NOT NULL DEFAULT '', valid_from REAL, valid_to REAL,
                evidence TEXT NOT NULL
            )""",
        ),
        lambda connection: _replace_people_history(
            connection,
            create_sql="""CREATE TABLE people_history (
                id INTEGER PRIMARY KEY, instance TEXT NOT NULL, kind TEXT NOT NULL,
                source_key TEXT NOT NULL, record TEXT NOT NULL, pending_reason TEXT,
                person_id INTEGER REFERENCES people(id),
                other_person_id INTEGER REFERENCES people(id),
                UNIQUE (instance, kind, source_key)
            )""",
        ),
        lambda connection: (
            connection.execute("DROP TABLE memory_history_fts"),
            connection.execute(
                """CREATE VIRTUAL TABLE memory_history_fts USING fts5(
                    content, content = 'memory_history_wrong',
                    content_rowid = 'id', tokenize = 'trigram'
                )"""
            ),
        ),
        lambda connection: (
            connection.execute("DROP TABLE memory_index"),
            connection.execute("DROP TABLE memory_index_state"),
            connection.execute(
                """CREATE VIRTUAL TABLE memory_index USING fts5(
                    content, actor_label UNINDEXED, record_id UNINDEXED,
                    recorded_at UNINDEXED, visibility UNINDEXED, language UNINDEXED,
                    tokenize = 'trigram'
                )"""
            ),
            connection.execute(
                "CREATE TABLE memory_index_state"
                " (id INTEGER PRIMARY KEY CHECK (id = 1),"
                " indexed_through INTEGER NOT NULL)"
            ),
        ),
        lambda connection: _replace_inbox_messages(
            connection,
            """CREATE TABLE inbox_messages (
                id INTEGER PRIMARY KEY,
                conversation_id INTEGER NOT NULL REFERENCES inbox_conversations(id),
                message_id TEXT NOT NULL, sender_id TEXT NOT NULL, sender_name TEXT NOT NULL,
                content TEXT NOT NULL, visibility TEXT NOT NULL, trust TEXT NOT NULL,
                mentioned INTEGER NOT NULL, quoted_message_id TEXT, source_timestamp INTEGER,
                source_message_id TEXT, timestamp TEXT NOT NULL,
                attachments TEXT NOT NULL DEFAULT '[]',
                direction TEXT NOT NULL DEFAULT 'incoming'
            )""",
        ),
    ),
    ids=(
        "emoji reversed columns",
        "memory_history changed status",
        "people_history reordered columns",
        "memory_history_fts wrong content",
        "memory_index extra column",
        "inbox missing unique",
    ),
)
def test_prepare_database_rejects_unseen_legacy_store_shapes(tmp_path: Path, mutate: Any) -> None:
    paths = AureusPaths(tmp_path / "home")
    with closing(_database(paths)) as connection, connection:
        create_schema(connection)
        mutate(connection)
    before = paths.database_file.read_bytes()
    with pytest.raises(MigrationError, match="基线不匹配"):
        prepare_database(paths, ManualClock(NOW))
    assert paths.database_file.read_bytes() == before
    assert not paths.snapshots_dir.exists()


def test_canonical_baseline_accepts_missing_known_optional_schema(tmp_path: Path) -> None:
    database = tmp_path / "optional.db"
    with closing(sqlite3.connect(database)) as connection:
        create_schema(connection)
        for object_type, name in sorted(OPTIONAL):
            command = (
                "DROP INDEX IF EXISTS"
                if object_type == "index"
                else f"DROP {object_type.upper()} IF EXISTS"
            )
            connection.execute(f'{command} "{name}"')
        validate_schema(connection)


@pytest.mark.parametrize(
    ("extra_object", "missing_object"),
    [(True, False), (False, True)],
)
def test_canonical_baseline_rejects_unknown_or_incomplete_schema(
    tmp_path: Path, extra_object: bool, missing_object: bool
) -> None:
    database = tmp_path / f"invalid-{extra_object}-{missing_object}.db"
    with closing(sqlite3.connect(database)) as connection:
        create_schema(connection)
        if extra_object:
            connection.execute("CREATE TABLE synthetic_unknown (value TEXT)")
        if missing_object:
            connection.execute("DROP TABLE timeline")
        with pytest.raises(ValueError, match=r"未知|缺少"):
            validate_schema(connection)


def _track_connections(monkeypatch: pytest.MonkeyPatch) -> list[sqlite3.Connection]:
    original_connect = sqlite3.connect
    connections: list[sqlite3.Connection] = []

    def connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = original_connect(database, *args, **kwargs)
        connections.append(connection)
        if isinstance(database, str) and "mode=ro" in database:
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                connection.execute("CREATE TABLE should_not_exist (value TEXT)")
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect)
    return connections


def _expect_qq_sender_columns(schema: dict[tuple[str, str], str | None]) -> None:
    key = ("table", "inbox_messages")
    definition = schema[key]
    assert definition is not None
    anchor = ",\n    UNIQUE (conversation_id, message_id)"
    assert anchor in definition
    schema[key] = definition.replace(
        anchor, ", sender_group_title TEXT, sender_group_level TEXT, sender_nickname TEXT" + anchor
    )


def _expect_curiosity_findings(schema: dict[tuple[str, str], str | None]) -> None:
    schema[("table", "findings")] = CURIOSITY_FINDINGS_TABLE
    schema[("trigger", "no_rewrite_findings")] = CURIOSITY_FINDINGS_TRIGGER


def _strip_vital_signs_columns(schema: dict[tuple[str, str], str | None]) -> None:
    """在基线对比中只排除已单独测试的 0012 新列。"""
    key = ("table", "body_samples")
    sql = schema[key]
    assert sql is not None
    for column in VITAL_SIGNS_COLUMNS:
        assert f", {column} REAL" in sql
        sql = sql.replace(f", {column} REAL", "")
    schema[key] = sql


def _database_snapshot(database: Path) -> dict[tuple[str, str], str | None]:
    with closing(sqlite3.connect(database)) as connection:
        return {
            (row[0], row[1]): row[2]
            for row in connection.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            )
        }


def _assert_closed(connections: list[sqlite3.Connection]) -> None:
    for connection in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")


def _online_revision_config(tmp_path: Path) -> Config:
    revision_dir = _revision_directory(tmp_path)
    script_dir = revision_dir / "migrations"
    source_env = Path(__file__).resolve().parents[2] / "migrations" / "env.py"
    (script_dir / "env.py").write_text(source_env.read_text(encoding="utf-8"), encoding="utf-8")
    versions = script_dir / "versions"
    with (versions / "0001_baseline.py").open("a", encoding="utf-8") as revision:
        revision.write(
            "\nfrom alembic import op\n"
            "def upgrade():\n"
            "    assert op.get_bind().exec_driver_sql('PRAGMA foreign_keys').scalar() == 1\n"
            "    assert op.get_bind().exec_driver_sql('PRAGMA busy_timeout').scalar() == 1000\n"
            "    op.execute('CREATE TABLE synthetic (value TEXT NOT NULL)')\n"
            "    op.execute(\"INSERT INTO synthetic VALUES ('preserved')\")\n"
        )
    with (versions / "0002_incremental.py").open("a", encoding="utf-8") as revision:
        revision.write(
            "\nfrom alembic import op\n"
            "def upgrade():\n"
            "    op.execute(\"INSERT INTO synthetic VALUES ('incremental')\")\n"
        )
    config = Config()
    config.set_main_option("script_location", str(script_dir))
    return config


def _revision_directory(tmp_path: Path) -> Path:
    migration_dir = tmp_path / "migrations"
    versions_dir = migration_dir / "versions"
    versions_dir.mkdir(parents=True)
    (tmp_path / "alembic.ini").write_text(
        f"[alembic]\nscript_location = {migration_dir.as_posix()}\npath_separator = os\n",
        encoding="utf-8",
    )
    (versions_dir / "0001_baseline.py").write_text(
        "revision = 'baseline'\ndown_revision = None\nbranch_labels = None\ndepends_on = None\n",
        encoding="utf-8",
    )
    (versions_dir / "0002_incremental.py").write_text(
        "\n".join(
            (
                "revision = 'incremental'",
                "down_revision = 'baseline'",
                "branch_labels = None",
                "depends_on = None",
                "",
            )
        ),
        encoding="utf-8",
    )
    return migration_dir.parent


def test_qzone_migration_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, "0007_session_prompts_notes")
    with closing(_database(paths)) as connection, connection:
        connection.execute(
            "INSERT INTO session_settings(scope_key, updated_at) VALUES ('keep', '')"
        )
    command.upgrade(config, "0008_qzone_and_qq_like")
    with closing(_database(paths)) as connection:
        assert connection.execute("SELECT 1 FROM qzone_feeds").fetchall() == []
        assert connection.execute("SELECT 1 FROM qq_like_ledger").fetchall() == []
        assert connection.execute("SELECT 1 FROM qzone_action_ledger").fetchall() == []
    command.downgrade(config, "0007_session_prompts_notes")
    with closing(_database(paths)) as connection:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert not {"qq_like_ledger", "qzone_feeds", "qzone_action_ledger"} & names
        assert connection.execute("SELECT scope_key FROM session_settings").fetchone() == ("keep",)


def test_vital_signs_migration_keeps_older_body_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, "0011_session_learning_switch")
    with closing(_database(paths)) as connection, connection:
        connection.execute(
            "INSERT INTO body_samples (timestamp, energy_tier, fatigue_level, "
            "night, focus, inbox_count)"
            " VALUES (?, '正常', 0.5, 1, '合成记录', 2)",
            (NOW.isoformat(),),
        )
    command.upgrade(config, "0012_body_vital_signs")
    with closing(_database(paths)) as connection:
        assert connection.execute(
            "SELECT fatigue_level, night, focus, inbox_count, social_battery, circadian_vitality,"
            " global_boredom FROM body_samples"
        ).fetchone() == (0.5, 1, "合成记录", 2, None, None, None)


def test_memory_exclusions_upgrade_without_losing_old_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, "0028_owner_grants")
    with closing(_database(paths)) as conn, conn:
        conn.executemany(
            "INSERT INTO memory_edits(kind,entry_id,edited_content,is_removed) VALUES (?,9,?,1)",
            [(kind, kind + " synthetic edit") for kind in ("summary", "summary_delta", "live")],
        )
    command.upgrade(config, "0029_memory_exclusions")
    with closing(_database(paths)) as conn:
        assert conn.execute("SELECT count(*) FROM memory_exclusions").fetchone() == (0,)
        assert conn.execute(
            "SELECT edited_content,is_enabled,is_removed FROM memory_edits ORDER BY kind"
        ).fetchall() == [
            (kind + " synthetic edit", 0, 0) for kind in ("live", "summary", "summary_delta")
        ]


def test_feedback_response_upgrade_preserves_unlinked_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    previous = "0030_qq_moderation"
    command.upgrade(config, previous)
    with closing(_database(paths)) as db, db:
        db.execute(
            "INSERT INTO feedback_records(category, outcome, expected_at, outcome_at, source_id)"
            " VALUES ('proactive_contact', 'success', ?, ?, 77)",
            (NOW.isoformat(), NOW.isoformat()),
        )
    command.upgrade(config, "0031_feedback_responses")
    with closing(_database(paths)) as db, db:
        assert db.execute("SELECT count(*) FROM feedback_responses").fetchone() == (0,)
        assert db.execute("SELECT source_id, outcome FROM feedback_records").fetchall() == [
            (77, "success")
        ]
        db.execute("INSERT INTO feedback_responses VALUES (77, 8, 1, NULL)")
    with pytest.raises(ValueError, match="cannot be discarded"):
        command.downgrade(config, previous)


def test_migration_0032_creates_memos_and_clears_legacy_thought_todos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, "0031_feedback_responses")
    with closing(_database(paths)) as db, db:
        db.execute(
            "INSERT INTO open_loops(id, title, kind, detail, target_scope, passion, source, "
            "status, created_at, due_at, last_touched_at, closed_at, intent, importance, "
            "thought_record_id, internal_only) "
            "VALUES (1, 'ordinary-curiosity', 'curiosity', '', NULL, 0.7, 'exploration', "
            "'open', ?, NULL, ?, NULL, NULL, 3, NULL, 0)",
            (NOW.isoformat(), NOW.isoformat()),
        )
        db.execute(
            "INSERT INTO open_loops(id, title, kind, detail, target_scope, passion, source, "
            "status, created_at, due_at, last_touched_at, closed_at, intent, importance, "
            "thought_record_id, internal_only) "
            "VALUES (2, 'legacy-todo', 'share', 'old monologue', NULL, 0.7, 'reflection', "
            "'open', ?, NULL, ?, NULL, 'say', 4, 1, 0)",
            (NOW.isoformat(), NOW.isoformat()),
        )
        db.execute(
            "INSERT INTO findings(interest_id, text, page_title, page_url, created_at, "
            "open_loop_id) VALUES (NULL, 'finding', 'page', 'https://example.com', ?, 1)",
            (NOW.isoformat(),),
        )
    command.upgrade(config, "0032_memos")
    with closing(_database(paths)) as db:
        assert db.execute("SELECT title FROM open_loops").fetchall() == [("ordinary-curiosity",)]
        assert db.execute("SELECT open_loop_id FROM findings").fetchall() == [(1,)]
        assert db.execute("SELECT COUNT(*) FROM memos").fetchone() == (0,)
    command.downgrade(config, "0031_feedback_responses")
    command.upgrade(config, "0032_memos")
    with closing(_database(paths)) as db, db:
        db.execute(
            "INSERT INTO memos(content, created_at, updated_at) VALUES ('keep memo', ?, ?)",
            (NOW.isoformat(), NOW.isoformat()),
        )
    with pytest.raises(ValueError, match="备忘录"):
        command.downgrade(config, "0031_feedback_responses")


def test_memo_revision_upgrade_preserves_existing_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    previous = "0032_memos"
    command.upgrade(config, previous)
    timestamps = (NOW.isoformat(), NOW.replace(hour=1).isoformat())
    with closing(_database(paths)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        assert [row[1] for row in db.execute("PRAGMA table_info(memos)")] == [
            "id",
            "content",
            "created_at",
            "updated_at",
        ]
        db.executemany(
            "INSERT INTO memos(id,content,created_at,updated_at) VALUES (?, 'synthetic', ?, ?)",
            [(1, *timestamps), (9, *timestamps)],
        )
        db.execute("DELETE FROM memos WHERE id=9")
        db.execute(
            "INSERT INTO open_loops(id, title, kind, detail, passion, source, status, "
            "created_at, last_touched_at) "
            "VALUES (7, 'thought', 'curiosity', '', .7, 'exploration', 'open', ?, ?)",
            timestamps,
        )
        db.execute(
            "INSERT INTO findings(text, page_title, page_url, created_at, open_loop_id) "
            "VALUES ('finding', 'page', 'https://example.com', ?, 7)",
            (timestamps[0],),
        )
    clock = ManualClock(NOW)
    assert prepare_database(paths, clock).from_version == previous
    assert prepare_database(paths, clock).backup_path is None
    assert current_version(paths) == target_version()
    fresh = AureusPaths(tmp_path / "fresh")
    assert prepare_database(fresh, clock).fresh
    for key in (("table", "memos"), ("index", "idx_memos_updated")):
        sql = _database_snapshot(paths.database_file)[key]
        assert sql == _database_snapshot(fresh.database_file)[key]
        assert _normalize_sql(sql) == _normalize_sql(POST_BASELINE_OBJECTS[key])
    with closing(_database(paths)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("SELECT * FROM memos").fetchall() == [(1, "synthetic", *timestamps, 1)]
        assert db.execute("SELECT open_loop_id FROM findings").fetchall() == [(7,)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute(
            "INSERT INTO memos(content,created_at,updated_at) VALUES ('new',?,?) "
            "RETURNING id,revision",
            timestamps,
        ).fetchone() == (10, 1)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE memos SET revision=0")
        db.execute("UPDATE memos SET revision=2 WHERE id=1")
    with pytest.raises(ValueError, match="版本号"):
        command.downgrade(config, previous)
    with closing(_database(paths)) as db, db:
        assert db.execute("SELECT revision FROM memos WHERE id=1").fetchone() == (2,)
        db.execute("DELETE FROM memos")
    command.downgrade(config, previous)
    command.upgrade(config, "head")


def test_memo_revision_upgrade_rejects_incompatible_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "home")
    paths.data_dir.mkdir(parents=True)
    monkeypatch.setenv("AUREUS_DB_PATH", str(paths.database_file))
    config = migrations._alembic_config()
    command.upgrade(config, "0032_memos")
    with closing(_database(paths)) as db, db:
        db.execute("ALTER TABLE memos ADD COLUMN revision TEXT")
    with pytest.raises(ValueError, match="definition for memos"):
        command.upgrade(config, "head")
    assert current_version(paths) == "0032_memos"


@pytest.mark.parametrize("versioned", [False, True])
def test_import_unversioned_baseline_with_existing_memos(tmp_path: Path, versioned: bool) -> None:
    from aureus.core.memos_schema import MEMOS_TABLE, VERSIONED_MEMOS_TABLE

    paths = AureusPaths(tmp_path / "import")
    with closing(_database(paths)) as db, db:
        create_schema(db)
        db.execute(VERSIONED_MEMOS_TABLE if versioned else MEMOS_TABLE)
        db.execute(
            "INSERT INTO memos(content,created_at,updated_at) VALUES ('kept',?,?)",
            (NOW.isoformat(), NOW.isoformat()),
        )
        if versioned:
            db.execute("UPDATE memos SET revision=7")
    assert prepare_database(paths, ManualClock(NOW)).from_version is None
    with closing(_database(paths)) as db:
        assert db.execute("SELECT content,revision FROM memos").fetchall() == [
            ("kept", 7 if versioned else 1)
        ]
