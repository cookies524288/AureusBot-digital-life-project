"""Exercise a synthetic installation with a simulated child and isolated Core."""

import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from websockets.asyncio.server import ServerConnection, serve

from aureus.common import AureusPaths, ManualClock, QQConfig, RuntimeConfig, load_runtime_config
from aureus.core import snowluma, snowluma_config, snowluma_windows
from aureus.core.runtime import open_core
from aureus.core.snowluma import SnowLuma
from aureus.core.snowluma_config import SnowLumaError, console_port, read_binding
from aureus.web.config_files import ConfigService
from tests.core.test_runtime import IDENTITY, START

ACCOUNT = "9000"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "外部程序" / "SnowLuma"
    (root / "config").mkdir(parents=True)
    (root / "node.exe").touch()
    (root / "index.mjs").touch()
    (root / "release.json").write_text('{"target":"win32-x64","version":"2.1.1"}')
    monkeypatch.setenv("AUREUS_SNOWLUMA_DIR", str(root))
    return root


@pytest.fixture
def paths(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    return paths


@pytest.fixture
def launch(monkeypatch: pytest.MonkeyPatch) -> Mock:
    child = Mock(pid=4242)
    child.poll.return_value = None
    launch = Mock(return_value=child)
    monkeypatch.setattr(snowluma, "subprocess", Mock(Popen=launch))
    monkeypatch.setattr(snowluma, "check_stopped", Mock())
    monkeypatch.setattr(
        snowluma, "listener_pid", lambda _port: child.pid if launch.called else None
    )
    return launch


def _account(root: Path, servers: list[object]) -> Path:
    profile = {
        "other": "保留",
        "networks": {"wsClients": [{"name": "custom"}], "wsServers": servers},
    }
    path = root / "config" / f"onebot_{ACCOUNT}.json"
    path.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
    return path


def _server(port: int = 55555) -> dict[str, object]:
    return {
        "host": "127.0.0.1",
        "port": port,
        "role": "Universal",
        "path": "/channel",
        "accessToken": "synthetic-auth",
    }


def test_persistent_switch_first_login_and_listener_added_once(
    paths: AureusPaths,
    root: Path,
    launch: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUREUS_KEY_EXAMPLE", "synthetic")
    monkeypatch.setenv("NODE_OPTIONS", "synthetic")
    generic = root / "config" / "onebot.json"
    generic.write_text("{}")
    manager = SnowLuma(paths, QQConfig())
    assert not manager.start().enabled and not launch.called
    status = manager.set_enabled(True)
    assert status.running and status.enabled and "登录" in status.message
    assert status.console_url == "http://127.0.0.1:5099/"
    assert not manager.status(local=False).console_url
    assert launch.call_args.args[0] == [root / "node.exe", "./index.mjs"]
    assert launch.call_args.kwargs["cwd"] == root
    assert not {"AUREUS_KEY_EXAMPLE", "NODE_OPTIONS"} & launch.call_args.kwargs["env"].keys()
    manager.set_enabled(True)
    launch.assert_called_once()
    foreign = {**_server(), "host": "192.0.2.1"}
    path = _account(root, [foreign])
    original = path.read_bytes()
    assert manager.status(local=True).restart_required
    assert path.read_bytes() == original and not list(path.parent.glob("*.bak"))
    manager.close()
    launch.return_value.terminate.assert_called_once()
    assert paths.snowluma_enabled_file.is_file()
    launch.reset_mock()
    manager = SnowLuma(paths, QQConfig(allowed_group_id="7"))
    qq = manager.start()
    assert qq.enabled and qq.account_id == ACCOUNT and qq.allowed_group_id == "7"
    assert not paths.runtime_config_file.exists()
    assert manager.can_connect()
    after = json.loads(path.read_bytes())
    assert after["other"] == "保留"
    assert after["networks"]["wsClients"] == [{"name": "custom"}]
    remote, local = after["networks"]["wsServers"]
    assert remote == foreign
    assert local["role"] == "Universal" and local["messageFormat"] == "array"
    assert local["reportSelfMessage"] is False and local["host"] == "127.0.0.1"
    assert qq.endpoint == f"ws://127.0.0.1:{local['port']}/"
    assert len(local["accessToken"]) >= 32
    assert local["accessToken"] not in repr(manager.binding)
    assert local["accessToken"] not in repr(manager.status(local=True))
    assert read_binding(root, QQConfig(), check_stopped=Mock()) is not None
    assert [f.read_bytes() for f in path.parent.glob("*.bak")] == [original]
    assert generic.read_text() == "{}"
    assert not manager.set_enabled(False).running
    assert not manager.can_connect() and not paths.snowluma_enabled_file.exists()
    manager.close()
    launch.return_value.terminate.assert_called_once()


@pytest.mark.parametrize("failure", ["changed", "backup", "replace", "running"])
def test_failed_addition_preserves_external_profile(
    root: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    path = _account(root, [])
    original = path.read_bytes()
    if failure == "backup":
        monkeypatch.setattr(snowluma_config, "NamedTemporaryFile", Mock(side_effect=OSError))
    if failure == "replace":
        monkeypatch.setattr(snowluma_config.os, "replace", Mock(side_effect=OSError))

    def check() -> None:
        if failure == "changed":
            path.write_bytes(original + b" ")
        if failure == "running":
            raise SnowLumaError("正在运行")

    with pytest.raises(SnowLumaError):
        read_binding(root, QQConfig(), check_stopped=check)
    assert path.read_bytes() == (original + b" " if failure == "changed" else original)


def test_manual_routes_and_multiple_accounts_are_never_rewritten(
    root: Path, paths: AureusPaths, launch: Mock
) -> None:
    paths.snowluma_enabled_file.touch()
    path = _account(root, [])
    (path.parent / "onebot_9001.json").write_bytes(path.read_bytes())
    manager = SnowLuma(paths, QQConfig())
    assert not manager.start().enabled
    assert "多个" in manager.status(local=True).message
    launch.assert_not_called()
    manual = QQConfig(enabled=True, account_id="9001", endpoint="ws://localhost:5600")
    manager = SnowLuma(paths, manual)
    assert manager.start() is manual and manager.binding is None
    assert "手动" in manager.status(local=True).message
    manager.close()
    assert not list(path.parent.glob("*.bak"))


def test_no_ownership_for_another_process_or_an_exited_child(
    root: Path,
    paths: AureusPaths,
    launch: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths.snowluma_enabled_file.touch()
    _account(root, [_server()])
    manager = SnowLuma(paths, QQConfig())
    assert manager.start().enabled
    monkeypatch.setattr(snowluma, "listener_pid", lambda _: 43)
    assert not manager.can_connect() and not manager.status(local=True).console_url
    launch.return_value.poll.return_value = 1
    assert "已退出" in manager.status(local=True).message
    manager.close()
    launch.return_value.terminate.assert_not_called()


@pytest.mark.parametrize("change", ["account", "port", "credential"])
def test_changed_profile_never_reuses_old_handshake(
    root: Path, paths: AureusPaths, launch: Mock, change: str
) -> None:
    paths.snowluma_enabled_file.touch()
    path = _account(root, [_server()])
    manager = SnowLuma(paths, QQConfig())
    assert manager.start().enabled and manager.can_connect()
    manager.set_enabled(False)
    launch.reset_mock()
    if change == "account":
        path.rename(path.parent / "onebot_9001.json")
    elif change == "port":
        _account(root, [_server(59998)])
    else:
        _account(root, [{**_server(), "accessToken": "synthetic-rotation"}])
    status = manager.set_enabled(True)
    assert status.running and status.restart_required and not manager.can_connect()
    manager.close()


def test_invalid_or_ambiguous_settings_never_launch(
    root: Path, paths: AureusPaths, launch: Mock
) -> None:
    manager = SnowLuma(paths, QQConfig())
    path = _account(root, [_server(), _server(50057)])
    with pytest.raises(SnowLumaError, match="多个"):
        manager.set_enabled(True)
    path.write_text('{"networks":{},"networks":{}}')
    with pytest.raises(SnowLumaError, match="重复字段"):
        manager.set_enabled(True)
    (path.parent / "runtime.json").write_text('{"webuiHost":"0.0.0.0"}')
    with pytest.raises(SnowLumaError, match="回环地址"):
        manager.set_enabled(True)
    (root / "release.json").write_text('{"target":"wrong"}')
    with pytest.raises(SnowLumaError, match="版本"):
        console_port(root)
    assert not paths.snowluma_enabled_file.exists()
    launch.assert_not_called()


def test_saving_qq_policy_never_materializes_the_discovered_route(
    paths: AureusPaths, root: Path, launch: Mock
) -> None:
    paths.snowluma_enabled_file.touch()
    _account(root, [_server()])
    manager = SnowLuma(paths, QQConfig())
    active = manager.start()
    assert active.enabled
    service = ConfigService(paths, RuntimeConfig(qq=active))
    service.write_runtime({"qq": {"friend_request_mode": "manual"}})
    assert load_runtime_config(paths).qq == QQConfig(friend_request_mode="manual")
    manager.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows TCP ownership")
def test_windows_loopback_pid_and_external_conflict(root: Path) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert snowluma_windows.listener_pid(port) == os.getpid()
        with pytest.raises(SnowLumaError, match="端口"):
            snowluma_windows.check_stopped(root, port)


@pytest.mark.asyncio
@pytest.mark.qq_integration
async def test_managed_login_rechecks_account_and_disabling_blocks_reconnect(
    root: Path, paths: AureusPaths, launch: Mock
) -> None:
    attempts = []

    async def handle(remote: ServerConnection) -> None:
        request = json.loads(await remote.recv())
        assert request["action"] == "get_login_info"
        assert remote.request and remote.request.headers["Authorization"] == "Bearer synthetic-auth"
        assert remote.request.path.startswith("/channel?")
        attempts.append(remote)
        user_id = "9010" if len(attempts) == 1 else ACCOUNT
        await remote.send(
            json.dumps(
                {
                    "status": "ok",
                    "retcode": 0,
                    "echo": request["echo"],
                    "data": {"user_id": user_id},
                }
            )
        )
        await remote.wait_closed()

    async with asyncio.timeout(15), serve(handle, "127.0.0.1", 0) as server:
        path = _account(root, [_server(server.sockets[0].getsockname()[1])])
        before = path.read_bytes()
        paths.snowluma_enabled_file.touch()
        paths.runtime_config_file.write_text(
            '[qq]\nreconnect_seconds=0.04\nallowed_group_id="70"\n'
        )
        with open_core(paths, clock=ManualClock(START), fake_organs=True) as core:
            assert core.qq and core.snowluma
            assert core.settings.runtime.qq.allowed_group_id == "70"
            async with core.qq as qq:
                while qq.status()["last_error"] != "account_mismatch":
                    await asyncio.sleep(0.002)
                assert not qq.status()["connected"]
                while not qq.status()["connected"]:
                    await asyncio.sleep(0.002)
                assert len(attempts) == 2
                await asyncio.to_thread(core.snowluma.set_enabled, False)
                await attempts[-1].close()
                await asyncio.sleep(0.12)
                assert not qq.status()["connected"] and len(attempts) == 2
        assert path.read_bytes() == before and not list(path.parent.glob("*.bak"))
