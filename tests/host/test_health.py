"""host 与 worker 健康接口的状态、摘要和敏感信息边界。"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aureus import __version__
from aureus.cli.worker import _health_payload, _WorkerState
from aureus.host.app import create_host_app
from aureus.host.supervisor import WorkerHealth, WorkerState


@dataclass
class FakeSupervisor:
    health: WorkerHealth
    worker_url: str | None = None
    token: str = "synthetic-health-token"


class FailingProbeSupervisor(FakeSupervisor):
    def probe_health(self) -> WorkerHealth:
        return WorkerHealth("failed", error="内部路径不应出现在健康接口")


class FakeBackground:
    def __init__(self, *, started: bool = True, error: BaseException | None = None) -> None:
        self.started = started
        self.error = error


class FakeJobs:
    def counts(self) -> dict[str, int]:
        return {
            "queued": 2,
            "running": 1,
            "succeeded": 4,
            "failed": 3,
            "cancelled": 0,
        }


class FakeReadModels:
    def status(self) -> list[dict[str, object]]:
        return [
            {
                "name": "overview",
                "status": "ready",
                "built_at": "2026-12-03T12:00:00+00:00",
                "stale": False,
                "error": None,
            },
            {
                "name": "emoji_stats",
                "status": "failed",
                "built_at": None,
                "stale": True,
                "error": "ValueError: 合成失败",
            },
        ]


def static_tree(tmp_path: Path) -> Path:
    root = tmp_path / "static"
    (root / "console" / "assets").mkdir(parents=True)
    (root / "console" / "index.html").write_text("<p>新壳</p>", encoding="utf-8")
    return root


def test_host_health_ready_returns_aggregate_without_secrets(tmp_path: Path) -> None:
    supervisor = FakeSupervisor(
        WorkerHealth(
            "ready",
            version="worker-1",
            schema_version="0002_background_jobs_read_models",
            scheduler="ready",
            restarts=2,
        )
    )
    app = create_host_app(supervisor, static_root=static_tree(tmp_path))
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["role"] == "host"
    assert payload["state"] == "ready"
    assert payload["status"] == "ready"
    assert payload["worker"] == "ready"
    assert payload["version"] == __version__
    assert payload["schema_version"] == "0002_background_jobs_read_models"
    assert payload["scheduler"] == "ready"
    assert payload["restarts"] == 2
    assert payload["error"] is None
    assert payload["proxy"] == {
        "requests": 0,
        "failures": 0,
        "average_ms": 0.0,
        "max_ms": 0.0,
    }
    assert supervisor.token not in response.text


@pytest.mark.parametrize("state", ["starting", "restarting", "stopped"])
def test_host_health_non_ready_states_return_503(tmp_path: Path, state: WorkerState) -> None:
    app = create_host_app(
        FakeSupervisor(WorkerHealth(state)),
        static_root=static_tree(tmp_path),
    )
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    payload = response.json()
    assert payload["role"] == "host"
    assert payload["state"] == state
    assert payload["worker"] == state
    assert payload["scheduler"] == "unknown"


def test_host_health_failure_is_sanitized(tmp_path: Path) -> None:
    token = "synthetic-health-token"
    supervisor = FakeSupervisor(
        WorkerHealth(
            "failed",
            error=f"数据库迁移失败：{tmp_path / 'private'} {token}",
        )
    )
    app = create_host_app(supervisor, static_root=static_tree(tmp_path))
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["error"] == "数据库迁移或版本检查失败，请查看日志。"
    assert str(tmp_path) not in response.text
    assert token not in response.text


def test_host_health_live_probe_failure_returns_503(tmp_path: Path) -> None:
    app = create_host_app(
        FailingProbeSupervisor(WorkerHealth("ready")),
        static_root=static_tree(tmp_path),
    )
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["state"] == "failed"
    assert "内部路径" not in response.text


def _worker_payload(
    state: _WorkerState,
    *,
    background: FakeBackground | None = None,
    jobs: FakeJobs | None = None,
    read_models: FakeReadModels | None = None,
) -> tuple[int, dict[str, Any]]:
    response = _health_payload(
        state,
        scheduler=background if background is not None else FakeBackground(),
        jobs=jobs if jobs is not None else FakeJobs(),
        read_models=read_models if read_models is not None else FakeReadModels(),
    )
    return response.status_code, json.loads(bytes(response.body))


def test_worker_health_reports_queue_and_read_model_summary() -> None:
    status, payload = _worker_payload(
        _WorkerState(ready=True, schema_version="0002_background_jobs_read_models")
    )
    assert status == 200
    assert payload["role"] == "worker"
    assert payload["state"] == "ready"
    assert payload["schema_version"] == "0002_background_jobs_read_models"
    assert payload["scheduler"] == "ready"
    assert payload["queue"] == {
        "length": 3,
        "queued": 2,
        "running": 1,
        "failed": 3,
        "succeeded": 4,
        "cancelled": 0,
    }
    assert payload["read_models"]["built_at"] == "2026-12-03T12:00:00+00:00"
    assert payload["read_models"]["stale"] is True
    assert payload["read_models"]["failed"] == 1
    assert payload["read_models"]["items"][0]["name"] == "overview"
    assert "payload" not in json.dumps(payload)
    assert "合成失败" not in json.dumps(payload)


def test_worker_health_starting_and_scheduler_failure() -> None:
    status, payload = _worker_payload(_WorkerState(ready=False))
    assert status == 503
    assert payload["state"] == "starting"
    assert payload["error"] is None

    status, payload = _worker_payload(
        _WorkerState(ready=True, schema_version="0002"),
        background=FakeBackground(error=RuntimeError("synthetic")),
    )
    assert status == 503
    assert payload["state"] == "failed"
    assert payload["scheduler"] == "failed"
    assert payload["error"] == "后台调度器异常退出。"
