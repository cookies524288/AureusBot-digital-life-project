"""worker 监管器：真实子进程、回环地址、一次性令牌、重启和不可恢复失败。"""

import sys
import time
from pathlib import Path
from threading import Event

import httpx
import pytest
from loguru import logger

from aureus.host import supervisor as supervisor_module
from aureus.host.config import HostConfig
from aureus.host.supervisor import WorkerSupervisor

FAKE_WORKER = Path(__file__).with_name("fake_worker.py")


def make_supervisor(home: Path, *, mode: str = "ready") -> WorkerSupervisor:
    home.mkdir(parents=True, exist_ok=True)
    (home / "fake-worker-mode.txt").write_text(mode, encoding="utf-8")
    config = HostConfig(
        public_host="127.0.0.1",
        public_port=28976,
        worker_command=(sys.executable, str(FAKE_WORKER)),
        token="synthetic-internal-token",
        startup_timeout=8.0,
    )
    return WorkerSupervisor(config, home=home)


def wait_until(predicate, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("等待条件超时")


def test_host_worker_startup_and_token(tmp_path: Path) -> None:
    supervisor = make_supervisor(tmp_path)
    try:
        supervisor.start()
        assert supervisor.health.state == "ready"
        assert supervisor.health.version == "fake-1"
        assert supervisor.health.schema_version == "fake-schema"
        assert supervisor.health.scheduler == "ready"
        assert supervisor.health.restarts == 0
        assert supervisor.worker_url is not None
        assert supervisor.worker_url.startswith("http://127.0.0.1:")

        direct = httpx.get(f"{supervisor.worker_url}/api/echo", trust_env=False, timeout=2)
        assert direct.status_code == 403
        allowed = httpx.get(
            f"{supervisor.worker_url}/api/echo",
            headers={"X-Aureus-Host-Token": supervisor.token},
            trust_env=False,
            timeout=2,
        )
        assert allowed.status_code == 200
        assert allowed.json()["has_internal_token"] is True
    finally:
        assert supervisor.stop(timeout=8)
    assert supervisor.health.state == "stopped"


def test_stop_during_restart_spawn_reaps_late_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    supervisor = make_supervisor(tmp_path)
    spawn = supervisor._process_factory
    spawning, release = Event(), Event()
    processes = []

    def pause_factory(command, environment):
        if processes:
            spawning.set()
            assert release.wait(6)
        process = spawn(command, environment)
        processes.append(process)
        return process

    monkeypatch.setattr(supervisor, "_process_factory", pause_factory)
    try:
        supervisor.start()
        supervisor.restart()
        assert spawning.wait(4)
        monkeypatch.setattr(supervisor_module, "_PROCESS_EXIT_TIMEOUT_SECONDS", 0.1)
        stopped_in_time = supervisor.stop(timeout=0.1)
        release.set()
        wait_until(lambda: len(processes) == 2, timeout=4)
        wait_until(lambda: processes[1].poll() is not None, timeout=4)
        assert not stopped_in_time
        assert supervisor.health.state == "stopped"
    finally:
        release.set()
        supervisor.stop(timeout=2)
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(2)


def test_worker_crash_restart_and_migration_failure(tmp_path: Path) -> None:
    crashing = make_supervisor(tmp_path / "crash", mode="crash-once")
    messages: list[str] = []
    sink = logger.add(messages.append, format="{message}", level="INFO")
    try:
        crashing.start()
        wait_until(
            lambda: crashing.health.state == "ready" and crashing.health.version == "fake-2",
            timeout=12,
        )
        assert crashing.health.error is None
        assert crashing.health.restarts == 1
    finally:
        crashing.stop(timeout=8)
        logger.remove(sink)
    assert any(
        "worker 重启完成 role=worker" in message and "restart_count=1" in message
        for message in messages
    )

    fatal = make_supervisor(tmp_path / "fatal", mode="fatal-migration")
    fatal.start()
    try:
        assert fatal.health.state == "failed"
        assert fatal.health.error is not None
        assert "数据库迁移失败" in fatal.health.error
        time.sleep(0.5)
        assert (tmp_path / "fatal" / "fake-worker-starts.txt").read_text(encoding="utf-8") == "1"
    finally:
        fatal.stop(timeout=3)


def test_backoff_is_one_two_four_and_capped(tmp_path: Path) -> None:
    assert [supervisor_module._backoff_delay(crashes) for crashes in range(1, 11)] == [
        1,
        2,
        4,
        8,
        16,
        30,
        30,
        30,
        30,
        30,
    ]


def test_bind_failure_retries_a_small_number_then_stops(tmp_path: Path) -> None:
    supervisor = make_supervisor(tmp_path, mode="bind-fail")
    supervisor.start()
    try:
        assert supervisor.health.state == "failed"
        assert (tmp_path / "fake-worker-starts.txt").read_text(encoding="utf-8") == "3"
    finally:
        supervisor.stop(timeout=2)


def test_five_rapid_crashes_stop_automatic_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(supervisor_module, "_BACKOFF_BASE_SECONDS", 0.01)
    monkeypatch.setattr(supervisor_module, "_BACKOFF_CAP_SECONDS", 0.01)
    supervisor = make_supervisor(tmp_path, mode="crash-always")
    supervisor.start()
    try:
        wait_until(lambda: supervisor.health.state == "failed", timeout=20)
        assert supervisor.health.error is not None
        assert "连续异常退出 5 次" in supervisor.health.error
        assert (tmp_path / "fake-worker-starts.txt").read_text(encoding="utf-8") == "5"
    finally:
        supervisor.stop(timeout=2)


@pytest.mark.parametrize("mode", ["fatal-config", "fatal-database"])
def test_unrecoverable_startup_errors_are_not_retried(tmp_path: Path, mode: str) -> None:
    supervisor = make_supervisor(tmp_path, mode=mode)
    supervisor.start()
    try:
        assert supervisor.health.state == "failed"
        assert supervisor.health.error
        assert (tmp_path / "fake-worker-starts.txt").read_text(encoding="utf-8") == "1"
    finally:
        supervisor.stop(timeout=2)
