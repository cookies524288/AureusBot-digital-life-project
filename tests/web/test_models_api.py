"""模型配置接口：按条目保存、密码确认、错误不泄露本机路径（D84）。"""

import asyncio
import threading
import tomllib
from collections.abc import AsyncIterator, Iterator
from datetime import UTC
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import (
    BudgetCalendar,
    ConfigError,
    HeartbeatConfig,
    RuntimeConfig,
    SafetyConfig,
    WebConfig,
)
from aureus.core.model_runtime import ModelRuntime, PreparedModels
from aureus.organs import (
    ModelKind,
    ModelsConfig,
    OrganStrategy,
    ProviderProtocol,
    ReasoningLevel,
    model_probe,
)
from aureus.organs.model_config import VERIFIED_REASONING_OFF
from aureus.safety import EmergencyStop, Ledger, PermissionChecker, SafetyGateway
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from tests.web.app_builder import build_web_app
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD

ORIGINAL = """# 模型配置注释
config_version = 1

[[providers]]
name = "cloud"  # 服务商的注释
protocol = "openai"
base_url = "https://api.example/v1"
api_key_env = "AUREUS_KEY_D84_TEST"

[[models]]
name = "first"  # 第一个模型
identifier = "first-id"
provider = "cloud"

[[models]]
name = "second"  # 第二个模型保持原样
identifier = "second-id"
provider = "cloud"

[organs.replyer]
models = ["first", "second"]  # 器官的注释
"""


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[ConfigRig]:
    monkeypatch.delenv("AUREUS_KEY_D84_TEST", raising=False)
    made = ConfigRig(tmp_path)
    yield made
    made.close()


def saved_config(rig: ConfigRig) -> dict[str, Any]:
    rig.paths.models_config_file.write_bytes(ORIGINAL.encode("utf-8"))
    rig.log_in()
    return rig.client.get("/api/models").json()["config"]


@pytest.mark.parametrize("method", ["get", "put"])
def test_models_require_login_and_a_changed_password(tmp_path: Path, method: str) -> None:
    rig = ConfigRig(tmp_path, password_set=False)
    try:
        assert rig.client.request(method, "/api/models", json={}).status_code == 401
        rig.log_in("admin")
        assert rig.client.request(method, "/api/models", json={}).status_code == 403
    finally:
        rig.close()


def test_missing_models_file_returns_empty_config_and_literal_choices(rig: ConfigRig) -> None:
    rig.log_in()
    response = rig.client.get("/api/models")
    assert response.status_code == 200
    data = response.json()
    assert data["exists"] is False
    assert data["config"] == {
        "config_version": 1,
        "providers": [],
        "models": [],
        "organs": {},
        "circuit_breaker": {"enabled": True, "failure_threshold": 3, "cooldown_seconds": 60},
    }
    assert data["choices"] == {
        "protocols": list(get_args(ProviderProtocol)),
        "kinds": list(get_args(ModelKind)),
        "strategies": list(get_args(OrganStrategy)),
        "reasoning_levels": list(get_args(ReasoningLevel)),
        "reasoning_off": {
            protocol: {"hostname": hostname, "identifiers": sorted(identifiers)}
            for protocol, (hostname, identifiers) in VERIFIED_REASONING_OFF.items()
        },
    }
    assert data["key_status"] == {}


def test_get_supplies_defaults_and_key_status_is_boolean(rig: ConfigRig) -> None:
    config = saved_config(rig)
    assert config["models"][0]["reasoning_levels"] == []
    assert config["organs"]["replyer"]["reasoning_effort"] is None
    assert rig.client.get("/api/models").json()["key_status"] == {"AUREUS_KEY_D84_TEST": False}


def test_planner_window_override_applies_and_clears_without_saving_detection(
    rig: ConfigRig,
) -> None:
    config = saved_config(rig)
    config["organs"]["planner"] = {"models": ["first"], "max_tokens": 2000}
    model = config["models"][0]
    model.update(identifier="gpt-4o", context_window_tokens=160000)
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    view = rig.client.get("/api/models").json()
    assert view["detected_context_windows"] == {"first": 128000}
    assert view["applied_planner_context"] == {"target": 158000, "limit": 158000}
    assert view["config"]["models"][0]["context_window_tokens"] == 160000
    for invalid in (0, -1, 0.5, True, 2000):
        model["context_window_tokens"] = invalid
        assert rig.client.put("/api/models", json={"config": config}).status_code == 422
    assert rig.client.get("/api/models").json() == view

    model["context_window_tokens"] = None
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    view = rig.client.get("/api/models").json()
    assert view["applied_planner_context"] == {"target": 126000, "limit": 126000}
    assert view["config"]["models"][0]["context_window_tokens"] is None
    assert "context_window_tokens" not in rig.paths.models_config_file.read_text(encoding="utf-8")
    setting = {"heartbeat": {"planner_context_max_tokens": 12345}}
    assert rig.client.put("/api/config", json={"changes": setting}).status_code == 200
    assert (
        rig.client.get("/api/config").json()["config"]["heartbeat"]["planner_context_max_tokens"]
        == 12345
    )
    view = rig.client.get("/api/models").json()
    assert view["applied_planner_context"] == {"target": 12345, "limit": 126000}
    reviewed = rig.reviewed_field("heartbeat.planner_context_max_tokens")
    assert rig.client.post("/api/config/restore-default", json=reviewed).status_code == 200
    assert (
        rig.client.get("/api/config").json()["config"]["heartbeat"]["planner_context_max_tokens"]
        == 0
    )
    view = rig.client.get("/api/models").json()
    assert view["applied_planner_context"] == {"target": 126000, "limit": 126000}


def test_model_reasoning_default_roundtrip_and_invalid_put(rig: ConfigRig) -> None:
    config = saved_config(rig)
    model = config["models"][0]
    model.update(reasoning_levels=["low", "high"], extra_params={"reasoning_effort": "high"})
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    for invalid in ["other", 12, [], {}]:
        model["extra_params"]["reasoning_effort"] = invalid
        assert rig.client.put("/api/models", json={"config": config}).status_code == 422
    view = rig.client.get("/api/models").json()
    saved = view["config"]["models"][0]
    assert view["probe_capabilities"]["first"] == [
        "text",
        "tools",
        "reasoning/low",
        "reasoning/high",
    ]
    assert saved["reasoning_levels"] == ["low", "high"]
    assert saved["extra_params"] == {"reasoning_effort": "high"}


@pytest.mark.parametrize(
    ("legacy", "explicit", "migrated"),
    [
        ("true", "", {"reasoning_effort": "medium"}),
        ("false", "", {}),
        ("true", 'extra_params.reasoning_effort = "high"\n', {"reasoning_effort": "high"}),
        ("true", 'extra_params.reasoning_effort = "default"\n', {"reasoning_effort": "default"}),
        (
            "true",
            'extra_params.thinking = {type = "enabled", budget_tokens = 2048}\n',
            {"thinking": {"type": "enabled", "budget_tokens": 2048}},
        ),
    ],
)
def test_model_toml_migrates_legacy_reasoning_without_changing_explicit_values(
    rig: ConfigRig, legacy: str, explicit: str, migrated: dict[str, Any]
) -> None:
    legacy_toml = ORIGINAL.replace(
        'identifier = "first-id"\n',
        f'identifier = "first-id"\nthinking = {legacy}\nreasoning_levels = ["high"]\n{explicit}',
    )
    rig.paths.models_config_file.write_text(legacy_toml, encoding="utf-8")
    rig.log_in()
    config = rig.client.get("/api/models").json()["config"]
    assert config["models"][0]["extra_params"] == migrated
    assert rig.paths.models_config_file.read_text(encoding="utf-8") == legacy_toml
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    assert rig.paths.models_config_file.read_text(encoding="utf-8") == legacy_toml
    config["models"][0]["max_tokens"] = 4321
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    updated_toml = rig.paths.models_config_file.read_text(encoding="utf-8")
    models = tomllib.loads(updated_toml)["models"]
    assert "thinking" not in models[0]
    assert models[0].get("extra_params", {}) == migrated
    assert models[0]["reasoning_levels"] == ["high"]
    assert "# 第一个模型" in updated_toml
    assert "# 第二个模型保持原样" in updated_toml
    assert rig.client.get("/api/models").json()["config"] == config


def test_legacy_vision_model_can_be_edited_as_llm(rig: ConfigRig) -> None:
    rig.paths.models_config_file.write_text(
        ORIGINAL.replace('identifier = "first-id"', 'identifier = "first-id"\nkind = "vision"'),
        encoding="utf-8",
    )
    rig.log_in()
    config = rig.client.get("/api/models").json()["config"]
    model = config["models"][0]
    assert model["kind"] == "llm"
    assert model["vision"] is True
    model["vision"] = False
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    saved = rig.client.get("/api/models").json()["config"]["models"][0]
    assert saved["kind"] == "llm"
    assert saved["vision"] is False
    model["kind"] = "embedding"
    model["vision"] = True
    assert rig.client.put("/api/models", json={"config": config}).status_code == 422


def test_model_probe_requires_ready_session_and_is_blocked_in_fake_mode(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path, password_set=False)
    headers = {"Origin": str(rig.client.base_url)}
    try:
        endpoint = "/api/models/test"
        assert rig.client.post(endpoint, headers=headers, json={}).status_code == 401
        rig.log_in("admin")
        assert rig.client.post(endpoint, headers=headers, json={}).status_code == 403
        assert (
            rig.client.post(
                "/api/password", json={"old_password": "admin", "new_password": GOOD}
            ).status_code
            == 200
        )
        rig.log_in()
        assert rig.client.post(endpoint, json={}).json()["detail"] == "请从当前网页发起模型测试。"
        result = rig.client.post(endpoint, headers=headers, json={"model": "first"})
        assert result.status_code == 403
        assert "当前运行模式" in result.json()["detail"]
    finally:
        rig.close()


def test_model_probe_distinguishes_ledger_write_failure_from_rejection(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.paths.models_config_file.write_text(
        ORIGINAL.replace('api_key_env = "AUREUS_KEY_D84_TEST"', ""), encoding="utf-8"
    )
    requests: list[httpx.Request] = []

    def provider_reply(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"text": "OK"})

    async def complete(**kwargs: Any) -> AsyncIterator[Any]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider_reply)) as client:
            response = await client.post(kwargs["api_base"] + "/chat/completions", json=kwargs)
            response.raise_for_status()

        async def chunks() -> AsyncIterator[Any]:
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content=response.json()["text"]))],
                usage=SimpleNamespace(prompt_tokens=6, completion_tokens=1),
            )

        return chunks()

    monkeypatch.setattr(
        model_probe, "_import_litellm", lambda: SimpleNamespace(acompletion=complete)
    )
    ledger = Ledger(rig.paths.database_file, rig.clock, calendar=BudgetCalendar(UTC))
    ledger.open()
    gateway = SafetyGateway(
        rig.models.bus,
        ledger,
        rig.timeline,
        rig.clock,
        SafetyConfig(monthly_token_limit=100),
        PermissionChecker(EmergencyStop(rig.paths.halt_file, rig.clock)),
    )

    async def fail_write(*_args: object) -> None:
        raise OSError("disk write failed")

    monkeypatch.setattr(ledger, "record_with_retry", fail_write)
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
            model_runtime=ModelRuntime(rig.models.bus, rig.models.key_resolver, fake_organs=False),
            run_model_test=gateway.test_model,
        ),
    )
    try:
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            assert client.post("/api/login", json={"password": GOOD}).status_code == 200
            config = client.get("/api/models").json()["config"]
            model = config["models"][0]
            provider = next(row for row in config["providers"] if row["name"] == model["provider"])
            step = {
                "model": model["name"],
                "capability": "text",
                "expected_provider": provider,
                "expected_model": model,
            }
            headers = {"Origin": str(client.base_url)}
            for override, status in (
                ({"expected_model": {}}, 409),
                ({"expected_provider": {}}, 409),
                ({"capability": "unknown"}, 422),
            ):
                result = client.post("/api/models/test", headers=headers, json=step | override)
                assert result.status_code == status
            assert not requests
            response = client.post(
                "/api/models/test",
                headers={"Origin": str(client.base_url)},
                json={"model": "first"},
            )
        assert response.status_code == 200, response.text
        text_check, tools_check = response.json()["checks"]
        assert len(requests) == 1
        assert text_check["capability"] == "text"
        assert "账本写入失败，这次的结果作废" in text_check["error"]
        assert text_check["reply"] == ""
        assert "latency_ms" not in text_check
        assert tools_check["capability"] == "tools"
        assert "账本之前写入失败" in tools_check["error"]
        assert [text_check["sent"], tools_check["sent"]] == [True, False]
    finally:
        ledger.close()


def test_tab_icon_is_served_before_login(rig: ConfigRig) -> None:
    links: list[str] = []

    class Icons(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            values = dict(attrs)
            if tag == "link" and values.get("rel") == "icon" and (href := values.get("href")):
                links.append(href)

    assert rig.client.get("/api/models").status_code == 401
    page = rig.client.get("/")
    assert page.status_code == 200
    Icons().feed(page.text)
    [href] = links
    url = urlsplit(href)
    assert not url.scheme and not url.netloc and url.path == "/favicon.ico"
    result = rig.client.get(href)
    assert result.status_code == 200
    assert result.headers["content-type"] == "image/x-icon"
    assert result.content[:4] == b"\x00\x00\x01\x00"
    assert (
        result.content == (Path(__file__).parents[2] / "aureus/web/static/aureus.ico").read_bytes()
    )


@pytest.mark.parametrize("models", [[], ["missing"]])
def test_empty_and_missing_organ_models_are_saved_with_warnings(
    rig: ConfigRig, models: list[str]
) -> None:
    config = saved_config(rig)
    config["organs"]["replyer"]["models"] = models
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200
    assert response.json()["restart_required"] is False
    expected = "replyer未配置模型" if not models else "replyer引用了不存在的模型：missing"
    assert response.json()["warnings"] == [expected]
    assert rig.client.get("/api/models").json()["config"]["organs"]["replyer"]["models"] == models


def test_an_existing_builtin_organ_cannot_be_deleted(rig: ConfigRig) -> None:
    config = saved_config(rig)
    del config["organs"]["replyer"]
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 422
    assert "默认器官" in response.json()["detail"]
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")


@pytest.mark.parametrize("content", ["[[models]", "unexpected = 1", "config_version = 99"])
def test_broken_models_file_reports_a_chinese_string_without_local_path(
    rig: ConfigRig, content: str
) -> None:
    rig.paths.models_config_file.write_text(content, encoding="utf-8")
    rig.log_in()
    response = rig.client.get("/api/models")
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert "models.toml" in response.json()["detail"]
    assert str(rig.paths.home) not in response.text


@pytest.mark.parametrize("error", ["reference", "reasoning", "key_name"])
def test_invalid_models_do_not_change_file(rig: ConfigRig, error: str) -> None:
    config = saved_config(rig)
    if error == "reference":
        config["models"][0]["provider"] = "missing"
    elif error == "reasoning":
        config["organs"]["replyer"]["reasoning_effort"] = "high"
        config["models"][0]["reasoning_levels"] = ["high"]
    else:
        config["providers"][0]["api_key_env"] = "not-a-key-name"
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 422
    assert str(rig.paths.home) not in response.text
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert rig.service.restart_required is False


def test_edit_one_model_preserves_other_entries_and_comments(rig: ConfigRig) -> None:
    config = saved_config(rig)
    config["models"][0]["identifier"] = "changed-id"
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "changed": True,
        "restart_required": False,
        "warnings": [],
    }
    text = rig.paths.models_config_file.read_text(encoding="utf-8")
    assert ORIGINAL.split("[[models]]")[0] in text
    assert ORIGINAL.split("[[models]]")[2] in text
    assert tomllib.loads(text)["models"][0]["identifier"] == "changed-id"
    assert rig.client.get("/api/overview").json()["restart_required"] is False
    assert rig.models.bus.is_registered("replyer")


def test_old_short_provider_configuration_can_be_saved_from_web(rig: ConfigRig) -> None:
    rig.paths.models_config_file.write_text(
        ORIGINAL.replace('name = "cloud"', 'name = "cloud"\ntimeout_seconds = 21'),
        encoding="utf-8",
    )
    rig.log_in()
    config = rig.client.get("/api/models").json()["config"]
    provider = config["providers"][0]
    assert "first_token_timeout_seconds" not in provider
    config["models"][0]["identifier"] = "new-model"
    config["circuit_breaker"]["enabled"] = False
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    raw = tomllib.loads(rig.paths.models_config_file.read_text(encoding="utf-8"))
    assert "first_token_timeout_seconds" not in raw["providers"][0]
    assert raw["circuit_breaker"] == {"enabled": False}
    provider["first_token_timeout_seconds"] = 21
    assert rig.client.put("/api/models", json={"config": config}).status_code == 422


def test_explicit_default_first_token_timeout_round_trips(rig: ConfigRig) -> None:
    config = saved_config(rig)
    config["providers"][0]["first_token_timeout_seconds"] = 30
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    saved = rig.client.get("/api/models").json()["config"]
    assert saved["providers"][0]["first_token_timeout_seconds"] == 30
    del saved["providers"][0]["first_token_timeout_seconds"]
    assert rig.client.put("/api/models", json={"config": saved}).status_code == 200
    reloaded = rig.client.get("/api/models").json()["config"]
    assert "first_token_timeout_seconds" not in reloaded["providers"][0]


def test_model_hot_reload_rejects_first_token_longer_than_running_thought_limit(
    tmp_path: Path,
) -> None:
    runtime = RuntimeConfig(heartbeat=HeartbeatConfig(thought_deadline_seconds=40))
    rig = ConfigRig(tmp_path, runtime=runtime)
    try:
        config = saved_config(rig)
        config["models"][0]["identifier"] = "in-use"
        assert rig.client.put("/api/models", json={"config": config}).status_code == 200
        before = rig.paths.models_config_file.read_bytes()
        config["providers"][0]["first_token_timeout_seconds"] = 45
        rejected = rig.client.put("/api/models", json={"config": config})
        assert rejected.status_code == 422
        assert "thought_deadline_seconds" in rejected.json()["detail"]
        assert rig.paths.models_config_file.read_bytes() == before
        assert rig.models.bus.is_registered("replyer")
    finally:
        rig.close()


def test_unchanged_submission_does_not_write_or_set_restart_flag(rig: ConfigRig) -> None:
    config = saved_config(rig)
    before = rig.paths.models_config_file.stat().st_mtime_ns
    response = rig.client.put("/api/models", json={"config": config})
    assert response.json() == {
        "ok": True,
        "changed": False,
        "restart_required": False,
        "warnings": [],
    }
    assert rig.paths.models_config_file.stat().st_mtime_ns == before
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")


def test_missing_file_can_be_created_with_a_local_model(rig: ConfigRig) -> None:
    rig.log_in()
    config = {
        "providers": [{"name": "local", "protocol": "openai"}],
        "models": [{"name": "m", "identifier": "m", "provider": "local"}],
        "organs": {"replyer": {"models": ["m"]}},
    }
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    saved = rig.client.get("/api/models").json()
    assert saved["exists"] is True
    assert saved["config"]["config_version"] == 1
    assert saved["config"]["organs"]["replyer"]["models"] == ["m"]


def test_reordering_keeps_each_unchanged_table_and_can_remove_all_entries(rig: ConfigRig) -> None:
    config = saved_config(rig)
    config["models"].reverse()
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    text = rig.paths.models_config_file.read_text(encoding="utf-8")
    for entry in ORIGINAL.split("[[models]]")[1:]:
        assert entry.split("[organs.replyer]")[0] in text
    assert [m["name"] for m in tomllib.loads(text)["models"]] == ["second", "first"]
    empty = {"providers": [], "models": [], "organs": {"replyer": {"models": []}}}
    assert rig.client.put("/api/models", json={"config": empty}).status_code == 200
    saved = rig.client.get("/api/models").json()["config"]
    assert saved["providers"] == saved["models"] == []
    assert saved["organs"]["replyer"]["models"] == []


def test_model_save_and_noop_do_not_inherit_a_pending_runtime_edit(
    rig: ConfigRig,
) -> None:
    config = saved_config(rig)
    rig.service.write_runtime({"log_level": "DEBUG"})
    rig.paths.models_config_file.write_bytes(
        (ORIGINAL + "\n# 文件刚刚新增的注释\n").encode("utf-8")
    )
    config["models"][0]["identifier"] = "changed"
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    assert "# 文件刚刚新增的注释" in rig.paths.models_config_file.read_text(encoding="utf-8")
    before = rig.paths.models_config_file.stat().st_mtime_ns
    assert not rig.client.put("/api/models", json={"config": config}).json()["restart_required"]
    assert rig.service.restart_required
    assert rig.paths.models_config_file.stat().st_mtime_ns == before


@pytest.mark.parametrize("body", [[], {"config": None}, {"config": []}])
def test_invalid_request_shape_returns_string_detail(rig: ConfigRig, body: Any) -> None:
    rig.log_in()
    response = rig.client.put("/api/models", json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("change", ["base_url", "api_key_env", "new_provider"])
def test_signed_in_provider_changes_save_without_password(rig: ConfigRig, change: str) -> None:
    config = saved_config(rig)
    if change == "new_provider":
        config["providers"].append(
            {"name": "new", "protocol": "openai", "api_key_env": "AUREUS_KEY_NEW"}
        )
    else:
        config["providers"][0][change] = (
            "https://new.example/v1" if change == "base_url" else "AUREUS_KEY_NEW"
        )
    for headers in ({}, {"Origin": "https://other.example"}):
        response = rig.client.put("/api/models", json={"config": config}, headers=headers)
        assert response.status_code == 403
        assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    response = rig.client.put(
        "/api/models", json={"config": config}, headers={"Origin": str(rig.client.base_url)}
    )
    assert response.status_code == 200
    saved = rig.client.get("/api/models").json()["config"]
    if change == "new_provider":
        assert saved["providers"][-1]["name"] == "new"
        assert saved["providers"][-1]["api_key_env"] == "AUREUS_KEY_NEW"
    else:
        assert saved["providers"][0][change] == config["providers"][0][change]


def test_organs_and_local_providers_need_no_password_and_order_follows_submission(
    rig: ConfigRig,
) -> None:
    config = saved_config(rig)
    config["models"].reverse()
    config["models"].pop()
    config["organs"]["replyer"]["models"] = ["second"]
    config["providers"].append({"name": "local", "protocol": "openai"})
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200
    raw = tomllib.loads(rig.paths.models_config_file.read_text(encoding="utf-8"))
    assert [m["name"] for m in raw["models"]] == ["second"]
    assert [p["name"] for p in raw["providers"]] == ["cloud", "local"]
    assert "# 第二个模型保持原样" in rig.paths.models_config_file.read_text(encoding="utf-8")


def test_replace_failure_preserves_file_and_restart_flag(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = saved_config(rig)
    config["models"][0]["identifier"] = "changed"

    def fail(*args: Any) -> None:
        raise OSError("disk failed")

    monkeypatch.setattr("aureus.common.toml_edit.os.replace", fail)
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 500
    assert response.json()["detail"] == "写不进配置文件。"
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert list(rig.paths.config_dir.glob("*.tmp")) == []
    assert rig.service.restart_required is False


@pytest.mark.parametrize("failure", ["prepare", "replace"])
@pytest.mark.parametrize("restart_required", [False, True])
def test_failed_reload_preserves_the_file_active_organs_and_restart_flag(
    rig: ConfigRig,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    restart_required: bool,
) -> None:
    config = saved_config(rig)
    original = rig.models.prepare(ModelsConfig.model_validate(config))
    rig.models.apply(original)
    bus = rig.models.bus
    registered = dict(bus._organs)
    if restart_required:
        rig.service.write_runtime({"log_level": "DEBUG"})
    updates: list[frozenset[str]] = []
    rig.models.on_reload = updates.append
    writes: list[ModelsConfig] = []
    real_write = rig.service.write_models

    def write(value: ModelsConfig) -> None:
        writes.append(value)
        real_write(value)

    def fail_prepare(value: ModelsConfig) -> PreparedModels:
        raise ConfigError("新器官构造失败")

    def fail_replace(*args: Any) -> None:
        raise OSError("disk failed")

    monkeypatch.setattr(rig.service, "write_models", write)
    if failure == "prepare":
        monkeypatch.setattr(rig.models, "prepare", fail_prepare)
    else:
        monkeypatch.setattr("aureus.common.toml_edit.os.replace", fail_replace)
    config["models"][0]["identifier"] = "changed-id"
    config["organs"]["planner"] = {"models": ["first"]}
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == (422 if failure == "prepare" else 500)
    expected = "新器官构造失败" if failure == "prepare" else "写不进配置文件。"
    assert response.json()["detail"] == expected
    assert len(writes) == (0 if failure == "prepare" else 1)
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert list(rig.paths.config_dir.glob("*.tmp")) == []
    assert rig.service.restart_required is restart_required
    assert rig.models.bus is bus and bus._organs == registered
    assert rig.models.available_organs == original.available
    assert updates == []


def test_successful_reload_prepares_then_writes_then_applies_on_the_event_loop(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = saved_config(rig)
    original = rig.models.prepare(ModelsConfig.model_validate(config))
    rig.models.apply(original)
    registered = dict(rig.models.bus._organs)
    calls: list[str] = []
    worker_threads: list[int] = []
    apply_threads: list[int] = []
    real_prepare, real_write, real_apply = (
        rig.models.prepare,
        rig.service.write_models,
        rig.models.apply,
    )

    def prepare(value: ModelsConfig) -> PreparedModels:
        worker_threads.append(threading.get_ident())
        assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")
        assert rig.models.bus._organs == registered
        prepared = real_prepare(value)
        calls.append("prepared")
        return prepared

    def write(value: ModelsConfig) -> None:
        worker_threads.append(threading.get_ident())
        assert calls == ["prepared"]
        assert rig.models.bus._organs == registered
        real_write(value)
        assert rig.models.bus._organs == registered
        calls.append("written")

    def apply(value: PreparedModels) -> None:
        asyncio.get_running_loop()
        apply_threads.append(threading.get_ident())
        assert calls == ["prepared", "written"]
        saved = tomllib.loads(rig.paths.models_config_file.read_text(encoding="utf-8"))
        assert saved["models"][0]["identifier"] == "changed-id"
        real_apply(value)
        calls.append("applied")

    monkeypatch.setattr(rig.models, "prepare", prepare)
    monkeypatch.setattr(rig.service, "write_models", write)
    monkeypatch.setattr(rig.models, "apply", apply)
    config["models"][0]["identifier"] = "changed-id"
    config["organs"]["planner"] = {"models": ["first"]}
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200
    assert calls == ["prepared", "written", "applied"]
    assert len(worker_threads) == 2 and len(apply_threads) == 1
    assert all(thread != apply_threads[0] for thread in worker_threads)
    assert rig.models.available_organs == frozenset({"replyer", "planner"})
    assert rig.models.bus._organs["replyer"] is not original.organs[0]


def test_an_unchanged_save_does_not_prepare_or_replace_active_organs(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = saved_config(rig)
    original = rig.models.prepare(ModelsConfig.model_validate(config))
    rig.models.apply(original)
    registered = dict(rig.models.bus._organs)

    def reject_call(*args: Any) -> None:
        raise AssertionError("未改动的配置不应重建或替换器官")

    monkeypatch.setattr(rig.models, "prepare", reject_call)
    monkeypatch.setattr(rig.models, "apply", reject_call)
    monkeypatch.setattr(rig.service, "write_models", reject_call)
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200
    assert rig.models.bus._organs == registered
    assert rig.models.available_organs == original.available


@pytest.mark.parametrize("name", ["planner", "judge", "summarizer"])
def test_other_existing_builtin_organs_cannot_be_removed(rig: ConfigRig, name: str) -> None:
    config = saved_config(rig)
    config["organs"][name] = {"models": []}
    original = ModelsConfig.model_validate(config)
    rig.service.write_models(original)
    rig.models.apply(rig.models.prepare(original))
    before = rig.paths.models_config_file.read_bytes()
    registered = dict(rig.models.bus._organs)
    del config["organs"][name]
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 422
    assert "默认器官不可删除" in response.json()["detail"]
    assert rig.paths.models_config_file.read_bytes() == before
    assert rig.models.bus._organs == registered


def test_legacy_organ_can_be_bound_but_not_removed(rig: ConfigRig) -> None:
    config = saved_config(rig)
    config["organs"]["custom"] = {"models": ["first"]}
    original = ModelsConfig.model_validate(config)
    rig.service.write_models(original)
    rig.models.apply(rig.models.prepare(original))
    before = rig.paths.models_config_file.read_bytes()
    del config["organs"]["custom"]
    assert rig.client.put("/api/models", json={"config": config}).status_code == 422
    assert rig.paths.models_config_file.read_bytes() == before
    assert rig.models.bus.is_registered("custom")
    config["organs"]["custom"] = {"models": []}
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    assert rig.client.get("/api/models").json()["config"]["organs"]["custom"]["models"] == []


def test_web_cannot_register_an_unknown_organ(rig: ConfigRig) -> None:
    config = saved_config(rig)
    before = rig.paths.models_config_file.read_bytes()
    config["organs"]["invented"] = {"models": ["first"]}
    assert rig.client.put("/api/models", json={"config": config}).status_code == 422
    assert rig.paths.models_config_file.read_bytes() == before
    assert not rig.models.bus.is_registered("invented")


def test_new_model_fields_round_trip_and_old_files_use_defaults(rig: ConfigRig) -> None:
    config = saved_config(rig)
    first = config["models"][0]
    assert (first["enabled"], first["price_periods"]) == (True, [])
    assert (first["web_search"], first["extra_params"]) == (False, {})
    assert "thinking" not in first
    first.update(
        enabled=False,
        price_periods=[
            {
                "start": "08:00",
                "end": "12:00",
                "price_in": 1.0,
                "price_out": 2.0,
                "price_cache_in": 0.5,
            }
        ],
        thinking=True,
        web_search=True,
        extra_params={"top_p": 0.8, "stop": ["再见"]},
    )
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 200

    saved = rig.client.get("/api/models").json()["config"]["models"][0]
    assert saved["enabled"] is False
    assert saved["price_periods"] == first["price_periods"]
    assert "thinking" not in saved
    assert saved["web_search"] is True
    assert saved["extra_params"] == {"top_p": 0.8, "stop": ["再见"], "reasoning_effort": "medium"}

    raw = tomllib.loads(rig.paths.models_config_file.read_text(encoding="utf-8"))
    assert raw["models"][0]["enabled"] is False
    assert raw["models"][0]["price_periods"][0]["start"] == "08:00"
    assert "thinking" not in raw["models"][0]
    assert raw["models"][0]["extra_params"] == saved["extra_params"]
    # 没改的模型保持旧文件的样子，默认值不写进文件。
    assert "enabled" not in raw["models"][1]
    assert "price_periods" not in raw["models"][1]
    assert "thinking" not in raw["models"][1]
    assert "web_search" not in raw["models"][1]
    assert "extra_params" not in raw["models"][1]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("overlap", "不能重叠"),
        ("core", "核心请求字段"),
        ("size", "最多 8192 字节"),
        ("type", "thinking"),
    ],
)
def test_invalid_new_model_fields_are_rejected_without_writing(
    rig: ConfigRig, change: str, expected: str
) -> None:
    config = saved_config(rig)
    model = config["models"][0]
    if change == "overlap":
        model["price_periods"] = [
            {
                "start": "08:00",
                "end": "12:00",
                "price_in": 1.0,
                "price_out": 2.0,
                "price_cache_in": 0.5,
            },
            {
                "start": "11:00",
                "end": "13:00",
                "price_in": 1.0,
                "price_out": 2.0,
                "price_cache_in": 0.5,
            },
        ]
    elif change == "core":
        model["extra_params"] = {"messages": []}
    elif change == "size":
        model["extra_params"] = {"big": "x" * 9000}
    else:
        model["thinking"] = "maybe"
    response = rig.client.put("/api/models", json={"config": config})
    assert response.status_code == 422
    assert expected in response.json()["detail"]
    assert rig.paths.models_config_file.read_bytes() == ORIGINAL.encode("utf-8")


def test_retained_model_capabilities_and_inactive_settings_round_trip(rig: ConfigRig) -> None:
    config = saved_config(rig)
    config["providers"].append({"name": "other", "protocol": "anthropic"})
    config["models"][0]["vision"] = True
    config["models"][1]["enabled"] = False
    config["models"].append(
        {
            "name": "blocked",
            "kind": "embedding",
            "provider": "other",
            "identifier": "blocked",
            "temperature": 0.6,
            "max_tokens": 451,
            "web_search": True,
            "reasoning_levels": ["high"],
            "extra_params": {"reasoning_effort": "high"},
        }
    )
    config["organs"]["vlm"] = {"models": ["second", "first"]}
    config["organs"]["text_embedding"] = {
        "models": ["blocked"],
        "reasoning_effort": "low",
        "max_tokens": 145,
        "temperature": 0.2,
    }
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    initial = rig.client.get("/api/models").json()
    assert initial["eligible_models"]["vlm"] == ["first"]
    assert initial["eligible_models"]["text_embedding"] == []
    assert initial["language_curation_enabled"] and initial["expression_rerank_enabled"]
    assert initial["applied_vision_organs"] == ["replyer"]
    assert initial["probe_capabilities"]["first"][:3] == ["text", "vision", "tools"]
    assert initial["local_expression_embedding"] is False
    assert "vlm" in initial["applied_organs"] and "text_embedding" not in initial["applied_organs"]
    assert any("text_embedding没有本地可用路线" in w for w in initial["warnings"])
    config = initial["config"]
    config["models"][0]["vision"] = False
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    after = rig.client.get("/api/models").json()
    assert after["applied_vision_organs"] == []
    assert "vlm" not in after["applied_organs"] and after["eligible_models"]["vlm"] == []
    assert after["config"]["organs"] == config["organs"]
    assert after["config"]["models"][-1] == config["models"][-1]
    assert after["config"]["organs"]["vlm"]["models"] == ["second", "first"]


def test_delayed_model_put_cannot_replace_new_binding(rig: ConfigRig) -> None:
    base = saved_config(rig)
    other = rig.client.get("/api/models").json()["config"]
    other["organs"]["replyer"]["models"] = ["second"]
    assert rig.client.put("/api/models", json={"config": other, "expected_config": base}).is_success
    newer = rig.client.get("/api/models").json()["config"]
    stale = base | {"organs": {"replyer": base["organs"]["replyer"] | {"temperature": 0.4}}}
    assert (
        rig.client.put("/api/models", json={"config": stale, "expected_config": base}).status_code
        == 409
    )
    assert rig.client.get("/api/models").json()["config"] == newer
    fresh = newer | {"organs": {"replyer": newer["organs"]["replyer"] | {"temperature": 0.4}}}
    assert rig.client.put(
        "/api/models", json={"config": fresh, "expected_config": newer}
    ).is_success
    assert rig.client.get("/api/models").json()["config"] == fresh
