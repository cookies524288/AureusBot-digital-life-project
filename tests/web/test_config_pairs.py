"""R43 regression tests for cross-file constraints and reload ordering."""

import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aureus.common import HeartbeatConfig, RuntimeConfig, load_runtime_config
from aureus.core.runtime import _build_organ_bus
from aureus.heartbeat.subagent import SubagentConfig
from aureus.organs import KeyResolver
from aureus.web.config_files import ConfigService
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    made = ConfigRig(tmp_path)
    made.log_in()
    try:
        yield made
    finally:
        made.close()


def _models(timeout: int = 120) -> dict[str, Any]:
    return {
        "providers": [{"name": "local", "protocol": "openai", "timeout_seconds": timeout}],
        "models": [{"name": "chosen", "identifier": "fake", "provider": "local", "vision": True}],
        "organs": {name: {"models": ["chosen"]} for name in ("planner", "replyer", "vlm")},
    }


def _cold_registration(rig: ConfigRig) -> list[str]:
    heartbeat = load_runtime_config(rig.paths).heartbeat
    runtime = _build_organ_bus(
        rig.paths,
        heartbeat,
        KeyResolver(rig.paths.env_file, environ={}),
        fake_organs=False,
        clock=rig.clock,
    )
    return list(runtime.bus.list_organs())


def test_models_first_compare_inherited_timeout_and_registration(rig: ConfigRig) -> None:
    result = rig.client.put("/api/models", json={"config": _models()})
    assert result.status_code == 200
    assert not result.json()["restart_required"]
    path = rig.paths.runtime_config_file
    for changes, reason in [
        ({"thought_deadline_seconds": 30}, "first_token_timeout_seconds"),
        ({"planner_subagent_enabled": False, "planner_subagent_organ": "unknown"}, "子代理"),
    ]:
        denied = rig.client.put("/api/config", json={"changes": {"heartbeat": changes}})
        assert denied.status_code == 422 and reason in denied.json()["detail"]
        assert not path.exists()
        assert not rig.service.restart_required

    for deadline in (31, 0):
        changes = {"thought_deadline_seconds": deadline, "planner_subagent_organ": ""}
        result = rig.client.put("/api/config", json={"changes": {"heartbeat": changes}})
        assert result.status_code == 200 and result.json()["restart_required"]
        assert load_runtime_config(rig.paths).heartbeat.thought_deadline_seconds == deadline
        assert rig.service.runtime.heartbeat.thought_deadline_seconds == 180
        assert "planner" in _cold_registration(rig)


def test_pending_deadline_and_delegated_route_guard_hot_save(rig: ConfigRig) -> None:
    models = _models(21)
    assert rig.client.put("/api/models", json={"config": models}).status_code == 200
    pending = {
        "thought_deadline_seconds": 30,
        "planner_subagent_enabled": False,
        "planner_subagent_organ": "vlm",
    }
    saved = rig.client.put("/api/config", json={"changes": {"heartbeat": pending}})
    assert saved.status_code == 200 and saved.json()["restart_required"]
    assert not rig.service.runtime.heartbeat.planner_subagent_organ
    before = rig.paths.models_config_file.read_bytes()
    for invalid in (_models(), _models(21)):
        if invalid["providers"][0]["timeout_seconds"] == 21:
            invalid["models"][0]["vision"] = False
        denied = rig.client.put("/api/models", json={"config": invalid})
        assert denied.status_code == 422
        assert rig.paths.models_config_file.read_bytes() == before
        assert rig.models.bus.is_registered("vlm")
    models["providers"][0]["first_token_timeout_seconds"] = 0
    accepted = rig.client.put("/api/models", json={"config": models})
    assert accepted.status_code == 200
    assert "vlm" in _cold_registration(rig)
    assert (
        rig.client.get("/api/config").json()["config"]["heartbeat"]["planner_subagent_organ"]
        == "vlm"
    )


def test_hot_save_still_checks_running_delegated_route(tmp_path: Path) -> None:
    running = RuntimeConfig(heartbeat=HeartbeatConfig(planner_subagent_organ="vlm"))
    rig = ConfigRig(tmp_path, runtime=running)
    try:
        rig.log_in()
        models = _models()
        assert rig.client.put("/api/models", json={"config": models}).status_code == 200
        before = rig.paths.models_config_file.read_bytes()
        models["models"][0]["enabled"] = False
        result = rig.client.put("/api/models", json={"config": models})
        assert result.status_code == 422 and "vlm" in result.json()["detail"]
        assert rig.models.bus.is_registered("vlm")
        assert rig.paths.models_config_file.read_bytes() == before
    finally:
        rig.close()


@pytest.mark.parametrize("all_fields", [False, True])
def test_restores_validate_pair_before_replace(rig: ConfigRig, all_fields: bool) -> None:
    path = rig.paths.runtime_config_file
    path.write_text("[heartbeat]\nthought_deadline_seconds = 30\n", encoding="utf-8")
    before = path.read_bytes()
    route = "/api/config/restore-defaults" if all_fields else "/api/config/restore-default"
    body = rig.reviewed_reset() if all_fields else {"field": "heartbeat.thought_deadline_seconds"}
    rig.paths.models_config_file.write_text("[[providers]]", encoding="utf-8")
    assert rig.client.post(route, json=body).status_code == 422
    assert path.read_bytes() == before and not rig.service.restart_required
    rig.paths.models_config_file.write_text(
        "[organs.planner]\nmodels = []\n[organs.replyer]\nmodels = []\n", encoding="utf-8"
    )
    result = rig.client.post(route, json=body)
    assert result.status_code == 200 and not result.json()["restart_required"]
    assert load_runtime_config(rig.paths).heartbeat.thought_deadline_seconds == 180
    assert "planner" in _cold_registration(rig)


def test_j05_operation_receipts_and_running_values_survive_navigation(rig: ConfigRig) -> None:
    client = rig.client
    assert client.get("/api/config").json()["pending_runtime"] == {}
    changes = {"log_level": "DEBUG", "web": {"session_days": 12}}
    edited = client.put("/api/config", json={"changes": changes, "password": GOOD})
    assert edited.json()["restart_required"]
    reverted = client.put("/api/config", json={"changes": {"log_level": "INFO"}})
    assert reverted.json()["changed"] == ["log_level"] and not reverted.json()["restart_required"]
    assert client.get("/api/overview").json()["restart_required"]
    models = _models(21)
    hot = client.put("/api/models", json={"config": models})
    assert hot.json()["changed"] and not hot.json()["restart_required"]
    assert rig.models.bus.is_registered("vlm")
    repeated = client.put("/api/models", json={"config": models})
    assert not repeated.json()["changed"] and not repeated.json()["restart_required"]
    view = client.get("/api/config").json()
    assert view["pending_runtime"] == {"web.session_days": rig.service.runtime.web.session_days}
    assert view["config"]["web"]["session_days"] == 12
    cold = ConfigService(rig.paths, load_runtime_config(rig.paths))
    assert cold.view_runtime()["pending_runtime"] == {} and not cold.restart_required
    assert cold.runtime.web.session_days == 12

    reset = "/api/config/restore-default"
    body = rig.reviewed_field("web.session_days")
    assert client.post(reset, json={**body, "password": "wrong"}).status_code == 403
    assert client.get("/api/config").json()["pending_runtime"] == view["pending_runtime"]
    result = client.post(reset, json={**body, "password": GOOD})
    assert result.json()["changed"] and not result.json()["restart_required"]
    assert not client.get("/api/overview").json()["restart_required"]
    assert client.get("/api/config").json()["pending_runtime"] == {}


def test_explicit_blank_inheritance_and_removing_nullable_overrides(rig: ConfigRig) -> None:
    client = rig.client
    assert client.put("/api/models", json={"config": _models(21)}).status_code == 200
    prior = {
        "heartbeat": {"planner_subagent_organ": "vlm"},
        "exploration": {"search_provider": "searxng", "search_endpoint": "https://example.test"},
        "safety": {"monthly_token_limit": 500},
        "time": {"timezone": "UTC"},
    }
    assert client.put("/api/config", json={"changes": prior, "password": GOOD}).status_code == 200
    path = rig.paths.runtime_config_file
    before = path.read_bytes()
    clear = {
        "heartbeat": {"planner_subagent_organ": ""},
        "exploration": {"search_endpoint": ""},
        "safety": {"monthly_token_limit": None},
        "time": {"timezone": None},
    }
    assert client.put("/api/config", json={"changes": clear}).status_code == 403
    assert client.put("/api/config", json={"changes": clear, "password": GOOD}).status_code == 422
    assert path.read_bytes() == before
    clear["exploration"]["search_provider"] = "none"
    result = client.put("/api/config", json={"changes": clear, "password": GOOD})
    assert result.status_code == 200 and not result.json()["restart_required"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "timezone" not in raw.get("time", {})
    assert "monthly_token_limit" not in raw.get("safety", {})
    assert raw["exploration"]["search_endpoint"] == ""
    assert raw["heartbeat"]["planner_subagent_organ"] == ""
    cold = load_runtime_config(rig.paths)
    assert cold.time.timezone is None and cold.safety.monthly_token_limit is None
    assert SubagentConfig.from_planner(cold.heartbeat).organ_id == "planner"
    assert not client.get("/api/config").json()["pending_runtime"]
    assert client.put("/api/config", json={"changes": clear}).json()["changed"] == []
    assert client.put("/api/config", json={"changes": {"log_level": None}}).status_code == 422
    assert (
        client.post(
            "/api/config/restore-default", json={"field": "exploration.search_endpoint"}
        ).status_code
        == 422
    )
