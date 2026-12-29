"""后台任务测试共用的合成数据根。"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import enable_wal
from aureus.core.migrations import prepare_database

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(NOW)


@pytest.fixture
def paths(tmp_path: Path, clock: ManualClock) -> AureusPaths:
    made = AureusPaths(tmp_path / "home")
    made.ensure_directories()
    prepare_database(made, clock)
    with closing(sqlite3.connect(made.database_file)) as connection:
        enable_wal(connection)
    return made
