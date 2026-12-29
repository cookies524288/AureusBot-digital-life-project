"""Exercise the console ZIP contract and the real offline installation path."""

import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ConfigError, ManualClock
from aureus.core.data_management import (
    Group,
    PendingImportError,
    has_pending_import,
    inspect_package,
    queue_import,
)
from aureus.core.database_operation import database_operation_lock
from aureus.core.migrations import prepare_database
from aureus.core.portability import PortabilityError, export_data
from aureus.core.runtime import open_core
from aureus.identity import IdentityService, SingleInstanceLockError
from aureus.web import SessionStore
from tests.core.test_export_import import craft
from tests.core.test_runtime import IDENTITY, START


@pytest.fixture
def home(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    return paths


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(START)


def test_export_groups_and_cli_defaults(
    home: AureusPaths, tmp_path: Path, clock: ManualClock
) -> None:
    package = home.plugins_dir / "demo"
    package.mkdir(parents=True)
    (package / "plugin.json").write_text("{}", encoding="utf-8")
    (home.log_dir / "sample.log").write_bytes(b"synthetic")
    theme = home.themes_dir / "test"
    theme.mkdir()
    (theme / "tokens.css").write_bytes(b":root{}")
    basic, full, cli = (tmp_path / name for name in ("basic.zip", "full.zip", "cli.zip"))
    export_data(home, basic, clock, include_plugins=False)
    export_data(home, full, clock, include_plugins=True, include_logs=True)
    export_data(home, cli, clock)
    assert inspect_package(basic) == ["config", "data"]
    assert inspect_package(full) == ["config", "data", "plugins", "logs"]
    assert inspect_package(cli) == ["config", "data", "plugins"]


def test_plugin_list_never_reads_packages(
    home: AureusPaths, tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty.zip"
    export_data(home, empty, clock, include_plugins="list")
    with zipfile.ZipFile(empty) as archive:
        assert json.loads(archive.read("manifest.json"))["installed_plugins"] == []
    plugin = home.plugins_dir / "example"
    plugin.mkdir(parents=True)
    (plugin / "entry.js").write_bytes(b"demo")
    read = Path.read_bytes

    def read_without_plugins(path: Path) -> bytes:
        assert not path.is_relative_to(home.plugins_dir)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", read_without_plugins)
    listed = tmp_path / "listed.zip"
    export_data(home, listed, clock, include_plugins="list")
    assert inspect_package(listed) == ["config"]
    with zipfile.ZipFile(listed) as archive:
        assert json.loads(archive.read("manifest.json"))["installed_plugins"] == ["example"]
        assert set(archive.namelist()) == {"manifest.json", "config/identity.toml"}


@pytest.mark.parametrize("groups", [[], ["logs"], ["config", "config"]])
def test_queue_requires_available_groups(
    home: AureusPaths, tmp_path: Path, groups: list[Group]
) -> None:
    upload = tmp_path / "upload.zip"
    craft(upload, {"config/aureus.toml": b""})
    with pytest.raises(PortabilityError, match="实际包含"):
        queue_import(home, upload, groups)
    assert upload.is_file()
    assert not has_pending_import(home)


def test_bad_or_undeclared_members_rejected_before_publish(
    home: AureusPaths, tmp_path: Path
) -> None:
    upload = tmp_path / "upload.zip"
    craft(upload, {"config/aureus.toml": b""}, bad_digest=True)
    with pytest.raises(PortabilityError, match="校验值"):
        queue_import(home, upload, ["config"])
    craft(upload, {"config/aureus.toml": b""})
    with zipfile.ZipFile(upload, "a") as package:
        package.writestr("../outside.txt", b"unlisted")
    with pytest.raises(PortabilityError, match="清单"):
        inspect_package(upload)
    assert not has_pending_import(home)


def test_queue_claims_once_under_lock_before_config_and_preserves_omitted_data(
    home: AureusPaths, tmp_path: Path, clock: ManualClock
) -> None:
    upload = tmp_path / "upload.zip"
    home.runtime_config_file.write_bytes(b"log_level = 'INFO'")
    diary = home.diary_dir / "day.md"
    diary.write_bytes(b"original")
    plugin = home.plugins_dir / "example"
    plugin.mkdir(parents=True)
    (plugin / "entry.js").write_bytes(b"original plugin")
    craft(upload, {"config/aureus.toml": b"log_level = 'WARNING'", "data/diary/day.md": b"new"})
    with IdentityService(home).acquire_lock():
        queue_import(home, upload, ["config"])
        assert has_pending_import(home)
        with pytest.raises(PendingImportError):
            queue_import(home, upload, ["config"])
        with pytest.raises(SingleInstanceLockError), open_core(home, clock=clock, fake_organs=True):
            pytest.fail("The running instance must keep its files")
        assert home.runtime_config_file.read_bytes() == b"log_level = 'INFO'"
    with open_core(home, clock=clock, fake_organs=True) as core:
        assert core.settings.runtime.log_level == "WARNING"
        assert not has_pending_import(home)
        assert diary.read_bytes() == b"original"
        (backup,) = home.snapshots_dir.glob("before-import-*.zip")
        with zipfile.ZipFile(backup) as package:
            assert package.read("config/aureus.toml") == b"log_level = 'INFO'"
            assert package.read("plugins/example/entry.js") == b"original plugin"
    home.runtime_config_file.write_bytes(b"log_level = 'INFO'")
    with open_core(home, clock=clock, fake_organs=True) as core:
        assert core.settings.runtime.log_level == "INFO"


def test_restore_data_removes_only_imported_logins_and_skips_logs(
    home: AureusPaths, tmp_path: Path, clock: ManualClock
) -> None:
    source = AureusPaths(tmp_path / "source")
    source.ensure_directories()
    prepare_database(source, clock)
    source.identity_file.write_bytes(b"unselected")
    (source.diary_dir / "day.md").write_bytes(b"imported")
    (source.log_dir / "sample.log").write_bytes(b"omitted")
    sessions = SessionStore(source.database_file, clock, 7)
    sessions.open()
    try:
        sessions.create()
    finally:
        sessions.close()
    upload = tmp_path / "upload.zip"
    export_data(source, upload, clock, include_logs=True)
    queue_import(home, upload, ["data"])
    with open_core(home, clock=clock, fake_organs=True):
        assert (home.diary_dir / "day.md").read_bytes() == b"imported"
        assert not (home.log_dir / "sample.log").exists()
        assert home.identity_file.read_text(encoding="utf-8") == IDENTITY
        for database, count in [(source.database_file, 1), (home.database_file, 0)]:
            with closing(sqlite3.connect(database)) as connection:
                assert connection.execute("SELECT count(*) FROM web_sessions").fetchone() == (
                    count,
                )


def test_startup_lock_error_does_not_replay_or_replace_files(
    home: AureusPaths, tmp_path: Path, clock: ManualClock
) -> None:
    upload = tmp_path / "upload.zip"
    craft(upload, {"data/logs/sample.log": b"not applied"})
    queue_import(home, upload, ["logs"])
    with (
        database_operation_lock(home.database_file),
        pytest.raises(ConfigError, match="数据导入失败"),
        open_core(home, clock=clock, fake_organs=True),
    ):
        pytest.fail("A failed import cannot count as a successful startup")
    assert not has_pending_import(home)
    with open_core(home, clock=clock, fake_organs=True):
        assert not (home.log_dir / "sample.log").exists()


def test_interrupted_install_requires_manual_recovery(
    home: AureusPaths, clock: ManualClock
) -> None:
    home.applying_import_dir.mkdir()
    with (
        pytest.raises(ConfigError, match="导入中断"),
        open_core(home, clock=clock, fake_organs=True),
    ):
        pytest.fail("Do not open a partially installed database")
    assert home.applying_import_dir.exists()
    assert not home.database_file.exists()


def test_failed_rollback_blocks_reopening_partial_home(
    home: AureusPaths, tmp_path: Path, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    diary = home.diary_dir / "day.md"
    diary.write_bytes(b"original")
    upload = tmp_path / "upload.zip"
    craft(upload, {"data/diary/day.md": b"new"})
    queue_import(home, upload, ["data"])
    replace = Path.replace

    def refuse_placement_and_rollback(source: Path, destination: Path) -> Path:
        if destination == diary:
            raise PermissionError("synthetic failure")
        return replace(source, destination)

    monkeypatch.setattr(Path, "replace", refuse_placement_and_rollback)
    with (
        pytest.raises(ConfigError, match="回滚未完成"),
        open_core(home, clock=clock, fake_organs=True),
    ):
        pytest.fail("An incomplete rollback must prevent startup")
    assert home.applying_import_dir.exists()
    (original,) = home.data_dir.glob(".import-*/old/data/diary/day.md")
    assert original.read_bytes() == b"original"
