"""Exercise the installed-package smoke test with synthetic homes and real migrations."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from aureus.common import AureusPaths, Clock
from aureus.core import migrations
from scripts import check_installed


def test_smoke_upgrades_and_restores_separate_databases(tmp_path: Path) -> None:
    check_installed.exercise_migrations(tmp_path)
    assert (
        migrations.current_version(AureusPaths(tmp_path / "fresh")) == migrations.target_version()
    )
    assert (
        migrations.current_version(AureusPaths(tmp_path / "upgrade")) == migrations.target_version()
    )
    assert migrations.current_version(AureusPaths(tmp_path / "restored")) == "0023_jargon_support"


@pytest.mark.parametrize(
    "damage",
    ["missing backup", "lost row", "wrong snapshot", "missing nickname", "missing trigger"],
)
def test_smoke_rejects_incomplete_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    prepare = migrations.prepare_database

    def broken_upgrade(paths: AureusPaths, clock: Clock) -> migrations.MigrationResult:
        result = prepare(paths, clock)
        if result.from_version != "0023_jargon_support":
            return result
        if damage == "missing backup":
            return migrations.MigrationResult(result.from_version, result.to_version, None, False)
        if damage == "wrong snapshot":
            assert result.backup_path is not None
            migrations._upgrade_database(result.backup_path, result.to_version)
        elif damage == "missing nickname":
            with closing(sqlite3.connect(paths.database_file)) as connection, connection:
                connection.execute("ALTER TABLE inbox_messages DROP COLUMN sender_nickname")
        elif damage == "missing trigger":
            with closing(sqlite3.connect(paths.database_file)) as connection, connection:
                connection.execute("DROP TRIGGER inbox_heard_removed")
        else:
            with closing(sqlite3.connect(paths.database_file)) as connection, connection:
                connection.execute("DELETE FROM inbox_messages")
        return result

    monkeypatch.setattr(migrations, "prepare_database", broken_upgrade)
    expected = {
        "missing backup": "backup",
        "lost row": "message",
        "wrong snapshot": "version",
        "missing nickname": "sender_nickname",
        "missing trigger": "inbox_heard_removed",
    }
    with pytest.raises(RuntimeError, match=expected[damage]):
        check_installed.exercise_migrations(tmp_path)


def test_rejects_editable_install_even_in_expected_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "runtime" / "Lib" / "site-packages"
    monkeypatch.setattr(check_installed.sysconfig, "get_path", lambda name: str(site))
    monkeypatch.setattr(check_installed.sys, "prefix", str(tmp_path / "runtime"))
    with pytest.raises(RuntimeError, match="outside"):
        check_installed.check_imports(tmp_path / "runtime")
