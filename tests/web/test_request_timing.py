"""慢网页请求的耗时日志：只含方法、路由模板、状态码和毫秒数（D207）。"""

import logging
from contextlib import ExitStack

import pytest
from fastapi import FastAPI, Request, WebSocket
from fastapi.testclient import TestClient

from aureus.web.request_timing import RequestTimingMiddleware, request_stage

LOGGER_NAME = "aureus.web.request_timing"


class FakeMonotonic:
    """每次调用前进固定秒数：第一次是开始，第二次是结束。"""

    def __init__(self, duration_seconds: float) -> None:
        self._duration_seconds = duration_seconds
        self._calls = 0

    @property
    def calls(self) -> int:
        """被调用的次数；WebSocket 连接不应触发计时。"""
        return self._calls

    def __call__(self) -> float:
        value = 1000.0 + self._calls * self._duration_seconds
        self._calls += 1
        return value


def build_app(clock: FakeMonotonic) -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestTimingMiddleware, clock=clock)

    @app.get("/items/{item_id}")
    async def read_item(item_id: str) -> dict[str, str]:
        return {"item_id": item_id}

    @app.websocket("/ws")
    async def websocket_endpoint(socket: WebSocket) -> None:
        await socket.accept()
        await socket.send_text("ok")
        await socket.close()

    return app


def test_slow_request_logged_with_route_template(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeMonotonic(1.5)
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        response = TestClient(build_app(clock)).get("/items/42")

    assert response.status_code == 200
    assert "网页请求耗时 method=GET route=/items/{item_id} status=200 duration_ms=1500.0" in (
        caplog.text
    )
    assert "42" not in caplog.text


def test_fast_request_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeMonotonic(0.2)
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        response = TestClient(build_app(clock)).get("/items/42")

    assert response.status_code == 200
    assert "网页请求耗时" not in caplog.text


def test_slow_request_log_has_no_query_or_identifier(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeMonotonic(2.0)
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        response = TestClient(build_app(clock)).get("/items/secret-42?token=top-secret")

    assert response.status_code == 200
    assert "route=/items/{item_id}" in caplog.text
    assert "secret-42" not in caplog.text
    assert "top-secret" not in caplog.text


def test_websocket_not_timed(caplog: pytest.LogCaptureFixture) -> None:
    clock = FakeMonotonic(10.0)
    with (
        caplog.at_level(logging.INFO, logger=LOGGER_NAME),
        TestClient(build_app(clock)).websocket_connect("/ws") as socket,
    ):
        assert socket.receive_text() == "ok"

    assert clock.calls == 0
    assert "网页请求耗时" not in caplog.text


def test_stage_timings_use_request_clock(caplog: pytest.LogCaptureFixture) -> None:
    app = build_app(FakeMonotonic(0.5))

    @app.get("/staged")
    async def staged(request: Request) -> dict[str, bool]:
        with request_stage(request.scope, "core"):
            return {"ready": True}

    assert TestClient(app).get("/staged").json() == {"ready": True}
    assert "duration_ms=1500.0 core_ms=500.0" in caplog.text


def test_timeout_logs_elapsed_time_before_core_stage_exits(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = build_app(FakeMonotonic(0.5))
    with ExitStack() as pending:

        @app.get("/pending", status_code=504)
        async def timeout(request: Request) -> dict[str, bool]:
            pending.enter_context(request_stage(request.scope, "planner_unread"))
            return {"ready": False}

        assert TestClient(app).get("/pending").status_code == 504
        assert "status=504 duration_ms=1000.0 planner_unread_ms=500.0" in caplog.text
