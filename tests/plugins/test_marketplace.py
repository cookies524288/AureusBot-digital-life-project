"""D278–D280 官方插件市场的合成测试。"""

import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.common.plugin_manifest import inspect_plugin_package
from aureus.common.plugin_state import PluginStateFile, package_digest
from aureus.plugins.marketplace import (
    MarketplaceCompatibilityError,
    MarketplaceConflictError,
    MarketplaceDigestError,
    MarketplaceDownloadError,
    MarketplaceError,
    MarketplaceIndexError,
    MarketplaceNotFoundError,
    MarketplacePackageError,
    PluginMarketplace,
)
from tests.plugins.helpers import write_description

CLOCK = ManualClock(datetime(2026, 12, 3, 12, 0, tzinfo=UTC))
PLUGIN_ID = "synthetic-market"
DIGEST = "a" * 64


def _package(
    root: Path,
    *,
    plugin_id: str = PLUGIN_ID,
    version: str = "1.0.0",
    compatibility: str = "*",
    ui_permissions: tuple[str, ...] = (),
    backend_permissions: tuple[str, ...] | None = None,
) -> Path:
    package = root / plugin_id
    package.mkdir(parents=True)
    manifest: dict[str, object] = {
        "id": plugin_id,
        "name": "合成市场插件",
        "version": version,
        "apiVersion": "1",
        "compatibility": {"aureus": compatibility},
        "ui": {
            "entry": "entry.json",
            "host": "declarative",
            "permissions": list(ui_permissions),
        },
    }
    if backend_permissions is not None:
        (package / "backend.py").write_text("def activate(context):\n    pass\n", encoding="utf-8")
        manifest["backend"] = {
            "entry": "backend.py",
            "apiVersion": "1",
            "permissions": list(backend_permissions),
        }
    (package / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    write_description(package, version)
    return package


def _archive(package: Path, destination: Path) -> Path:
    with zipfile.ZipFile(destination, "w") as bundle:
        for path in sorted(package.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(package).as_posix())
    return destination


def _index(
    root: Path,
    archive: Path,
    *,
    plugin_id: str = PLUGIN_ID,
    version: str = "1.0.0",
    compatibility: str = "*",
    ui_permissions: tuple[str, ...] = (),
    backend_permissions: tuple[str, ...] = (),
    digest: str = DIGEST,
    download_url: str | None = None,
    size: int | None = None,
) -> Path:
    payload = {
        "format_version": 1,
        "plugins": [
            {
                "id": plugin_id,
                "name": "合成市场插件",
                "summary": "只用于测试",
                "source": "official",
                "versions": [
                    {
                        "version": version,
                        "compatibility": {"aureus": compatibility},
                        "permissions": {
                            "ui": list(ui_permissions),
                            "backend": list(backend_permissions),
                        },
                        "download_url": download_url or archive.as_uri(),
                        "package_sha256": digest,
                        "size": size,
                    }
                ],
            }
        ],
    }
    path = root / "marketplace-index.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _marketplace(
    root: Path,
    index: Path,
    *,
    http_transport: httpx.BaseTransport | None = None,
) -> PluginMarketplace:
    return PluginMarketplace(
        root / "home" / "plugins",
        root / "home" / "plugin-data",
        index_path=index,
        clock=CLOCK,
        allow_local_downloads=True,
        http_transport=http_transport,
    )


def test_market_lists_versions_permissions_and_installed_state(tmp_path: Path) -> None:
    package = _package(
        tmp_path / "packages",
        ui_permissions=("console.read",),
        backend_permissions=("storage", "schedule"),
    )
    archive = _archive(package, tmp_path / "package.zip")
    digest = package_digest(package)
    index = _index(
        tmp_path,
        archive,
        ui_permissions=("console.read",),
        backend_permissions=("storage", "schedule"),
        digest=digest,
        size=archive.stat().st_size,
    )
    market = _marketplace(tmp_path, index)

    listed = market.list_plugins()
    assert len(listed) == 1
    assert listed[0].latest_version == "1.0.0"
    assert listed[0].installed is None
    assert listed[0].versions[0].permissions == {
        "ui": ["console.read"],
        "backend": ["storage", "schedule"],
    }
    assert listed[0].versions[0].compatible is True

    result = market.install(PLUGIN_ID, "1.0.0", digest)
    assert result.enabled is True
    assert result.updated is False
    assert (tmp_path / "home" / "plugins" / PLUGIN_ID / "entry.json").is_file()
    state = PluginStateFile(tmp_path / "home" / "plugins", CLOCK).read()[PLUGIN_ID]
    assert state.manifest_version == "1.0.0"
    assert state.package_sha256 == digest
    assert state.enabled is True

    installed = market.list_plugins()[0].installed
    assert installed is not None
    assert installed.trusted is True
    assert installed.enabled is True
    assert installed.package_sha256 == digest


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload["plugins"][0]["versions"][0].update(
            {"permissions": {"ui": ["secrets.read"], "backend": []}}
        ),
        lambda payload: payload["plugins"][0]["versions"][0].update(
            {"permissions": {"ui": [], "backend": ["secrets.read"]}}
        ),
        lambda payload: payload["plugins"][0]["versions"][0].update({"package_sha256": "invalid"}),
        lambda payload: payload["plugins"][0]["versions"][0].update(
            {"download_url": "https://example.com/plugin.zip"}
        ),
        lambda payload: payload["plugins"][0]["versions"].append(
            dict(payload["plugins"][0]["versions"][0])
        ),
    ],
)
def test_index_rejects_invalid_permissions_sources_and_duplicates(tmp_path: Path, mutate) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    index = _index(tmp_path, archive, digest=package_digest(package))
    payload = json.loads(index.read_text(encoding="utf-8"))
    mutate(payload)
    index.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(MarketplaceIndexError):
        _marketplace(tmp_path, index).list_plugins()


def test_install_rejects_digest_mismatch_without_writing_target(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    index = _index(tmp_path, archive, digest="0" * 64)
    market = _marketplace(tmp_path, index)

    with pytest.raises(MarketplaceDigestError, match="整包摘要"):
        market.install(PLUGIN_ID, "1.0.0", "0" * 64)

    assert not (tmp_path / "home" / "plugins" / PLUGIN_ID).exists()
    assert not (tmp_path / "home" / "plugins" / "plugin-state.json").exists()


def test_incompatible_version_is_rejected_before_download(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages", compatibility=">=99.0.0 <100.0.0")
    archive = _archive(package, tmp_path / "package.zip")
    index = _index(
        tmp_path,
        archive,
        compatibility=">=99.0.0 <100.0.0",
        digest=package_digest(package),
        download_url=(tmp_path / "missing.zip").as_uri(),
    )
    market = _marketplace(tmp_path, index)

    assert market.list_plugins()[0].latest_version is None
    with pytest.raises(MarketplaceCompatibilityError, match="不兼容"):
        market.install(PLUGIN_ID, "1.0.0", package_digest(package))
    assert not (tmp_path / "home" / "plugins" / PLUGIN_ID).exists()


def test_package_with_path_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "package.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "manifest.json",
            json.dumps(
                {
                    "id": PLUGIN_ID,
                    "name": "合成市场插件",
                    "version": "1.0.0",
                    "apiVersion": "1",
                    "compatibility": {"aureus": "*"},
                    "ui": {"entry": "entry.js", "host": "react", "permissions": []},
                }
            ),
        )
        bundle.writestr("entry.js", "export {};")
        bundle.writestr("../outside.js", "escape")
    index = _index(tmp_path, archive, digest=DIGEST)
    market = _marketplace(tmp_path, index)

    with pytest.raises(MarketplacePackageError, match="不安全路径"):
        market.install(PLUGIN_ID, "1.0.0", DIGEST)

    assert not (tmp_path / "outside.js").exists()
    assert not (tmp_path / "home" / "plugins" / PLUGIN_ID).exists()


def test_package_with_windows_device_name_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "package.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "manifest.json",
            json.dumps(
                {
                    "id": PLUGIN_ID,
                    "name": "合成市场插件",
                    "version": "1.0.0",
                    "apiVersion": "1",
                    "compatibility": {"aureus": "*"},
                    "ui": {"entry": "entry.js", "host": "react", "permissions": []},
                }
            ),
        )
        bundle.writestr("entry.js", "export {};")
        bundle.writestr("CON.js", "device")
    index = _index(tmp_path, archive, digest=DIGEST)
    market = _marketplace(tmp_path, index)

    with pytest.raises(MarketplacePackageError, match="不安全路径"):
        market.install(PLUGIN_ID, "1.0.0", DIGEST)


def test_package_permissions_must_match_index_preview(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages", backend_permissions=("storage",))
    archive = _archive(package, tmp_path / "package.zip")
    index = _index(
        tmp_path,
        archive,
        backend_permissions=("storage", "schedule"),
        digest=package_digest(package),
    )
    market = _marketplace(tmp_path, index)

    with pytest.raises(MarketplacePackageError, match="后端权限"):
        market.install(PLUGIN_ID, "1.0.0", package_digest(package))
    assert not (tmp_path / "home" / "plugins" / PLUGIN_ID).exists()


def test_update_replaces_package_and_keeps_disabled_state(tmp_path: Path) -> None:
    first = _package(tmp_path / "first", version="1.0.0")
    first_archive = _archive(first, tmp_path / "first.zip")
    index = _index(tmp_path, first_archive, digest=package_digest(first))
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", package_digest(first))
    state_file = PluginStateFile(tmp_path / "home" / "plugins", CLOCK)
    state_file.set_enabled(state_file.read()[PLUGIN_ID], False)

    second = _package(tmp_path / "second", version="1.1.0")
    second_archive = _archive(second, tmp_path / "second.zip")
    _index(
        tmp_path,
        second_archive,
        version="1.1.0",
        digest=package_digest(second),
    )

    result = market.install(PLUGIN_ID, "1.1.0", package_digest(second))

    assert result.updated is True
    assert result.enabled is False
    target = tmp_path / "home" / "plugins" / PLUGIN_ID
    assert (target / "entry.json").read_bytes() == (second / "entry.json").read_bytes()
    state = state_file.read()[PLUGIN_ID]
    assert state.manifest_version == "1.1.0"
    assert state.package_sha256 == package_digest(second)
    assert state.enabled is False


def test_newer_installed_version_is_not_offered_as_downgrade(tmp_path: Path) -> None:
    newer = _package(tmp_path / "newer", version="2.0.0")
    newer_archive = _archive(newer, tmp_path / "newer.zip")
    index = _index(tmp_path, newer_archive, version="2.0.0", digest=package_digest(newer))
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "2.0.0", package_digest(newer))

    older = _package(tmp_path / "older", version="1.0.0")
    older_archive = _archive(older, tmp_path / "older.zip")
    _index(tmp_path, older_archive, version="1.0.0", digest=package_digest(older))

    assert market.list_plugins()[0].update_available is False


def test_failed_update_restores_old_package_and_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _package(tmp_path / "first", version="1.0.0")
    first_archive = _archive(first, tmp_path / "first.zip")
    index = _index(tmp_path, first_archive, digest=package_digest(first))
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", package_digest(first))
    state_file = PluginStateFile(tmp_path / "home" / "plugins", CLOCK)
    before_state = state_file.read()[PLUGIN_ID]

    second = _package(tmp_path / "second", version="1.1.0")
    second_archive = _archive(second, tmp_path / "second.zip")
    _index(
        tmp_path,
        second_archive,
        version="1.1.0",
        digest=package_digest(second),
    )

    def fail_confirmation(*_args: object, **_kwargs: object) -> None:
        raise ValueError("synthetic state failure")

    monkeypatch.setattr(PluginStateFile, "record_verified_confirmation", fail_confirmation)
    with pytest.raises(MarketplaceError, match="已回滚"):
        market.install(PLUGIN_ID, "1.1.0", package_digest(second))

    target = tmp_path / "home" / "plugins" / PLUGIN_ID
    assert (target / "entry.json").read_bytes() == (first / "entry.json").read_bytes()
    assert state_file.read()[PLUGIN_ID] == before_state
    assert not list((tmp_path / "home" / "plugins").glob(f".{PLUGIN_ID}.backup-*"))


def test_download_failure_leaves_existing_package_untouched(tmp_path: Path) -> None:
    first = _package(tmp_path / "first", version="1.0.0")
    first_archive = _archive(first, tmp_path / "first.zip")
    index = _index(tmp_path, first_archive, digest=package_digest(first))
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", package_digest(first))

    second = _package(tmp_path / "second", version="1.1.0")
    _index(
        tmp_path,
        tmp_path / "missing.zip",
        version="1.1.0",
        digest=package_digest(second),
    )
    with pytest.raises(MarketplaceDownloadError):
        market.install(PLUGIN_ID, "1.1.0", package_digest(second))

    target = tmp_path / "home" / "plugins" / PLUGIN_ID
    assert (target / "entry.json").read_bytes() == (first / "entry.json").read_bytes()


def test_github_release_download_is_verified(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    payload = archive.read_bytes()
    digest = package_digest(package)
    index = _index(
        tmp_path,
        archive,
        digest=digest,
        download_url="https://github.com/example/releases/download/v1/package.zip",
        size=len(payload),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://github.com/example/releases/download/v1/package.zip"
        return httpx.Response(200, content=payload)

    market = _marketplace(tmp_path, index, http_transport=httpx.MockTransport(handler))
    market.install(PLUGIN_ID, "1.0.0", digest)

    assert (tmp_path / "home" / "plugins" / PLUGIN_ID / "entry.json").is_file()


def test_github_download_error_is_reported(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    index = _index(
        tmp_path,
        archive,
        digest=package_digest(package),
        download_url="https://github.com/example/releases/download/v1/package.zip",
    )
    market = _marketplace(
        tmp_path,
        index,
        http_transport=httpx.MockTransport(
            lambda _request: httpx.Response(500, content=b"server error")
        ),
    )

    with pytest.raises(MarketplaceDownloadError):
        market.install(PLUGIN_ID, "1.0.0", package_digest(package))


def test_uninstall_removes_files_authorization_and_plugin_data(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    digest = package_digest(package)
    index = _index(tmp_path, archive, digest=digest)
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", digest)
    data_file = tmp_path / "home" / "plugin-data" / PLUGIN_ID / "storage.json"
    data_file.parent.mkdir(parents=True)
    data_file.write_text('{"key": "value"}', encoding="utf-8")

    market.uninstall(PLUGIN_ID, digest)

    assert not (tmp_path / "home" / "plugins" / PLUGIN_ID).exists()
    assert PluginStateFile(tmp_path / "home" / "plugins", CLOCK).read() == {}
    assert not data_file.parent.exists()
    with pytest.raises(MarketplaceNotFoundError):
        market.uninstall(PLUGIN_ID, digest)


def test_uninstall_rejects_changed_package_and_builtin(tmp_path: Path) -> None:
    package = _package(tmp_path / "packages")
    archive = _archive(package, tmp_path / "package.zip")
    digest = package_digest(package)
    index = _index(tmp_path, archive, digest=digest)
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", digest)

    with pytest.raises(MarketplaceConflictError, match="已变化"):
        market.uninstall(PLUGIN_ID, "0" * 64)
    assert (tmp_path / "home" / "plugins" / PLUGIN_ID).is_dir()

    with pytest.raises(MarketplaceConflictError, match="内置插件"):
        market.uninstall("welcome-panel", digest)
    with pytest.raises(MarketplaceNotFoundError):
        market.uninstall("../outside", digest)


def test_new_invalid_description_does_not_replace_an_existing_market_package(
    tmp_path: Path,
) -> None:
    original = _package(tmp_path / "original")
    index = _index(
        tmp_path, _archive(original, tmp_path / "original.zip"), digest=package_digest(original)
    )
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", package_digest(original))
    plugins = tmp_path / "home" / "plugins"
    before = (plugins / "plugin-state.json").read_bytes()

    updated = _package(tmp_path / "invalid", version="1.1.0")
    (updated / "entry.json").write_bytes(
        b'{"schemaVersion":1,"commands":[{"id":"cmd","label":"go","action":{"kind":"run"}}]}'
    )
    archive = _archive(updated, tmp_path / "invalid.zip")
    _index(tmp_path, archive, version="1.1.0", digest=package_digest(updated))
    with pytest.raises(MarketplacePackageError, match=r"commands\[0\].action"):
        market.install(PLUGIN_ID, "1.1.0", package_digest(updated))
    assert package_digest(plugins / PLUGIN_ID) == package_digest(original)
    assert (plugins / "plugin-state.json").read_bytes() == before


def test_legacy_market_package_retains_backend_eligibility_without_executable_ui(
    tmp_path: Path,
) -> None:
    package = _package(tmp_path / "packages", backend_permissions=("storage",))
    manifest = json.loads((package / "manifest.json").read_bytes())
    manifest["ui"].update(host="react", entry="entry.js")
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (package / "entry.js").write_bytes(b"export {};")
    digest = package_digest(package)
    index = _index(
        tmp_path,
        _archive(package, tmp_path / "legacy.zip"),
        digest=digest,
        backend_permissions=("storage",),
    )
    market = _marketplace(tmp_path, index)
    market.install(PLUGIN_ID, "1.0.0", digest)
    installed = market.list_plugins()[0].installed
    assert installed and installed.trusted and installed.enabled
    inspection = inspect_plugin_package(tmp_path / "home" / "plugins" / PLUGIN_ID)
    assert inspection.digest == digest
    assert inspection.description is None and inspection.ui_error == "此插件界面需要适配"
