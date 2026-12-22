"""D275 混合进程、生命周期和故障隔离。"""

from __future__ import annotations

import json
import os
import time
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread

import pytest

from aureus.common import AureusPaths
from aureus.common.plugin_state import PluginStateFile, package_digest
from aureus.plugins import PluginRestartPolicy, PluginTimeouts
from aureus.plugins.errors import PluginBackendError
from aureus.plugins.runtime import LocalPluginRuntime
from tests.plugins.helpers import (
    HOST_TIMEOUTS,
    confirm,
    install_user_plugin,
    make_host,
    storage_path,
    write_package,
)


def test_plugin_lifecycle_defaults_and_restart_cap() -> None:
    assert PluginTimeouts() == PluginTimeouts(startup=5.0, callback=10.0, deactivate=2.0)
    policy = PluginRestartPolicy()
    assert policy.limit == 2
    assert [policy.delay_seconds(n) for n in (1, 2, 5, 6, 7)] == [1, 2, 16, 30, 30]
    capped = PluginRestartPolicy(limit=3, backoff_seconds=0.5, max_backoff_seconds=0.75)
    assert [capped.delay_seconds(n) for n in (1, 2, 3)] == [0.5, 0.75, 0.75]


def test_plugin_restart_limit_rejects_negative_counts() -> None:
    with pytest.raises(ValueError, match="插件重启次数不能为负数。"):
        PluginRestartPolicy(limit=-1)


@pytest.mark.parametrize("seconds", [0.0, -1.0])
def test_plugin_restart_backoff_requires_positive_intervals(seconds: float) -> None:
    with pytest.raises(ValueError, match="插件重启退避必须大于 0。"):
        PluginRestartPolicy(backoff_seconds=seconds)
    with pytest.raises(ValueError, match="插件重启退避必须大于 0。"):
        PluginRestartPolicy(max_backoff_seconds=seconds)


def _paths(tmp_path: Path) -> AureusPaths:
    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    return paths


def _read_storage(paths: AureusPaths, plugin_id: str) -> dict[str, object]:
    return json.loads(storage_path(paths, plugin_id).read_text(encoding="utf-8"))


@pytest.mark.parametrize("already_running", [False, True])
def test_scheduled_callback_belongs_to_original_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, already_running: bool
) -> None:
    paths = _paths(tmp_path)
    builtin = tmp_path / "builtin"
    plugin_id = "official-timer"
    write_package(
        builtin,
        plugin_id,
        "def activate(context):\n    context.schedule.after(60, lambda: None)\n",
        ["schedule"],
    )
    host = make_host(paths, builtin_dir=builtin, builtin_ids=frozenset({plugin_id}))
    started, release = Event(), Event()

    def fail_late(_token: str) -> None:
        started.set()
        assert release.wait(3)
        raise RuntimeError("late callback")

    host.start()
    try:
        assert host.wait_until_settled(3)
        old = host._records[plugin_id].runtime
        assert isinstance(old, LocalPluginRuntime)
        monkeypatch.setattr(old, "invoke_callback", fail_late)
        job = next(iter(host._scheduler._jobs.values()))
        callback = host._scheduler._callback
        assert callback is not None
        worker = Thread(target=host._scheduler._fire, args=(callback, job))
        if already_running:
            worker.start()
            assert started.wait(2)
        host.disable(plugin_id)
        assert host.enable(plugin_id)
        current = host._records[plugin_id].runtime
        assert current is not old
        invoked = Event()
        monkeypatch.setattr(current, "invoke_callback", lambda _token: invoked.set())
        release.set()
        if not already_running:
            worker.start()
        worker.join(2)
        assert not worker.is_alive()
        status = host.status_for(plugin_id)
        assert status is not None and status.state == "running" and not invoked.is_set()
        with pytest.raises(PluginBackendError):
            old._caller.call("schedule.register", {"token": "retired", "delay_seconds": 60})
        active_job = next(iter(host._scheduler._jobs.values()))
        host._scheduler._fire(callback, active_job)
        assert invoked.is_set()
    finally:
        release.set()
        host.close()


@pytest.mark.parametrize("isolated", [False, True])
def test_official_backend_runs_in_worker_process_and_stops_cleanly(
    tmp_path: Path, isolated: bool
) -> None:
    paths = _paths(tmp_path)
    data = AureusPaths(tmp_path / "isolated") if isolated else paths
    host = make_host(paths, plugin_data_dir=data.plugin_data_dir if isolated else None)
    try:
        host.start()
        assert host.wait_until_settled(5)
        status = host.status_for("welcome-panel")
        assert status is not None
        assert status.state == "running"
        assert status.pid is None
        assert _read_storage(data, "welcome-panel")["status"] == "active"
    finally:
        host.close()
    assert _read_storage(data, "welcome-panel")["status"] == "stopped"
    if isolated:
        assert not storage_path(paths, "welcome-panel").exists()


def test_unconfirmed_user_backend_never_runs_and_lifecycle_is_clean(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    package = install_user_plugin(
        paths,
        "synthetic-lifecycle",
        """
_context = None

def activate(context):
    global _context
    _context = context
    context.storage.set("activated", True)

def deactivate():
    if _context is not None:
        _context.storage.set("stopped", True)
""",
        ["storage"],
    )
    host = make_host(paths)
    try:
        host.start()
        assert host.wait_until_settled(5)
        assert host.status_for("synthetic-lifecycle") is None
        assert not storage_path(paths, "synthetic-lifecycle").exists()

        confirm(paths, "synthetic-lifecycle")
        assert host.enable("synthetic-lifecycle")
        assert host.wait_until_settled(5)
        status = host.status_for("synthetic-lifecycle")
        assert status is not None
        assert status.state == "running"
        assert status.pid is not None and status.pid != os.getpid()
        assert package_digest(package) == status.package_sha256
        assert not (package / "__pycache__").exists()
        assert _read_storage(paths, "synthetic-lifecycle")["activated"] is True

        host.disable("synthetic-lifecycle")
        assert host.status_for("synthetic-lifecycle").state == "stopped"  # type: ignore[union-attr]
        assert _read_storage(paths, "synthetic-lifecycle")["stopped"] is True

        host.uninstall("synthetic-lifecycle")
        assert not (paths.plugin_data_dir / "synthetic-lifecycle").exists()
        assert PluginStateFile(paths.plugins_dir).read() == {}
        assert package.is_dir()
    finally:
        host.close()


def test_user_backend_crash_does_not_stop_official_backend(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-crash",
        "def activate(context):\n    raise RuntimeError('合成崩溃')\n",
        [],
    )
    confirm(paths, "synthetic-crash")
    host = make_host(paths, restart_policy=PluginRestartPolicy(limit=0))
    try:
        host.start()
        assert host.wait_until_settled(5)
        crashed = host.status_for("synthetic-crash")
        assert crashed is not None
        assert crashed.state == "failed"
        assert crashed.restarts == 0
        assert "合成崩溃" in (crashed.error or "")
        official = host.status_for("welcome-panel")
        assert official is not None and official.state == "running"
    finally:
        host.close()


def test_user_backend_startup_timeout_is_killed(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-timeout",
        "import time\n\ndef activate(context):\n    time.sleep(5)\n",
        [],
    )
    confirm(paths, "synthetic-timeout")
    host = make_host(paths, timeouts=replace(HOST_TIMEOUTS, startup=1.0))
    started = time.monotonic()
    try:
        host.start()
        assert time.monotonic() - started < 0.5
        assert host.wait_until_settled(3)
        status = host.status_for("synthetic-timeout")
        assert status is not None
        assert status.state == "failed"
        assert "超时" in (status.error or "")
        assert time.monotonic() - started < 4
    finally:
        host.close()


def test_user_backend_restart_policy_is_bounded(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-restart",
        "def activate(context):\n    raise RuntimeError('反复崩溃')\n",
        [],
    )
    confirm(paths, "synthetic-restart")
    host = make_host(
        paths,
        restart_policy=PluginRestartPolicy(limit=1, backoff_seconds=0.05, max_backoff_seconds=0.05),
    )
    try:
        host.start()
        assert host.wait_until_settled(5)
        status = host.status_for("synthetic-restart")
        assert status is not None
        assert status.state == "failed"
        assert status.restarts == 1
    finally:
        host.close()


def test_official_backend_timeout_does_not_block_host(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    builtin = tmp_path / "builtin"
    write_package(
        builtin,
        "slow-official",
        "import time\n\ndef activate(context):\n    time.sleep(2)\n",
        [],
    )
    host = make_host(
        paths,
        builtin_dir=builtin,
        builtin_ids=frozenset({"slow-official"}),
        timeouts=replace(HOST_TIMEOUTS, startup=0.1),
    )
    started = time.monotonic()
    try:
        host.start()
        assert host.wait_until_settled(2)
        status = host.status_for("slow-official")
        assert status is not None
        assert status.state == "failed"
        assert "超时" in (status.error or "")
        assert time.monotonic() - started < 1.5
    finally:
        host.close()


def test_schedule_runs_and_is_cancelled_with_plugin(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-schedule",
        """
def activate(context):
    def tick():
        ticks = context.storage.get("ticks") or 0
        context.storage.set("ticks", ticks + 1)

    context.schedule.after(0.05, tick)
""",
        ["storage", "schedule"],
    )
    confirm(paths, "synthetic-schedule")
    host = make_host(paths)
    try:
        host.start()
        assert host.wait_until_settled(5)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if (
                storage_path(paths, "synthetic-schedule").exists()
                and _read_storage(paths, "synthetic-schedule").get("ticks") == 1
            ):
                break
            time.sleep(0.02)
        else:
            raise AssertionError("定时回调没有执行")
        host.disable("synthetic-schedule")
        before = _read_storage(paths, "synthetic-schedule")["ticks"]
        time.sleep(0.2)
        assert _read_storage(paths, "synthetic-schedule")["ticks"] == before
    finally:
        host.close()


def test_user_callback_timeout_marks_plugin_failed_without_blocking_host(
    tmp_path: Path,
) -> None:
    paths = _paths(tmp_path)
    install_user_plugin(
        paths,
        "synthetic-callback-timeout",
        """
import time

def activate(context):
    def hang():
        time.sleep(5)

    context.schedule.after(0.05, hang)
""",
        ["schedule"],
    )
    confirm(paths, "synthetic-callback-timeout")
    host = make_host(paths, timeouts=replace(HOST_TIMEOUTS, callback=0.2))
    try:
        host.start()
        assert host.wait_until_settled(5)
        deadline = time.monotonic() + 3
        status = None
        while time.monotonic() < deadline:
            status = host.status_for("synthetic-callback-timeout")
            if status is not None and status.state == "failed":
                break
            time.sleep(0.02)
        else:
            raise AssertionError("卡住的定时回调没有让插件失败")
        assert status is not None
        assert "超时" in (status.error or "")
        official = host.status_for("welcome-panel")
        assert official is not None and official.state == "running"
    finally:
        host.close()
