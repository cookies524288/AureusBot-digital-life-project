"""worker 进程错误分类与退出码测试。"""

import base64
import errno
import json
from pathlib import Path
from typing import Any

import pytest

from aureus.cli import worker
from aureus.host.supervisor import WORKER_CONFIG_EXIT_CODE, WORKER_FATAL_PREFIX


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
