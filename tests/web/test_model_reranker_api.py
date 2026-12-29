"""D293 控制台模型配置和实际测速入口。"""

import json
from datetime import UTC
from functools import partial
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import BudgetCalendar, SafetyConfig, WebConfig
from aureus.core.model_runtime import ModelRuntime
from aureus.organs.llm_adapter import probe_model
from aureus.safety import EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from tests.web.app_builder import build_web_app
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD


def test_model_api_saves_lists_and_probes_reranker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = ConfigRig(tmp_path)
    ledger = Ledger(rig.paths.database_file, rig.clock, calendar=BudgetCalendar(UTC))
    ledger.open()
    runtime = ModelRuntime(rig.models.bus, rig.models.key_resolver, fake_organs=False)
    gateway = SafetyGateway(
        runtime.bus,
        ledger,
        rig.timeline,
        rig.clock,
        SafetyConfig(monthly_token_limit=100, model_test_calls_per_minute=1),
        PermissionChecker(EmergencyStop(rig.paths.halt_file, rig.clock)),
    )
    payloads = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/rerank"
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "results": [{"index": 0, "score": 0.8}],
                "usage": {"prompt_tokens": 8},
            },
        )

    monkeypatch.setattr(
        "aureus.web.config_api.probe_model",
        partial(probe_model, transport=httpx.MockTransport(respond)),
    )
    app = build_web_app(
        config=WebConfig(),
        auth=rig.auth,
        channel=WebChannel(rig.heartbeat),
        stores=WebStoreDeps(
            session_store=rig.sessions,
            timeline_db=rig.timeline,
        ),
        services=WebServiceDeps(
            config_service=rig.service,
            model_runtime=runtime,
            run_model_test=gateway.test_model,
        ),
    )
    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            assert client.post("/api/login", json={"password": GOOD}).status_code == 200
            body = client.get("/api/models").json()
            assert "reranker" in body["builtin_organs"]
            assert "reranker" in body["choices"]["kinds"]
            config = body["config"]
            config["providers"] = [
                {"name": "mock", "protocol": "openai", "base_url": "http://127.0.0.1:8888/v1"}
            ]
            config["models"] = [
                {"name": "test", "identifier": "test-rank", "provider": "mock", "kind": "reranker"}
            ]
            config["organs"]["reranker"] = {"models": ["test"]}
            assert client.put("/api/models", json={"config": config}).status_code == 200
            view = client.get("/api/models").json()
            assert view["probe_capabilities"]["test"] == ["reranker"]
            assert not payloads
            saved = view["config"]
            assert saved["models"][0]["kind"] == "reranker"
            assert saved["organs"]["reranker"]["models"] == ["test"]
            step = {
                "model": "test",
                "capability": "reranker",
                "expected_model": saved["models"][0],
                "expected_provider": saved["providers"][0],
            }
            headers = {"Origin": str(client.base_url)}
            response = client.post("/api/models/test", headers=headers, json=step)
            assert response.status_code == 200, response.text
            report = response.json()
            denied = client.post("/api/models/test", headers=headers, json=step)
            [rejected] = denied.json()["checks"]
            assert rejected["sent"] is False
            assert "上限" in rejected["error"]
        assert report["kind"] == "reranker"
        assert report["latency_ms"] >= 0
        [check] = report["checks"]
        assert check["capability"] == "reranker"
        assert check["sent"] is True
        assert json.loads(check["reply"]) == [{"index": 0, "score": 0.8}]
        assert payloads == [{**check["input"], "model": "test-rank"}]
        assert ledger.tokens_used_in_month(rig.clock.now()) == 8
    finally:
        ledger.close()
        rig.close()
