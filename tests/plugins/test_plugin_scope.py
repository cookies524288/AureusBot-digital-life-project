"""D276 scope 与 manifest 后端字段的拒绝路径。"""

import json
from pathlib import Path

import pytest

from aureus.common.plugin_manifest import inspect_plugin
from aureus.common.plugin_scope import (
    PluginPermissions,
    PluginScopeError,
    parse_scope,
    validate_http_url,
)
from tests.plugins.helpers import write_package


def test_first_four_capability_scopes_are_accepted() -> None:
    permissions = PluginPermissions.parse(["storage", "schedule", "http:api.example.test", "model"])
    assert permissions.allows("storage")
    assert permissions.allows("schedule")
    assert permissions.allows("http")
    assert permissions.allows("model")
    assert permissions.http_hosts() == frozenset({"api.example.test"})


@pytest.mark.parametrize(
    "scope",
    [
        "",
        "filesystem",
        "storage:*",
        "http:",
        "http:*.example.test",
        "http:localhost",
        "http:127.0.0.1",
        "http:192.168.1.1",
        "http:api.example.test:0",
        "http:api.example.test:99999",
        "http:api.example.test/path",
        " http:api.example.test",
    ],
)
def test_unknown_wildcard_private_or_ambiguous_scopes_are_rejected(scope: str) -> None:
    with pytest.raises(PluginScopeError):
        parse_scope(scope)


def test_http_url_must_match_domain_and_effective_port() -> None:
    permissions = PluginPermissions.parse(["http:api.example.test"])
    assert validate_http_url("https://api.example.test/data?q=1", permissions).host == (
        "api.example.test"
    )
    with pytest.raises(PluginScopeError):
        validate_http_url("https://other.example.test/data", permissions)
    with pytest.raises(PluginScopeError):
        validate_http_url("https://api.example.test:8443/data", permissions)
    with pytest.raises(PluginScopeError):
        validate_http_url("http://127.0.0.1/data", permissions)


def test_manifest_backend_entry_and_scope_are_validated(tmp_path: Path) -> None:
    package = write_package(
        tmp_path,
        "synthetic-backend",
        "def activate(context):\n    pass\n",
        ["storage", "http:api.example.test"],
    )
    manifest, compatible, _digest = inspect_plugin(package)
    assert compatible is True
    assert manifest.backend is not None
    assert manifest.backend.entry == "backend.py"

    (package / "manifest.json").write_text(
        (package / "manifest.json")
        .read_text(encoding="utf-8")
        .replace('"http:api.example.test"', '"filesystem"'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="未知的插件权限"):
        inspect_plugin(package)


def test_manifest_backend_rejects_escape_and_unsupported_api_version(tmp_path: Path) -> None:
    package = write_package(
        tmp_path,
        "synthetic-backend",
        "def activate(context):\n    pass\n",
        ["storage"],
    )
    manifest_path = package / "manifest.json"
    original = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        original.replace('"entry": "backend.py"', '"entry": "../backend.py"'),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="包内"):
        inspect_plugin(package)
    manifest = json.loads(original)
    manifest["backend"]["apiVersion"] = "2"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="后端 API 版本"):
        inspect_plugin(package)
