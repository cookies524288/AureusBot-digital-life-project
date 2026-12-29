"""启动整理学习工作台编号：分批、批间释放门闩、进度与失败暴露（D208）。"""

import logging
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import aureus.common.sqlite as sqlite_module
import aureus.memory.language_store as language_module
from aureus.common import ManualClock
from aureus.common.sqlite import write_transaction
from aureus.memory import LanguageContent, LanguageKind, LanguageStore
from aureus.memory.learning_workbench_ids import mark_backfill_finished
from aureus.memory.workbench_id_backfill import (
    BackfillProgress,
    LanguageWorkbenchIdSource,
    WorkbenchIdBackfill,
)
from aureus.web.learning_workbench_api import register_learning_workbench_routes
from aureus.web.learning_workbench_service import LearningWorkbench

NOW = datetime(2026, 11, 29, tzinfo=UTC)


class _FakeSource:
    """只记录分批调用的整理来源；不碰数据库。"""

    kind = "expression"

    def __init__(self, count: int, *, fail_scan: bool = False) -> None:
        self._keys = [f"key-{number:04d}" for number in range(count)]
        self._fail_scan = fail_scan
        self.batches: list[list[str]] = []

    def missing_workbench_keys(self) -> list[str]:
        if self._fail_scan:
            raise RuntimeError("数据库只读")
        return list(self._keys)

    def assign_workbench_ids(self, keys: Sequence[str]) -> None:
        self.batches.append(list(keys))


def _language(tmp_path: Path) -> tuple[Path, LanguageStore]:
    database = tmp_path / "shared.db"
    store = LanguageStore(database, clock=ManualClock(NOW))
    store.open()
    return database, store


def _seed_legacy_manuals(database: Path, count: int) -> None:
    """模拟升级前直接存在于权威表、还没有工作台编号的资料。"""
    with write_transaction(database, operation="test.seed") as connection:
        connection.executemany(
            "INSERT INTO language_manual (kind, text, detail, example) VALUES (?, ?, ?, '')",
            ((LanguageKind.EXPRESSION, f"旧条目 {number}", "旧场景") for number in range(count)),
        )


def _status_client(backfill: WorkbenchIdBackfill | None) -> TestClient:
    async def ready(_request: Request) -> str:
        return "fixture"

    def origin(_request: Request) -> bool:
        return True

    def active(token: str) -> bool:
        return token == "fixture"

    service = LearningWorkbench(None, None, ManualClock(NOW), lambda: {})
    app = FastAPI()
    register_learning_workbench_routes(
        app,
        service,
        ready,
        origin,
        active,
        workbench_id_backfill=backfill,
    )
    client = TestClient(app)
    client.cookies.set("session", "fixture")
    return client


def test_backfill_assigns_missing_in_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, store = _language(tmp_path)
    _seed_legacy_manuals(database, 450)
    original = language_module.write_transaction
    operations: list[tuple[str, int]] = []

    @contextmanager
    def traced(db_path: Path, *, operation: str, **kwargs: Any) -> Iterator[Any]:
        statements: list[str] = []
        with original(db_path, operation=operation, **kwargs) as connection:
            connection.set_trace_callback(statements.append)
            try:
                yield connection
            finally:
                operations.append(
                    (
                        operation,
                        sum(
                            "INSERT INTO learning_workbench_ids" in statement
                            for statement in statements
                        ),
                    )
                )

    monkeypatch.setattr(language_module, "write_transaction", traced)
    backfill = WorkbenchIdBackfill([LanguageWorkbenchIdSource(store, LanguageKind.EXPRESSION)])
    assert backfill.progress() == BackfillProgress(0, 0, False, None)
    backfill.run()
    assert backfill.progress() == BackfillProgress(450, 450, True, None)
    batches = [count for operation, count in operations if operation.endswith("_backfill")]
    assert batches == [200, 200, 50]
    assert store.missing_workbench_keys(LanguageKind.EXPRESSION) == []


def test_backfill_releases_gate_between_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, store = _language(tmp_path)
    _seed_legacy_manuals(database, 1000)
    original = language_module.write_transaction
    first_batch_done = Event()
    concurrent_done = Event()
    order: list[str] = []
    batch_calls = 0

    @contextmanager
    def traced(db_path: Path, *, operation: str, **kwargs: Any) -> Iterator[Any]:
        nonlocal batch_calls
        if operation.endswith("_backfill"):
            batch_calls += 1
            if batch_calls == 2:
                # 第一批已经提交并释放门闩；另一个线程必须能在这时完成自己的写事务。
                first_batch_done.set()
                assert concurrent_done.wait(timeout=5), "第二批开始前没有释放写门闩"
            with original(db_path, operation=operation, **kwargs) as connection:
                order.append("batch")
                yield connection
            return
        with original(db_path, operation=operation, **kwargs) as connection:
            yield connection

    def concurrent_write() -> None:
        assert first_batch_done.wait(timeout=5), "整理没有完成第一批"
        with write_transaction(database, operation="test.concurrent"):
            order.append("concurrent")
        concurrent_done.set()

    monkeypatch.setattr(language_module, "write_transaction", traced)
    monkeypatch.setattr(sqlite_module, "WRITE_GATE_TIMEOUT_SECONDS", 2.0)
    backfill = WorkbenchIdBackfill([LanguageWorkbenchIdSource(store, LanguageKind.EXPRESSION)])
    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(concurrent_write)
        backfill.run()
        writer.result(timeout=5)
    assert batch_calls == 5
    assert order == ["batch", "concurrent", "batch", "batch", "batch", "batch"]


def test_backfill_status_endpoint() -> None:
    source = _FakeSource(3)
    backfill = WorkbenchIdBackfill([source])
    backfill.run()
    with _status_client(backfill) as client:
        response = client.get("/api/webui/workbench-ids/status")
    assert response.status_code == 200
    assert response.json() == {"done": 3, "total": 3, "finished": True, "error": None}
    with _status_client(None) as client:
        assert client.get("/api/webui/workbench-ids/status").json() == {
            "done": 0,
            "total": 0,
            "finished": True,
            "error": None,
        }


def test_backfill_failure_reported(caplog: pytest.LogCaptureFixture) -> None:
    source = _FakeSource(3, fail_scan=True)
    backfill = WorkbenchIdBackfill([source])
    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError, match="数据库只读"):
        backfill.run()
    progress = backfill.progress()
    assert progress.finished is False
    assert progress.error == "整理学习工作台编号失败：数据库只读"
    assert "整理学习工作台编号失败" in caplog.text
    assert any(record.exc_info is not None for record in caplog.records)


def test_missing_id_after_backfill_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    database, store = _language(tmp_path)
    key = store.add_entry(LanguageKind.EXPRESSION, LanguageContent("有编号", "场景"))
    with write_transaction(database, operation="test.legacy") as connection:
        connection.execute(
            "INSERT INTO language_manual (kind, text, detail, example) VALUES (?, ?, ?, '')",
            (LanguageKind.EXPRESSION, "没有编号", "旧场景"),
        )
    mark_backfill_finished()
    service = LearningWorkbench(store, None, ManualClock(NOW), lambda: {})
    with caplog.at_level(logging.ERROR):
        rows = service.language_payloads(LanguageKind.EXPRESSION)
    assert [row["entry_key"] for row in rows] == [key]
    assert "学习工作台编号缺失 kind=expression count=1" in caplog.text
