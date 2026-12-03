"""storage/http/model 能力必须经过宿主中介和权限检查。"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import httpx
import pytest

from aureus.common import AureusPaths
from aureus.common.plugin_scope import PluginPermissions
from aureus.organs import CallPurpose, OrganRequest, OrganResponse
from aureus.plugins.errors import (
    PluginBackendError,
    PluginCapabilityError,
    PluginResourceLimitError,
)
from aureus.plugins.http import MAX_RESPONSE_BYTES, PluginHttpClient
from aureus.plugins.model import PluginModelBridge
from aureus.plugins.schedule import PluginScheduler
from aureus.plugins.storage import PluginStorage
from aureus.safety.errors import BudgetExceededError
from tests.plugins.helpers import (
    confirm,
    install_user_plugin,
    make_host,
    storage_path,
    write_package,
)


def _paths(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    return paths


def test_in_process_plugin_uses_storage_http_and_model_mediators(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    builtin = tmp_path / "builtin"
    write_package(
        builtin,
        "official-capabilities",
        """
def activate(context):
    context.storage.set("storage", "ok")
    response = context.http.get("https://api.example.test/data")
    context.storage.set("http_status", response["status"])
    result = context.model.call("replyer", "hello", system_context="ctx")
    context.storage.set("model", result["suggestion"])
""",
        ["storage", "http:api.example.test", "model"],
    )
    requests: list[OrganRequest] = []

    def model_caller(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, "宿主模型回复")

    def http_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.example.test/data"
        return httpx.Response(200, text="ok")

    host = make_host(
        paths,
        builtin_dir=builtin,
        builtin_ids=frozenset({"official-capabilities"}),
        http_transport=httpx.MockTransport(http_handler),
        model_caller=model_caller,
    )
    try:
        host.start()
        assert host.wait_until_settled(5)
        data = json.loads(storage_path(paths, "official-capabilities").read_text(encoding="utf-8"))
        assert data == {"http_status": 200, "model": "宿主模型回复", "storage": "ok"}
        assert len(requests) == 1
        assert requests[0].organ_id == "replyer"
        assert requests[0].purpose is CallPurpose.OPTIONAL
    finally:
        host.close()


def test_missing_http_scope_is_rejected_before_network(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    builtin = tmp_path / "builtin"
    write_package(
        builtin,
        "official-no-http",
        """
def activate(context):
    try:
        context.http.get("https://api.example.test/data")
    except Exception as error:
        context.storage.set("error", str(error))
""",
        ["storage"],
    )
    host = make_host(
        paths,
        builtin_dir=builtin,
        builtin_ids=frozenset({"official-no-http"}),
        http_transport=httpx.MockTransport(
            lambda _request: pytest.fail("没有 http scope 时不应发出网络请求")
        ),
    )
    try:
        host.start()
        assert host.wait_until_settled(5)
        data = json.loads(storage_path(paths, "official-no-http").read_text(encoding="utf-8"))
        assert "http" in str(data["error"])
    finally:
        host.close()


def test_model_budget_rejection_reaches_plugin(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    builtin = tmp_path / "builtin"
    write_package(
        builtin,
        "official-budget",
        """
def activate(context):
    try:
        context.model.call("replyer", "hello")
    except Exception as error:
        context.storage.set("error", str(error))
""",
        ["storage", "model"],
    )

    def reject(_request: OrganRequest) -> OrganResponse:
        raise BudgetExceededError("replyer", "本月预算已用完")

    host = make_host(
        paths,
        builtin_dir=builtin,
        builtin_ids=frozenset({"official-budget"}),
        model_caller=reject,
    )
    try:
        host.start()
        assert host.wait_until_settled(5)
        data = json.loads(storage_path(paths, "official-budget").read_text(encoding="utf-8"))
        assert "本月预算已用完" in str(data["error"])
    finally:
        host.close()


def test_storage_namespaces_are_isolated(tmp_path: Path) -> None:
    root = tmp_path / "plugin-data"
    first = PluginStorage(root, "first")
    second = PluginStorage(root, "second")
    first.set("shared", "one")
    second.set("shared", "two")
    assert first.get("shared") == "one"
    assert second.get("shared") == "two"
    assert first.keys() == ["shared"]
    assert second.delete("shared") is True
    assert second.get("shared") is None
    with pytest.raises(PluginBackendError, match="JSON"):
        first.set("bad", object())


def test_schedule_handle_cannot_cancel_another_plugin() -> None:
    scheduler = PluginScheduler()
    scheduler.start(lambda _plugin_id, _token: None)
    try:
        handle = scheduler.register("first", "token", delay_seconds=60)
        assert scheduler.cancel(handle, plugin_id="second") is False
        assert scheduler.cancel(handle, plugin_id="first") is True
    finally:
        scheduler.stop()


def test_user_subprocess_calls_http_and_model_through_ipc(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-ipc-capabilities",
        """
def activate(context):
    response = context.http.post(
        "https://api.example.test/data",
        json={"hello": "world"},
    )
    model = context.model.call("replyer", "来自子进程")
    context.storage.set("status", response["status"])
    context.storage.set("model", model["suggestion"])
""",
        ["storage", "http:api.example.test", "model"],
    )
    confirm(paths, "synthetic-ipc-capabilities")

    def http_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.content == b'{"hello": "world"}'
        return httpx.Response(201, text="created")

    host = make_host(
        paths,
        http_transport=httpx.MockTransport(http_handler),
        model_caller=lambda request: OrganResponse(request.organ_id, "IPC 模型回复"),
    )
    try:
        host.start()
        assert host.wait_until_settled(5)
        data = json.loads(
            storage_path(paths, "synthetic-ipc-capabilities").read_text(encoding="utf-8")
        )
        assert data == {"model": "IPC 模型回复", "status": 201}
    finally:
        host.close()


def test_user_subprocess_does_not_inherit_data_root_or_key_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-env",
        """
import os

def activate(context):
    context.storage.set("home", os.environ.get("AUREUS_HOME"))
    context.storage.set("key", os.environ.get("AUREUS_KEY_FAKE"))
""",
        ["storage"],
    )
    confirm(paths, "synthetic-env")
    monkeypatch.setenv("AUREUS_HOME", "synthetic-private-home")
    monkeypatch.setenv("AUREUS_KEY_FAKE", "synthetic-secret")
    host = make_host(paths)
    try:
        host.start()
        assert host.wait_until_settled(5)
        data = json.loads(storage_path(paths, "synthetic-env").read_text(encoding="utf-8"))
        assert data == {"home": None, "key": None}
    finally:
        host.close()


def test_http_client_enforces_private_target_and_response_size() -> None:
    permissions = PluginPermissions.parse(["http:api.example.test"])
    client = PluginHttpClient(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1))
        )
    )
    try:
        with pytest.raises(PluginCapabilityError):
            client.request(permissions, "GET", "https://127.0.0.1/data")
        with pytest.raises(PluginResourceLimitError):
            client.request(permissions, "GET", "https://api.example.test/data")
    finally:
        client.close()


def test_http_client_reports_unencodable_header_as_capability_error() -> None:
    permissions = PluginPermissions.parse(["http:api.example.test"])
    client = PluginHttpClient(transport=httpx.MockTransport(lambda _: pytest.fail("不应发出请求")))
    try:
        with pytest.raises(PluginCapabilityError, match="HTTP 请求头无效"):
            client.request(
                permissions, "GET", "https://api.example.test/data", headers={"X-Label": "示例"}
            )
    finally:
        client.close()


def test_model_bridge_runs_gateway_call_on_bound_loop() -> None:
    class FakeGateway:
        def __init__(self) -> None:
            self.requests: list[OrganRequest] = []

        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            return OrganResponse(request.organ_id, "网关回复")

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    gateway = FakeGateway()
    bridge = PluginModelBridge(gateway)
    bridge.bind_loop(loop)
    try:
        result = bridge.call("replyer", "hello")
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=2)
        loop.close()
    assert result == {"suggestion": "网关回复", "confidence": 0.5}
    assert len(gateway.requests) == 1
    assert gateway.requests[0].purpose is CallPurpose.OPTIONAL
