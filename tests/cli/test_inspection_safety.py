"""CLI listings must work on a read-only archive and reject future schemas."""

import argparse
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.cli import monitor_command
from aureus.cli.main import main
from aureus.common import AureusPaths, ManualClock
from aureus.core.migrations import prepare_database

LISTINGS = ("agenda", "persona", "interests", "timeline", "usage")


def test_future_database_rejected_without_modification(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "future")
    paths.data_dir.mkdir(parents=True)
    with closing(sqlite3.connect(paths.database_file)) as db:
        db.executescript("""
            CREATE TABLE alembic_version (version_num TEXT);
            INSERT INTO alembic_version VALUES ('0900_future');
        """)
    original = paths.database_file.read_bytes()
    commands = [[command] for command in LISTINGS]
    commands.extend(
        [
            ["agenda", "--cancel", "1"],
            ["interests", "--remove", "1"],
            ["persona", "--revert", "1"],
        ]
    )
    for args in commands:
        assert main(["--home", str(paths.home), *args]) == 1
        assert "0900_future" in capsys.readouterr().err
        assert paths.database_file.read_bytes() == original
    monkeypatch.setattr(monitor_command, "streamlit_installed", lambda: True)
    assert (
        monitor_command.run_monitor_command(
            argparse.Namespace(port=8766), paths, launch=lambda _: pytest.fail("must not launch")
        )
        == 1
    )
    assert "0900_future" in capsys.readouterr().err


def test_inspection_uses_only_read_only_connections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = AureusPaths(tmp_path / "archive")
    prepare_database(paths, ManualClock(datetime(2026, 12, 18, tzinfo=UTC)))
    original = paths.database_file.read_bytes()
    connect = sqlite3.connect
    connections: list[str] = []

    def observe(name, *args, **kwargs):
        connections.append(str(name))
        assert kwargs.get("uri") and str(name).endswith("?mode=ro")
        return connect(name, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", observe)
    for command in LISTINGS:
        connections.clear()
        assert main(["--home", str(paths.home), command]) == 0
        assert len(connections) >= 2
        assert paths.database_file.read_bytes() == original
