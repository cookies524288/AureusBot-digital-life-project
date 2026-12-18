"""Verify a release wheel with its own interpreter: python -I scripts/check_installed.py ENV."""

import argparse
import sqlite3
import sys
import sysconfig
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import aureus
from aureus.common import AureusPaths, ManualClock
from aureus.common.inbox_message_schema import HEARD_OBJECTS, VISIBLE_INCOMING_INDEX
from aureus.core import migrations

PREVIOUS = "0023_jargon_support"
MESSAGE = ("synthetic-message", "installed wheel migration")


def check_imports(environment: Path) -> None:
    """Reject an editable install or a different Python environment."""
    environment = environment.resolve()
    site = Path(sysconfig.get_path("purelib")).resolve()
    if Path(sys.prefix).resolve() != environment or not site.is_relative_to(environment):
        raise RuntimeError(f"Expected Python environment {environment}, got {sys.prefix}")
    package = site / "aureus"
    for module, expected in (
        (aureus, package / "__init__.py"),
        (migrations, package / "core" / "migrations.py"),
    ):
        if not module.__file__ or Path(module.__file__).resolve() != expected:
            raise RuntimeError(f"Imported {module.__name__} outside the wheel: {module.__file__}")
    print(f"Installed package: {package}")


def _check_database(paths: AureusPaths, version: str, *, populated: bool) -> None:
    actual = migrations.current_version(paths)
    if actual != version:
        raise RuntimeError(f"{paths.home.name} version: expected {version}, got {actual}")
    with closing(sqlite3.connect(f"{paths.database_file.as_uri()}?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError(f"SQLite integrity check failed for {paths.home.name}")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise RuntimeError(f"Foreign key violation in {paths.home.name}")
        index = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?", (VISIBLE_INCOMING_INDEX,)
        ).fetchone()
        if (index is not None) != (version != PREVIOUS):
            raise RuntimeError(f"Unexpected {VISIBLE_INCOMING_INDEX} state in {paths.home.name}")
        nickname = db.execute(
            "SELECT type, [notnull], dflt_value FROM pragma_table_info('inbox_messages') "
            "WHERE name='sender_nickname'"
        ).fetchone()
        expected_nickname = None if version == PREVIOUS else ("TEXT", 0, None)
        if nickname != expected_nickname:
            raise RuntimeError(f"Unexpected sender_nickname column in {paths.home.name}")
        for (kind, name), expected in HEARD_OBJECTS.items():
            definition = db.execute(
                "SELECT sql FROM sqlite_master WHERE type=? AND name=?", (kind, name)
            ).fetchone()
            if definition != (None if version == PREVIOUS else (expected,)):
                raise RuntimeError(f"Unexpected {name} definition in {paths.home.name}")
        messages = db.execute("SELECT message_id, content FROM inbox_messages").fetchall()
        if messages != ([MESSAGE] if populated else []):
            raise RuntimeError(f"Unexpected message contents in {paths.home.name}")
        if (
            populated
            and nickname is not None
            and db.execute("SELECT sender_nickname FROM inbox_messages").fetchone() != (None,)
        ):
            raise RuntimeError("Unexpected nickname assigned to a historical message")


def exercise_migrations(root: Path) -> None:
    """Check fresh creation, upgrade, reopen and snapshot restoration in new synthetic homes."""
    clock = ManualClock(datetime(2026, 12, 18, tzinfo=UTC))
    target = migrations.target_version()
    fresh = AureusPaths(root / "fresh")
    fresh.home.mkdir()
    created = migrations.prepare_database(fresh, clock)
    if not created.fresh or created.to_version != target:
        raise RuntimeError(f"Expected a fresh database at {target}")
    _check_database(fresh, target, populated=False)

    upgrade = AureusPaths(root / "upgrade")
    upgrade.data_dir.mkdir(parents=True)
    migrations._upgrade_database(upgrade.database_file, PREVIOUS)
    with closing(sqlite3.connect(upgrade.database_file)) as db, db:
        db.execute("""
            INSERT INTO inbox_conversations (id, platform, account_id, kind, recipient_id,
                temporary_group_id, name, first_read_id, last_read_id)
            VALUES (1, 'bench', 'bot', 'group', 'room', '', 'Room', 0, 0)
        """)
        db.execute(
            """INSERT INTO inbox_messages (id, conversation_id, message_id, sender_id, sender_name,
                   content, visibility, trust, mentioned, timestamp, direction)
               VALUES (1, 1, ?, 'sender', 'Sender', ?, 'group', 'unverified', 0, ?, 'incoming')""",
            (*MESSAGE, clock.now().isoformat()),
        )
    _check_database(upgrade, PREVIOUS, populated=True)
    result = migrations.prepare_database(upgrade, clock)
    if result.fresh or result.from_version != PREVIOUS or result.to_version != target:
        raise RuntimeError(f"Expected upgrade from {PREVIOUS} to {target}")
    if result.backup_path is None:
        raise RuntimeError("Upgrade produced no pre-migration backup")
    _check_database(upgrade, target, populated=True)
    reopened = migrations.prepare_database(upgrade, clock)
    if reopened != migrations.MigrationResult(target, target, None, False):
        raise RuntimeError(f"Reopening {target} unexpectedly ran a migration")
    _check_database(upgrade, target, populated=True)

    restored = AureusPaths(root / "restored")
    restored.data_dir.mkdir(parents=True)
    migrations._restore_database(result.backup_path, restored.database_file)
    _check_database(restored, PREVIOUS, populated=True)
    print(f"Verified fresh {target}, upgrade from {PREVIOUS}, reopen and snapshot restoration.")


def main() -> None:
    """Run only with an isolated interpreter, never with a user-supplied database."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("environment", type=Path)
    options = parser.parse_args()
    if not sys.flags.isolated:
        parser.error("Run this check with python -I")
    check_imports(options.environment)
    with TemporaryDirectory(prefix="aureus-installed-") as temporary:
        exercise_migrations(Path(temporary))


if __name__ == "__main__":
    main()
