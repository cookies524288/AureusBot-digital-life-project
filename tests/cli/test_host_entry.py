"""host 入口、单实例、迁移、关停和 chat 统一运行时。"""

import argparse
import ipaddress
import socket
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from loguru import logger

from aureus.cli.chat_command import run_chat_command
from aureus.cli.host import HostRuntime, _open_existing, run_chat_host, run_host
from aureus.common import AureusPaths
from aureus.common.logging_setup import LOG_FILE_NAME
from aureus.host.config import load_host_config
from aureus.identity import IdentityService
from aureus.timeline import TimelineDatabase, TimelineQuery

IDENTITY = """\
[facts]
name = "测试助手"
birthday = "2008-01-01"

[user]
name = "测试用户"

[persona]
immutable = "你是一个测试用的数字生命。"
"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def make_home(tmp_path: Path, *, web_enabled: bool = True) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    port = free_port()
    paths.runtime_config_file.write_text(
        "[heartbeat]\n"
        "tick_interval_seconds = 1.0\n"
        "[web]\n"
        f"enabled = {'true' if web_enabled else 'false'}\n"
        f"port = {port}\n",
        encoding="utf-8",
    )
    return paths


def test_host_config_reads_only_web(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    paths.identity_file.write_bytes(b"\xff\xfe broken identity")
    paths.vault_file.write_bytes(b"not a vault")
    paths.master_key_file.write_bytes(b"not a key")
    config = load_host_config(paths.home, token="synthetic-worker-token")
    assert config.public_port > 0
    assert config.allow_remote is False
    assert config.token == "synthetic-worker-token"


def test_host_worker_startup_and_token(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    try:
        runtime.start(tray=True, opening_browser=False, require_public=True)
        assert runtime.supervisor.health.state == "ready", runtime.supervisor.health.error
        response = httpx.get(f"{runtime.public_url}/api/health", trust_env=False, timeout=5)
        assert response.status_code == 200
        public_health = response.json()
        assert public_health["status"] == "ready"
        assert public_health["role"] == "host"
        assert public_health["worker"] == "ready"
        assert public_health["schema_version"]
        assert public_health["scheduler"] == "ready"
        assert public_health["error"] is None
        assert config.token not in response.text
        durations: list[float] = []
        for _ in range(30):
            started = time.perf_counter()
            assert (
                httpx.get(
                    f"{runtime.public_url}/api/health",
                    trust_env=False,
                    timeout=5,
                ).status_code
                == 200
            )
            durations.append(time.perf_counter() - started)
        assert sorted(durations)[int(len(durations) * 0.95) - 1] < 0.05
        assert runtime.supervisor.worker_url is not None
        direct = httpx.get(
            f"{runtime.supervisor.worker_url}/api/health",
            trust_env=False,
            timeout=2,
        )
        assert direct.status_code == 403
        internal_health = httpx.get(
            f"{runtime.supervisor.worker_url}/api/health",
            headers={"X-Aureus-Host-Token": runtime.supervisor.token},
            trust_env=False,
            timeout=2,
        )
        assert internal_health.status_code == 200
        worker_health = internal_health.json()
        assert worker_health["role"] == "worker"
        assert worker_health["state"] == "ready"
        assert worker_health["schema_version"] == public_health["schema_version"]
        assert worker_health["scheduler"] == "ready"
        assert set(worker_health["queue"]) >= {"length", "failed", "queued", "running"}
        assert worker_health["read_models"]["count"] >= 1
        assert config.token not in internal_health.text
        internal_root = httpx.get(
            f"{runtime.supervisor.worker_url}/",
            headers={"X-Aureus-Host-Token": runtime.supervisor.token},
            trust_env=False,
            timeout=2,
        )
        assert internal_root.status_code == 404
        port = urlsplit(runtime.supervisor.worker_url).port
        assert port is not None
        external_addresses = [
            address
            for address in socket.gethostbyname_ex(socket.gethostname())[2]
            if not ipaddress.ip_address(address).is_loopback
        ]
        for address in external_addresses:
            with pytest.raises(OSError):
                socket.create_connection((address, port), timeout=0.5)
    finally:
        runtime.stop()


def test_single_instance_host_worker(tmp_path: Path, capsys) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    try:
        runtime.start(tray=True, opening_browser=False, require_public=True)
        assert _open_existing(paths, tray=True) is True
        output = capsys.readouterr().out
        assert "AUREUS_WEB_ATTACH=" in output
        assert runtime.public_url in output
    finally:
        runtime.stop()


def test_second_host_attaches_without_starting_worker(tmp_path: Path, monkeypatch) -> None:
    paths = make_home(tmp_path)
    monkeypatch.setattr("aureus.cli.host._open_existing", lambda _paths, *, tray: True)

    def forbidden_runtime(*args, **kwargs):
        raise AssertionError("已有实例时不能再创建 host/worker 运行时")

    monkeypatch.setattr("aureus.cli.host.HostRuntime", forbidden_runtime)
    assert (
        run_host(
            paths,
            fake_organs=True,
            tray=True,
            opening_browser=False,
            owner_pid=None,
        )
        == 0
    )


def test_worker_migration_before_ready(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    try:
        runtime.start(tray=True, opening_browser=False, require_public=True)
        assert runtime.supervisor.health.state == "ready", runtime.supervisor.health.error
        assert paths.database_file.is_file()
        with sqlite3.connect(paths.database_file) as connection:
            version = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        assert version is not None and version[0]
        timeline = TimelineDatabase(paths.database_file)
        timeline.open()
        timeline.close()
    finally:
        runtime.stop()


def test_graceful_shutdown_host_worker(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    runtime.start(tray=True, opening_browser=False, require_public=True)
    runtime.stop()
    assert runtime.supervisor.health.state == "stopped"
    with IdentityService(paths).acquire_lock():
        pass
    timeline = TimelineDatabase(paths.database_file)
    timeline.open()
    try:
        records = list(timeline.query(TimelineQuery()))
    finally:
        timeline.close()
    assert records[-1].event_type == "shut_down"
    try:
        httpx.get(runtime.public_url, trust_env=False, timeout=1)
    except httpx.HTTPError:
        pass
    else:
        raise AssertionError("公开端口在 host 停止后仍然可连接")


def test_host_worker_lifecycle_logs(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}", level="INFO")
    try:
        runtime.start(tray=True, opening_browser=False, require_public=True)
    finally:
        runtime.stop()
        logger.remove(sink)
    assert any("host 就绪 role=host" in message for message in messages)
    assert any("host 停止 role=host" in message for message in messages)
    worker_log = (paths.log_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert "迁移开始 role=worker" in worker_log
    assert "迁移完成 role=worker" in worker_log
    assert "worker 启动 role=worker" in worker_log
    assert "worker 已关闭 role=worker" in worker_log


def test_run_host_writes_lifecycle_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = make_home(tmp_path)
    monkeypatch.setattr("aureus.cli.host._wait_for_host_exit", lambda _runtime: False)
    assert (
        run_host(
            paths,
            fake_organs=True,
            tray=True,
            opening_browser=False,
            owner_pid=None,
        )
        == 0
    )
    text = (paths.log_dir / "host.log").read_text(encoding="utf-8")
    assert "host 就绪 role=host" in text
    assert "host 停止 role=host" in text


def test_chat_uses_host_worker(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    replies = threading.Event()
    lines = iter(["你好呀", "/quit"])

    def read_line() -> str:
        line = next(lines, "")
        if line == "/quit":
            assert replies.wait(timeout=15)
        return line

    output: list[str] = []

    def write_line(line: str) -> None:
        output.append(line)
        if line.startswith("测试助手："):
            replies.set()

    args = argparse.Namespace(fake=True)
    assert run_chat_command(args, paths, read_line, write_line) == 0
    assert output[-1] == "已关闭。"
    timeline = TimelineDatabase(paths.database_file)
    timeline.open()
    try:
        records = list(timeline.query(TimelineQuery()))
    finally:
        timeline.close()
    assert sum(record.event_type == "shut_down" for record in records) == 1


def test_chat_attaches_existing_host(tmp_path: Path) -> None:
    paths = make_home(tmp_path)
    config = load_host_config(paths.home)
    runtime = HostRuntime(paths, config, fake_organs=True)
    runtime.start(tray=True, opening_browser=False, require_public=True)
    replies = threading.Event()
    lines = iter(["来自已有实例", "/quit"])

    def read_line() -> str:
        line = next(lines, "")
        if line == "/quit":
            assert replies.wait(timeout=15)
        return line

    output: list[str] = []

    def write_line(line: str) -> None:
        output.append(line)
        if line.startswith("测试助手："):
            replies.set()

    try:
        assert (
            run_chat_host(
                paths,
                fake_organs=True,
                read_line=read_line,
                write_line=write_line,
            )
            == 0
        )
        assert any(line.startswith("测试助手：") for line in output)
        assert runtime.supervisor.stopped.wait(5)
    finally:
        runtime.stop()
