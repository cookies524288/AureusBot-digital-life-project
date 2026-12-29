"""后台状态接口和通用读模型接口的登录、缺失和错误合同。"""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aureus.background import JobQueue, ReadModelRegistry
from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.core.migrations import prepare_database
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from tests.web.app_builder import build_web_app
from tests.web.test_server import FAST_HASHER, GOOD, FakeHeartbeat

START = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


class FakeReadModel:
    name = "sample"
    version = 1

    def __init__(self) -> None:
        self.fail = False

    def source_revision(self, conn: sqlite3.Connection) -> str:
        del conn
        return "revision-1"

    def build(self, conn: sqlite3.Connection, now: float) -> object:
        del conn, now
        if self.fail:
            raise ValueError("合成读模型失败")
        return {"value": 1}


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.clock = ManualClock(START)
        self.paths = AureusPaths(tmp_path / "home")
        self.paths.ensure_directories()
        prepare_database(self.paths, self.clock)
        config = WebConfig(login_max_failures=3)
        self.passwords = PasswordStore(self.paths.web_password_file, FAST_HASHER)
        self.sessions = SessionStore(self.paths.database_file, self.clock, config.session_days)
        self.sessions.open()
        self.timeline = TimelineDatabase(self.paths.database_file, self.clock)
        self.timeline.open()
        self.auth = WebAuth(
            self.passwords,
            self.sessions,
            LoginLimiter(config, self.clock),
        )
        self.jobs = JobQueue(self.paths.database_file, self.clock)
        self.read_models = ReadModelRegistry(self.paths.database_file, self.clock, self.jobs)
        self.model = FakeReadModel()
        self.read_models.register(self.model)
        self.app = build_web_app(
            config=config,
            auth=self.auth,
            channel=WebChannel(FakeHeartbeat()),
            stores=WebStoreDeps(
                session_store=self.sessions,
                timeline_db=self.timeline,
                background_jobs=self.jobs,
                read_models=self.read_models,
            ),
        )

    def client(self) -> TestClient:
        return TestClient(self.app, client=("127.0.0.1", 50000))

    def close(self) -> None:
        self.sessions.close()
        self.timeline.close()


@pytest.fixture
def rig(tmp_path: Path) -> Any:
    made = Rig(tmp_path)
    yield made
    made.close()


def login(client: TestClient, password: str = "admin") -> Any:
    return client.post("/api/login", json={"password": password})


def test_background_status_requires_ready_login_and_hides_payload(rig: Rig) -> None:
    with rig.client() as client:
        assert client.get("/api/background/status").status_code == 401
        assert login(client).json()["must_change_password"]
        assert client.get("/api/background/status").status_code == 403
        rig.passwords.set_password(GOOD)
        assert login(client, GOOD).status_code == 200

        job_id = rig.jobs.enqueue(
            "synthetic",
            priority=0,
            payload={"private_text": "合成私有正文"},
        )
        rig.read_models.mark_dirty("sample")
        rig.read_models.flush_dirty()
        rig.read_models.build("sample")
        response = client.get("/api/background/status")
        assert response.status_code == 200
        body = response.json()
        assert set(body["queue"]) == {
            "queued",
            "running",
            "succeeded",
            "failed",
            "cancelled",
        }
        assert body["queue_length"] == 2
        assert body["failed_jobs"] == 0
        assert body["running"] == []
        assert body["read_models"][0]["name"] == "sample"
        assert body["read_models"][0]["status"] == "ready"
        assert body["read_models_summary"] == {
            "count": 1,
            "built_at": body["read_models"][0]["built_at"],
            "stale": False,
            "failed": 0,
        }
        assert body["last_build_at"] is not None
        assert "合成私有正文" not in response.text
        assert "private_text" not in response.text
        assert rig.jobs.get(job_id) is not None

        status = client.get("/api/status")
        assert status.status_code == 200
        assert status.json()["must_change_password"] is False


def test_read_model_endpoint_returns_snapshot_or_202(rig: Rig) -> None:
    rig.passwords.set_password(GOOD)
    with rig.client() as client:
        assert login(client, GOOD).status_code == 200
        missing = client.get("/api/background/read-models/sample")
        assert missing.status_code == 202
        assert missing.headers["Retry-After"] == "1"
        assert "正在准备" in missing.json()["detail"]

        rig.read_models.build("sample")
        response = client.get("/api/background/read-models/sample")
        assert response.status_code == 200
        body = response.json()
        assert body["data"] == {"value": 1}
        assert body["stale"] is False
        assert body["version"] == 1
        assert isinstance(body["built_at"], str)


def test_read_model_endpoint_reports_failure_without_fake_data(rig: Rig) -> None:
    rig.passwords.set_password(GOOD)
    rig.model.fail = True
    with pytest.raises(ValueError, match="合成读模型失败"):
        rig.read_models.build("sample")
    with rig.client() as client:
        assert login(client, GOOD).status_code == 200
        response = client.get("/api/background/read-models/sample")
        assert response.status_code == 503
        assert "构建失败" in response.json()["detail"]
        assert client.get("/api/background/read-models/unknown").status_code == 404


def test_background_tables_are_created_on_migrated_database(rig: Rig) -> None:
    with closing(sqlite3.connect(rig.paths.database_file)) as connection:
        names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('background_jobs', 'read_models')"
            )
        }
    assert names == {"background_jobs", "read_models"}
