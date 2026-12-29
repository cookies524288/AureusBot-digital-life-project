"""worker 进程错误分类与退出码测试。"""

import asyncio
import base64
import errno
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from aureus.cli import worker
from aureus.core.crash_report import crash_task_name
from aureus.core.runtime import Core
from aureus.heartbeat import EVENT_SHUT_DOWN, Heartbeat
from aureus.host.supervisor import WORKER_CONFIG_EXIT_CODE, WORKER_FATAL_PREFIX
from aureus.web.runner import WebServer
from tests.heartbeat.test_main_loop import Factory
from tests.heartbeat.test_main_loop import factory as factory


def _decode_fatal_payloads(captured_stdout: str) -> list[dict[str, str]]:
    payloads: list[dict[str, str]] = []
    for line in captured_stdout.splitlines():
        if line.startswith(WORKER_FATAL_PREFIX):
            encoded = line[len(WORKER_FATAL_PREFIX) :]
            payloads.append(json.loads(base64.b64decode(encoded).decode("utf-8")))
    return payloads


def test_main_classifies_pre_startup_oserror_as_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AUREUS_WORKER_TOKEN", "test-token")

    def fake_run_worker(
        _args: Any, _token: str, *, state: worker._WorkerState | None = None
    ) -> int:
        assert state is not None
        assert not state.started
        raise OSError(errno.ENOENT, "配置目录不存在")

    monkeypatch.setattr(worker, "_run_worker", fake_run_worker)

    code = worker.main(["--home", str(tmp_path), "--port", "29502"])
    assert code == WORKER_CONFIG_EXIT_CODE
    payloads = _decode_fatal_payloads(capsys.readouterr().out)
    assert payloads == [{"category": "config", "message": "[Errno 2] 配置目录不存在"}]


def test_main_classifies_post_startup_oserror_as_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AUREUS_WORKER_TOKEN", "test-token")

    def fake_run_worker(
        _args: Any, _token: str, *, state: worker._WorkerState | None = None
    ) -> int:
        assert state is not None
        state.started = True
        raise OSError(errno.ENOSPC, "会话图片归档总量已达上限")

    monkeypatch.setattr(worker, "_run_worker", fake_run_worker)

    code = worker.main(["--home", str(tmp_path), "--port", "29502"])
    assert code == worker.EXIT_UNEXPECTED
    payloads = _decode_fatal_payloads(capsys.readouterr().out)
    assert payloads == [{"category": "runtime", "message": "worker 异常退出：OSError"}]


def _worker(heartbeat: Heartbeat) -> tuple[Mock, Mock, worker._WorkerState]:
    core = Mock(spec=Core, heartbeat=heartbeat, qq=None, plugin_backends=None, settings=Mock())
    core.settings.runtime.web.loop_stall_log_seconds = 0
    web = Mock(spec=WebServer, port=20001, error=None)
    web.stop.return_value = True
    return core, web, worker._WorkerState()


@pytest.mark.asyncio
async def test_worker_waits_for_heartbeat_recovery(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = factory.make().heartbeat
    previous.wake_up()
    await previous.shut_down()
    factory.clock.advance(timedelta(minutes=9))
    current = factory.make()
    heartbeat = current.heartbeat
    core, web, state = _worker(heartbeat)
    restoring = asyncio.Event()
    resume = asyncio.Event()
    restore = heartbeat._initiative.restore_async

    def health_status() -> int:
        return worker._health_payload(
            state, scheduler=None, scheduler_enabled=False, jobs=None, read_models=None
        ).status_code

    async def delayed_restore(*args: Any) -> None:
        restoring.set()
        await resume.wait()
        await restore(*args)

    async def first_beat() -> None:
        assert health_status() == 200
        assert heartbeat.downtime is not None
        assert heartbeat.downtime.shutdown_recorded
        assert heartbeat.downtime.duration == timedelta(minutes=9)
        heartbeat.request_stop()

    monkeypatch.setattr(heartbeat._initiative, "restore_async", delayed_restore)
    monkeypatch.setattr(heartbeat, "beat", first_beat)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(worker._serve_worker(core, web, state))
        await restoring.wait()
        assert state.started
        assert heartbeat.downtime is None
        assert health_status() == 503
        resume.set()

    assert not state.ready
    assert len(current.records(EVENT_SHUT_DOWN)) == 2
    web.stop.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("during_recovery", [True, False])
@pytest.mark.parametrize("error_type", [OSError, asyncio.CancelledError])
async def test_worker_withdraws_readiness_and_propagates_heartbeat_errors(
    factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    during_recovery: bool,
    error_type: type[BaseException],
) -> None:
    heartbeat = factory.make().heartbeat
    core, web, state = _worker(heartbeat)
    error = error_type("test failure")
    failure = AsyncMock(side_effect=error)
    if during_recovery:
        monkeypatch.setattr(heartbeat._initiative, "restore_async", failure)
    else:
        monkeypatch.setattr(heartbeat, "beat", failure)

    with pytest.raises(error_type) as raised:
        await worker._serve_worker(core, web, state)

    if isinstance(error, OSError):
        assert raised.value is error
        assert crash_task_name(error) == "aureus-heartbeat"
    assert state.started
    assert not state.ready
    web.stop.assert_called_once()


@pytest.mark.asyncio
async def test_stop_during_recovery_skips_start_notification(
    factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = factory.make()
    heartbeat = current.heartbeat
    started = Mock()
    stop = AsyncMock(side_effect=lambda *_: heartbeat.request_stop())
    monkeypatch.setattr(heartbeat._initiative, "restore_async", stop)

    await heartbeat.run(on_started=started)

    started.assert_not_called()
    assert len(current.records(EVENT_SHUT_DOWN)) == 1
