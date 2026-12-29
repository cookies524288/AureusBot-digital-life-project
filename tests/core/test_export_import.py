"""导出与导入的测试（D45）：临时数据根目录，全部用编造的假密钥。"""

import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.common.plugin_state import PluginStateFile
from aureus.common.vault import SecretVault
from aureus.core import portability
from aureus.core.migrations import current_version, prepare_database, target_version
from aureus.core.portability import (
    EXPORT_FORMAT_VERSION,
    MANIFEST_NAME,
    PortabilityError,
    export_data,
    import_data,
)
from aureus.identity import IdentityService
from aureus.memory import ExpressionVectorIndex
from aureus.memory.language_matching import LanguageEntry
from aureus.people import PeopleDirectory
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery

CLOCK = ManualClock(datetime(2026, 11, 17, 8, 0, tzinfo=UTC))
SECRET = "sk-fake-export-0001"
KEY_NAME = "AUREUS_KEY_FAKE"
RECORD = "导出前的一条记录"


def populate(paths: AureusPaths, record: str = RECORD) -> None:
    """让数据根目录里有配置、密钥、日记、日志、快照和一条时间线记录。"""
    paths.ensure_directories()
    paths.identity_file.write_text("[facts]\nname = '甲'\n", encoding="utf-8")
    paths.runtime_config_file.write_text("log_level = 'INFO'\n", encoding="utf-8")
    SecretVault(paths.vault_file, paths.master_key_file).set(KEY_NAME, SECRET)
    paths.env_file.write_text(f"{KEY_NAME}={SECRET}\n", encoding="utf-8")
    (paths.diary_dir / "2026-11-17.md").write_text("今天的日记", encoding="utf-8")
    (paths.log_dir / "aureus.log").write_text("一行日志", encoding="utf-8")
    (paths.snapshots_dir / "old.zip").write_bytes(b"snapshot")
    database = TimelineDatabase(paths.database_file)
    database.open()
    try:
        database.append("test", record, ActorType.ME)
    finally:
        database.close()


def names(archive: Path) -> set[str]:
    with zipfile.ZipFile(archive) as bundle:
        return set(bundle.namelist())


def test_export_import_roundtrips_theme_directory(tmp_path: Path) -> None:
    source = AureusPaths(tmp_path / "source")
    target = AureusPaths(tmp_path / "target")
    populate(source)
    source.runtime_config_file.write_text(
        '[web]\ntheme_pack = "synthetic-paper"\n', encoding="utf-8"
    )
    files = {
        "pack.json": b'{"id":"synthetic-paper","schema_version":1}',
        "textures/sample.svg": b'<svg xmlns="http://www.w3.org/2000/svg"/>',
        "tokens.css": b":root { --mat-card-bg: currentColor; }",
        "README.md": b"Synthetic theme",
    }
    for name, content in files.items():
        path = source.themes_dir / "synthetic-paper" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    staged = source.themes_dir / ".staging-synthetic"
    staged.mkdir()
    (staged / "pack.json").write_bytes(b"{}")

    archive = tmp_path / "data.zip"
    export_data(source, archive, CLOCK)
    import_data(target, archive, CLOCK)

    assert {name for name in names(archive) if name.startswith("themes/")} == {
        f"themes/synthetic-paper/{name}" for name in files
    }
    assert target.runtime_config_file.read_bytes() == source.runtime_config_file.read_bytes()
    assert all(
        (target.themes_dir / "synthetic-paper" / name).read_bytes() == content
        for name, content in files.items()
    )


def test_export_import_roundtrips_persistent_media(tmp_path: Path) -> None:
    source = AureusPaths(tmp_path / "source-media")
    target = AureusPaths(tmp_path / "target-media")
    populate(source)
    files = {
        source.inbox_media_dir / "a" * 0 if False else source.inbox_media_dir / "abc": b"PNG-media",
        source.avatar_dir / "remote" / "key.image": b"avatar",
        source.avatar_dir / "remote" / "key.json": b"{}",
    }
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (source.inbox_media_dir / ".partial.tmp").write_bytes(b"ignore")
    archive = tmp_path / "media.zip"
    export_data(source, archive, CLOCK)
    assert "data/media/inbox/abc" in names(archive)
    assert "data/avatar/remote/key.image" in names(archive)
    assert "data/avatar/remote/key.json" in names(archive)
    assert "data/media/inbox/.partial.tmp" not in names(archive)
    import_data(target, archive, CLOCK)
    assert (target.inbox_media_dir / "abc").read_bytes() == b"PNG-media"
    assert (target.avatar_dir / "remote" / "key.image").read_bytes() == b"avatar"


def records(paths: AureusPaths) -> list[str]:
    database = TimelineDatabase(paths.database_file)
    database.open()
    try:
        return [item.content for item in database.query(TimelineQuery())]
    finally:
        database.close()


def craft(
    archive: Path,
    files: dict[str, bytes],
    *,
    version: int = EXPORT_FORMAT_VERSION,
    bad_digest: bool = False,
) -> None:
    """手工做一个导出包，用来测试被改过、路径不安全或版本太新的包。"""
    entries = [
        {
            "path": name,
            "size": len(data),
            "sha256": "0" * 64 if bad_digest else hashlib.sha256(data).hexdigest(),
        }
        for name, data in files.items()
    ]
    manifest = {"export_format_version": version, "files": entries}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(MANIFEST_NAME, json.dumps(manifest))
        for name, data in files.items():
            bundle.writestr(name, data)


@pytest.fixture
def source(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "source")
    populate(paths)
    return paths


@pytest.fixture
def target(tmp_path: Path) -> AureusPaths:
    return AureusPaths(tmp_path / "target")


def test_export_has_data_but_never_secrets(source: AureusPaths, tmp_path: Path) -> None:
    archive = tmp_path / "out.zip"
    result = export_data(source, archive, CLOCK)
    assert names(archive) == {
        MANIFEST_NAME,
        "config/identity.toml",
        "config/aureus.toml",
        "data/aureus.db",
        "data/diary/2026-11-17.md",
    }
    assert result.file_count == 4
    with zipfile.ZipFile(archive) as bundle:
        assert all(SECRET.encode() not in bundle.read(name) for name in bundle.namelist())


def test_export_import_preserves_expression_active_version(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    index = ExpressionVectorIndex(source.database_file)
    entry = LanguageEntry(
        "合成说法",
        "合成场景",
        "",
        1,
        (1,),
        frozenset(),
        entry_key="synthetic:expression",
    )
    index.publish("synthetic-space", [entry], [(1.0, 0.0)])
    archive = tmp_path / "expression.zip"
    export_data(source, archive, CLOCK)
    import_data(target, archive, CLOCK)

    imported = ExpressionVectorIndex(target.database_file)
    snapshot = imported._read_snapshot("synthetic-space")[1]
    assert set(snapshot) == {entry.entry_key}
    with closing(sqlite3.connect(target.database_file)) as connection:
        assert connection.execute(
            "SELECT space, version FROM expression_runtime_active_versions"
        ).fetchall() == [("synthetic-space", 1)]


def _install_test_plugin(paths: AureusPaths, plugin_id: str, entry: str) -> Path:
    package = paths.plugins_dir / plugin_id
    package.mkdir(parents=True)
    (package / "entry.js").write_text(entry, encoding="utf-8")
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "id": plugin_id,
                "name": "合成插件",
                "version": "1.0.0",
                "apiVersion": "1",
                "compatibility": {"aureus": "*"},
                "ui": {"entry": "entry.js", "host": "react", "permissions": []},
            }
        ),
        encoding="utf-8",
    )
    return package


def test_import_preserves_conflicting_plugin_and_installs_unrelated_files(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    _install_test_plugin(source, "conflicting", "source bytes")
    _install_test_plugin(source, "fresh", "fresh bytes")
    source_state = PluginStateFile(source.plugins_dir, CLOCK)
    source_state.confirm("conflicting", "1.0.0")
    source_state.confirm("fresh", "1.0.0")
    target_package = _install_test_plugin(target, "conflicting", "target bytes")
    target_state = PluginStateFile(target.plugins_dir, CLOCK).confirm("conflicting", "1.0.0")
    target_state_bytes = (target.plugins_dir / "plugin-state.json").read_bytes()
    archive = tmp_path / "plugins.zip"
    export_data(source, archive, CLOCK)

    assert "plugins/plugin-state.json" not in names(archive)
    result = import_data(target, archive, CLOCK, force=True)
    assert result.plugin_conflicts == ("conflicting",)
    assert records(target) == [RECORD]
    assert (target_package / "entry.js").read_text(encoding="utf-8") == "target bytes"
    assert (target.plugins_dir / "fresh" / "entry.js").read_text(encoding="utf-8") == "fresh bytes"
    assert PluginStateFile(target.plugins_dir).read() == {"conflicting": target_state}
    assert (target.plugins_dir / "plugin-state.json").read_bytes() == target_state_bytes


def test_export_includes_plugin_directories_but_not_authorization(
    source: AureusPaths, tmp_path: Path
) -> None:
    package = _install_test_plugin(source, "exported", "export {};")
    PluginStateFile(source.plugins_dir, CLOCK).confirm("exported", "1.0.0")
    archive = tmp_path / "plugin-directory.zip"

    export_data(source, archive, CLOCK)

    exported = names(archive)
    assert "plugins/exported/manifest.json" in exported
    assert "plugins/exported/entry.js" in exported
    assert "plugins/plugin-state.json" not in exported
    assert package.is_dir()


def test_import_leaves_identical_plugin_files_in_place(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    _install_test_plugin(source, "identical", "same bytes")
    target_entry = _install_test_plugin(target, "identical", "same bytes") / "entry.js"
    before = target_entry.stat().st_mtime_ns
    archive = tmp_path / "same-plugin.zip"
    export_data(source, archive, CLOCK)

    result = import_data(target, archive, CLOCK, force=True)

    assert not result.plugin_conflicts
    assert target_entry.stat().st_mtime_ns == before


def test_import_cannot_restore_an_authorization_for_a_builtin_id(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "base.zip"
    export_data(source, archive, CLOCK)
    assert all(not name.startswith("plugins/") for name in names(archive))

    _install_test_plugin(source, "welcome-panel", "export {};")
    PluginStateFile(source.plugins_dir, CLOCK).confirm("welcome-panel", "1.0.0")
    imported = tmp_path / "reserved-id.zip"
    export_data(source, imported, CLOCK)
    result = import_data(target, imported, CLOCK, confirm_plugin_source=True)

    assert result.plugin_conflicts == ("welcome-panel",)
    assert records(target) == [RECORD]
    assert not (target.plugins_dir / "welcome-panel").exists()
    assert not (target.plugins_dir / "plugin-state.json").exists()


def test_import_ignores_old_plugin_authorization_and_does_not_enable(
    target: AureusPaths, tmp_path: Path
) -> None:
    files = {
        "plugins/old-package/manifest.json": json.dumps(
            {
                "id": "old-package",
                "name": "旧包",
                "version": "1.0.0",
                "apiVersion": "1",
                "compatibility": {"aureus": "*"},
                "ui": {"entry": "entry.js", "host": "react", "permissions": []},
            }
        ).encode(),
        "plugins/old-package/entry.js": b"export {};",
        "plugins/plugin-state.json": json.dumps(
            {
                "format_version": 1,
                "plugins": {
                    "old-package": {
                        "plugin_id": "old-package",
                        "manifest_version": "1.0.0",
                        "package_sha256": "0" * 64,
                        "enabled": True,
                        "confirmed_at": "2026-12-01T12:00:00+00:00",
                    }
                },
            }
        ).encode(),
    }
    archive = tmp_path / "old-authorization.zip"
    craft(archive, files)

    result = import_data(target, archive, CLOCK, confirm_plugin_source=True)

    assert result.plugin_restore_skipped == ()
    assert result.plugin_ui_issues == (("old-package", "此插件界面需要适配"),)
    assert (target.plugins_dir / "old-package" / "entry.js").is_file()
    assert not (target.plugins_dir / "plugin-state.json").exists()
    assert PluginStateFile(target.plugins_dir).read() == {}


def test_import_reports_invalid_description_without_granting_trust(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    for name in ("new-ui", "invalid-ui"):
        package = _install_test_plugin(source, name, "export {};")
        manifest_path = package / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["ui"] = {"entry": "entry.json", "host": "declarative", "permissions": []}
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        command = {"id": "list", "label": "管理", "action": {"kind": "open_plugins"}}
        if name == "invalid-ui":
            command["renderer"] = "private-value"
        (package / "entry.json").write_text(
            json.dumps({"schemaVersion": 1, "commands": [command]}), encoding="utf-8"
        )
        PluginStateFile(source.plugins_dir, CLOCK).confirm(name, "1.0.0")
    archive = tmp_path / "ui.zip"
    export_data(source, archive, CLOCK)
    result = import_data(target, archive, CLOCK, confirm_plugin_source=True)
    assert result.plugin_conflicts == ()
    assert len(result.plugin_ui_issues) == 1
    plugin_id, reason = result.plugin_ui_issues[0]
    assert plugin_id == "invalid-ui" and "commands[0]" in reason and "private-value" not in reason
    assert PluginStateFile(target.plugins_dir).read() == {}
    for name in ("new-ui", "invalid-ui"):
        entry = Path(name) / "entry.json"
        assert (target.plugins_dir / entry).read_bytes() == (
            source.plugins_dir / entry
        ).read_bytes()


def test_export_includes_logs_only_when_asked(source: AureusPaths, tmp_path: Path) -> None:
    export_data(source, tmp_path / "with.zip", CLOCK, include_logs=True)
    assert "data/logs/aureus.log" in names(tmp_path / "with.zip")
    export_data(source, tmp_path / "without.zip", CLOCK)
    assert "data/logs/aureus.log" not in names(tmp_path / "without.zip")


def test_export_excludes_lock_markers(source: AureusPaths, tmp_path: Path) -> None:
    (source.home / "aureus.lock").write_text("", encoding="utf-8")
    (source.home / "aureus.lock.pid").write_text("999999", encoding="utf-8")

    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)

    exported = names(archive)
    assert "aureus.lock" not in exported
    assert "aureus.lock.pid" not in exported


def test_export_leaves_the_source_untouched(source: AureusPaths, tmp_path: Path) -> None:
    export_data(source, tmp_path / "out.zip", CLOCK)
    assert records(source) == [RECORD]
    assert not list(tmp_path.glob("*.part"))


def test_export_refuses_to_overwrite_an_existing_file(source: AureusPaths, tmp_path: Path) -> None:
    archive = tmp_path / "out.zip"
    archive.write_bytes(b"keep me")
    with pytest.raises(PortabilityError, match="已经存在"):
        export_data(source, archive, CLOCK)
    assert archive.read_bytes() == b"keep me"


def test_export_preserves_destination_created_after_initial_check(
    source: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "out.zip"
    collect_export_files = portability.collect_export_files

    def collect_and_create_destination(
        paths: AureusPaths, *, include_logs: bool, include_plugins: bool
    ) -> dict[str, bytes]:
        files = collect_export_files(
            paths, include_logs=include_logs, include_plugins=include_plugins
        )
        archive.write_bytes(b"another writer")
        return files

    monkeypatch.setattr(portability, "collect_export_files", collect_and_create_destination)
    with pytest.raises(PortabilityError, match="已经存在") as error:
        export_data(source, archive, CLOCK)
    assert isinstance(error.value.__cause__, FileExistsError)
    assert archive.read_bytes() == b"another writer"
    assert not list(tmp_path.glob(".export-*"))


def test_export_does_not_reuse_another_writers_partial_file(
    source: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "out.zip"
    existing = tmp_path / "out.zip.part"
    existing.write_bytes(b"another writer's partial file")
    export_data(source, archive, CLOCK)
    assert MANIFEST_NAME in names(archive)
    assert existing.read_bytes() == b"another writer's partial file"
    assert not list(tmp_path.glob(".export-*"))


def test_round_trip_restores_data_and_creates_no_secrets(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    result = import_data(target, archive, CLOCK)
    assert result.file_count == 4
    assert result.backup is None
    assert records(target) == [RECORD]
    assert target.identity_file.read_text(encoding="utf-8") == "[facts]\nname = '甲'\n"
    assert not target.vault_file.exists()
    assert not target.master_key_file.exists()
    assert not target.env_file.exists()
    assert not list(target.data_dir.glob(".import-*"))


def test_restore_export_after_source_database_corruption(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    with closing(PeopleDirectory(source.database_file, CLOCK)) as people:
        people.open()
        person = people.meet("qq", "10001", "合成人物")
        assert person.name == "合成人物"

    archive = tmp_path / "recovery.zip"
    export_data(source, archive, CLOCK)
    archive_bytes = archive.read_bytes()
    with closing(TimelineDatabase(source.database_file)) as timeline:
        timeline.open()
        timeline.append("test", "只在导出后写入的记录", ActorType.ME)
    assert records(source) == [RECORD, "只在导出后写入的记录"]

    with source.database_file.open("r+b") as database:
        database.write(b"damaged")
    damaged_bytes = source.database_file.read_bytes()
    with (
        closing(sqlite3.connect(source.database_file)) as database,
        pytest.raises(sqlite3.DatabaseError),
    ):
        database.execute("PRAGMA integrity_check").fetchone()

    import_data(target, archive, CLOCK)
    with closing(sqlite3.connect(target.database_file)) as database:
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    with closing(PeopleDirectory(target.database_file, CLOCK)) as people:
        people.open()
        assert people.find("qq", "10001") == person
    assert records(target) == [RECORD]
    assert source.database_file.read_bytes() == damaged_bytes
    assert archive.read_bytes() == archive_bytes


def test_retry_import_after_interruption_reopens_people_and_timeline(
    target: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = AureusPaths(tmp_path / "original")
    prepare_database(source, CLOCK)
    with closing(PeopleDirectory(source.database_file, CLOCK)) as people:
        people.open()
        person = people.meet("qq", "10001", "甲")
    with closing(TimelineDatabase(source.database_file)) as timeline:
        timeline.open()
        timeline.append("test", RECORD, ActorType.ME)
    archive = tmp_path / "restore.zip"
    export_data(source, archive, CLOCK)
    original = archive.read_bytes()
    with monkeypatch.context() as interrupted:
        fail_replacing_into_place(interrupted, also_restoring=False)
        with pytest.raises(PortabilityError, match="放置文件时出错"):
            import_data(target, archive, CLOCK)
    assert not target.database_file.exists()
    assert archive.read_bytes() == original
    assert records(source) == [RECORD]
    import_data(target, archive, CLOCK)
    prepare_database(target, CLOCK)
    for paths in (source, target):
        assert current_version(paths) == target_version()
        assert records(paths) == [RECORD]
        with closing(PeopleDirectory(paths.database_file, CLOCK)) as people:
            people.open()
            assert people.find("qq", "10001") == person


def test_import_refuses_to_overwrite_existing_data(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    with pytest.raises(PortabilityError, match="--force"):
        import_data(target, archive, CLOCK)
    assert records(target) == ["目标原有的记录"]


def test_force_import_does_not_replace_a_directory_containing_other_data(
    tmp_path: Path, target: AureusPaths
) -> None:
    target.ensure_directories()
    before = target.diary_dir / "before.md"
    before.write_bytes(b"old note")
    folder = target.diary_dir / "same-name"
    folder.mkdir()
    child = folder / "unlisted.md"
    child.write_bytes(b"keep me")
    archive = tmp_path / "directory-conflict.zip"
    craft(archive, {"data/diary/before.md": b"new note", "data/diary/same-name": b"new file"})

    with pytest.raises(PortabilityError, match="目录") as error:
        import_data(target, archive, CLOCK, force=True, backup_first=False)
    assert isinstance(error.value.__cause__, IsADirectoryError)
    assert before.read_bytes() == b"old note"
    assert child.read_bytes() == b"keep me"
    assert not list(target.data_dir.glob(".import-*"))
    with IdentityService(target).acquire_lock(timeout=0):
        pass


def test_import_rejects_unknown_database_revision_before_backup_or_replacement(
    target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    database_before = target.database_file.read_bytes()
    identity_before = target.identity_file.read_bytes()
    database = tmp_path / "future.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES ('future_revision')")
    archive = tmp_path / "future.zip"
    craft(
        archive,
        {
            "config/identity.toml": b"[facts]\\nname = 'future'\\n",
            "data/aureus.db": database.read_bytes(),
        },
    )
    backup_count = len(list(target.snapshots_dir.glob("before-import-*.zip")))

    with pytest.raises(PortabilityError, match="future_revision"):
        import_data(target, archive, CLOCK, force=True)

    assert target.database_file.read_bytes() == database_before
    assert target.identity_file.read_bytes() == identity_before
    assert len(list(target.snapshots_dir.glob("before-import-*.zip"))) == backup_count


def test_force_backs_up_first_and_never_touches_secrets(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    vault_before = target.vault_file.read_bytes()
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    result = import_data(target, archive, CLOCK, force=True)
    assert records(target) == [RECORD]
    assert result.backup is not None
    assert result.backup.parent == target.snapshots_dir
    assert "config/identity.toml" in names(result.backup)
    assert target.vault_file.read_bytes() == vault_before


def test_import_is_refused_while_an_instance_is_running(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    with IdentityService(target).acquire_lock(), pytest.raises(PortabilityError, match="另一个"):
        import_data(target, archive, CLOCK)
    assert not target.database_file.exists()


def test_tampered_package_is_refused_and_writes_nothing(
    target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "bad.zip"
    craft(archive, {"config/identity.toml": b"x"}, bad_digest=True)
    with pytest.raises(PortabilityError, match="校验"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()


@pytest.mark.parametrize(
    "name",
    [
        "../evil.txt",
        "/abs.txt",
        "C:/x.txt",
        "secrets.key",
        ".env",
        "data/../../x",
        "data/diary/../../../x",
    ],
)
def test_unsafe_or_unlisted_paths_are_refused(
    name: str, target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "bad.zip"
    craft(archive, {name: b"x"})
    with pytest.raises(PortabilityError, match="不允许的路径"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()
    assert not (tmp_path / "evil.txt").exists()


def test_newer_format_version_is_refused(target: AureusPaths, tmp_path: Path) -> None:
    archive = tmp_path / "new.zip"
    craft(archive, {"config/identity.toml": b"x"}, version=EXPORT_FORMAT_VERSION + 1)
    with pytest.raises(PortabilityError, match="升级"):
        import_data(target, archive, CLOCK)


def test_not_a_zip_and_missing_manifest_are_refused(target: AureusPaths, tmp_path: Path) -> None:
    broken = tmp_path / "broken.zip"
    broken.write_bytes(b"not a zip")
    with pytest.raises(PortabilityError, match="打不开"):
        import_data(target, broken, CLOCK)
    no_manifest = tmp_path / "plain.zip"
    with zipfile.ZipFile(no_manifest, "w") as bundle:
        bundle.writestr("config/identity.toml", b"x")
    with pytest.raises(PortabilityError, match="manifest"):
        import_data(target, no_manifest, CLOCK)
    assert not target.home.exists()


def test_force_without_backup_overwrites_and_keeps_no_backup(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    result = import_data(target, archive, CLOCK, force=True, backup_first=False)
    assert records(target) == [RECORD]
    assert result.backup is None
    assert not list(target.snapshots_dir.glob("before-import-*.zip"))


def test_skipping_the_backup_does_not_bypass_the_overwrite_check(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    with pytest.raises(PortabilityError, match="--force"):
        import_data(target, archive, CLOCK, backup_first=False)
    assert records(target) == ["目标原有的记录"]


# ---------- 导入加固（审查 H1、H2，F4） ----------


def craft_declaring(archive: Path, name: str, data: bytes, declared_size: int) -> None:
    """做一个 manifest 里声明的大小和真实内容不一样的包。"""
    manifest = {
        "export_format_version": EXPORT_FORMAT_VERSION,
        "files": [
            {"path": name, "size": declared_size, "sha256": hashlib.sha256(data).hexdigest()}
        ],
    }
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(MANIFEST_NAME, json.dumps(manifest))
        bundle.writestr(name, data)


def test_package_declaring_a_huge_file_is_refused_before_reading(
    target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "huge.zip"
    craft_declaring(archive, "data/aureus.db", b"x", declared_size=5 * 1024**3)
    with pytest.raises(PortabilityError, match="单个文件上限"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()


def test_package_over_the_total_size_limit_is_refused(
    target: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(portability, "MAX_TOTAL_BYTES", 5)
    archive = tmp_path / "big.zip"
    craft(archive, {"config/identity.toml": b"abc", "config/aureus.toml": b"def"})
    with pytest.raises(PortabilityError, match="总大小"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()


def test_package_with_too_many_entries_is_refused(
    target: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(portability, "MAX_ENTRY_COUNT", 2)
    archive = tmp_path / "many.zip"
    craft(archive, {f"data/diary/{index}.md": b"x" for index in range(3)})
    with pytest.raises(PortabilityError, match="超过上限"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()


def test_file_whose_real_size_differs_from_the_declared_size_is_refused(
    target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "lying.zip"
    craft_declaring(archive, "config/identity.toml", b"0123456789", declared_size=3)
    with pytest.raises(PortabilityError, match="大小"):
        import_data(target, archive, CLOCK)
    assert not target.home.exists()


def test_checksum_error_does_not_claim_the_package_proves_its_origin(
    target: AureusPaths, tmp_path: Path
) -> None:
    archive = tmp_path / "bad.zip"
    craft(archive, {"config/identity.toml": b"x"}, bad_digest=True)
    with pytest.raises(PortabilityError, match="只导入自己导出的包"):
        import_data(target, archive, CLOCK)


def fail_replacing_into_place(monkeypatch: pytest.MonkeyPatch, *, also_restoring: bool) -> None:
    """让「把暂存的 aureus.db 放到位」失败；also_restoring 为真时，放回旧文件也失败。"""
    real_replace = Path.replace

    def flaky_replace(self: Path, target: Path) -> Path:
        stage = self.parent.parent.name
        if self.name == "aureus.db" and (stage == "new" or (also_restoring and stage == "old")):
            raise PermissionError("模拟：文件被占用")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", flaky_replace)


def test_failure_halfway_leaves_the_target_exactly_as_it_was(
    source: AureusPaths, target: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    target.identity_file.write_text("[facts]\nname = '目标自己的'\n", encoding="utf-8")
    original_identity = target.identity_file.read_text(encoding="utf-8")
    fail_replacing_into_place(monkeypatch, also_restoring=False)
    with pytest.raises(PortabilityError, match="放置文件时出错"):
        import_data(target, archive, CLOCK, force=True)
    monkeypatch.undo()
    assert records(target) == ["目标原有的记录"]
    assert target.identity_file.read_text(encoding="utf-8") == original_identity
    assert not list(target.data_dir.glob(".import-*"))


def test_failed_rollback_keeps_the_old_files_and_says_where(
    source: AureusPaths, target: AureusPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    fail_replacing_into_place(monkeypatch, also_restoring=True)
    with pytest.raises(PortabilityError, match="回滚也没做完"):
        import_data(target, archive, CLOCK, force=True)
    monkeypatch.undo()
    kept = list(target.data_dir.glob(".import-*/old/data/aureus.db"))
    assert len(kept) == 1  # 旧数据库没有丢，还在暂存目录里


def test_two_forced_imports_in_the_same_instant_keep_both_backups(
    source: AureusPaths, target: AureusPaths, tmp_path: Path
) -> None:
    populate(target, "目标原有的记录")
    archive = tmp_path / "out.zip"
    export_data(source, archive, CLOCK)
    first = import_data(target, archive, CLOCK, force=True)
    second = import_data(target, archive, CLOCK, force=True)
    assert first.backup is not None and second.backup is not None
    assert first.backup != second.backup
    assert first.backup.exists() and second.backup.exists()
