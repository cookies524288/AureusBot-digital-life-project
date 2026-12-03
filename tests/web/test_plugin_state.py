"""D263 插件状态文件与整包摘要的合成测试。"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.web.plugin_state import PluginStateFile, package_digest


def _package(root: Path, plugin_id: str = "synthetic") -> Path:
    package = root / plugin_id
    package.mkdir(parents=True)
    (package / "manifest.json").write_text('{"id":"synthetic"}', encoding="utf-8")
    (package / "entry.js").write_text("export {};", encoding="utf-8")
    (package / "nested").mkdir()
    (package / "nested" / "style.css").write_text(".card {}", encoding="utf-8")
    return package


def test_package_digest_is_sorted_and_covers_paths_and_contents(tmp_path: Path) -> None:
    package = _package(tmp_path)
    first = package_digest(package)
    (package / "nested" / "style.css").write_text(".changed {}", encoding="utf-8")
    assert package_digest(package) != first
    (package / "nested" / "style.css").write_text(".card {}", encoding="utf-8")
    (package / "another.js").write_text("export const another = true;", encoding="utf-8")
    assert package_digest(package) != first


def test_package_digest_checks_the_parsed_manifest_bytes(tmp_path: Path) -> None:
    package = _package(tmp_path)
    manifest = package / "manifest.json"
    shown = manifest.read_bytes()
    assert package_digest(package, manifest_bytes=shown) == package_digest(package)
    manifest.write_bytes(b'{"id":"synthetic", "version":"1.0.1"}')
    with pytest.raises(ValueError, match="清单在读取期间发生变化"):
        package_digest(package, manifest_bytes=shown)


def test_state_file_confirms_disables_and_round_trips_without_manifest_trust(
    tmp_path: Path,
) -> None:
    package = _package(tmp_path)
    clock = ManualClock(datetime(2026, 12, 1, 12, 0, tzinfo=UTC))
    state_file = PluginStateFile(tmp_path, clock)
    digest = package_digest(package)

    confirmed = state_file.confirm("synthetic", "1.0.0")
    assert confirmed.package_sha256 == digest
    assert confirmed.enabled is True
    assert state_file.read()["synthetic"] == confirmed
    state_file.set_enabled(confirmed, False)
    assert state_file.read()["synthetic"].enabled is False
    assert json.loads((tmp_path / "plugin-state.json").read_text(encoding="utf-8")) == {
        "format_version": 1,
        "plugins": {
            "synthetic": {
                "plugin_id": "synthetic",
                "manifest_version": "1.0.0",
                "package_sha256": digest,
                "enabled": False,
                "confirmed_at": "2026-12-01T12:00:00+00:00",
            }
        },
    }


def test_changed_package_cannot_be_reenabled_from_old_state(tmp_path: Path) -> None:
    package = _package(tmp_path)
    state_file = PluginStateFile(tmp_path)
    state = state_file.confirm("synthetic", "1.0.0")
    (package / "entry.js").write_text("export const changed = true;", encoding="utf-8")

    with pytest.raises(ValueError, match="内容已变化"):
        state_file.set_enabled(state, True)


def test_missing_state_means_no_plugin_authorization(tmp_path: Path) -> None:
    _package(tmp_path)
    assert PluginStateFile(tmp_path).read() == {}


def test_remove_deletes_only_the_named_plugin_record(tmp_path: Path) -> None:
    _package(tmp_path, "first")
    _package(tmp_path, "second")
    state_file = PluginStateFile(tmp_path)
    state_file.confirm("first", "1.0.0")
    state_file.confirm("second", "1.0.0")
    assert state_file.remove("first") is True
    assert set(state_file.read()) == {"second"}
    assert state_file.remove("first") is False


@pytest.mark.parametrize(
    "payload",
    ["{", '{"format_version": 2, "plugins": {}}', '{"format_version": 1, "plugins": []}'],
)
def test_corrupt_state_file_is_rejected(tmp_path: Path, payload: str) -> None:
    (tmp_path / "plugin-state.json").write_text(payload, encoding="utf-8")
    with pytest.raises((ValueError, json.JSONDecodeError)):
        PluginStateFile(tmp_path).read()


def test_state_file_rejects_plugin_ids_outside_the_plugin_namespace(
    tmp_path: Path,
) -> None:
    (tmp_path / "plugin-state.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "plugins": {
                    "../outside": {
                        "plugin_id": "../outside",
                        "manifest_version": "1.0.0",
                        "package_sha256": "0" * 64,
                        "enabled": True,
                        "confirmed_at": "2026-12-01T12:00:00+00:00",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="无效记录"):
        PluginStateFile(tmp_path).read()
