"""通过真实网页配置接口和启动加载器验收逐项恢复（D91）。"""

import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from aureus.common import HeartbeatConfig, RuntimeConfig, load_runtime_config, shutdown_logging
from aureus.core.runtime import open_core
from aureus.organs import load_models_config
from tests.common.test_config_metadata import runtime_fields
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD
from tests.web.test_web_acceptance_flow import IDENTITY

RUNTIME_RESTORE = "/api/config/restore-default"
RUNTIME_RESTORE_ALL = "/api/config/restore-defaults"
MODEL_RESTORE = "/api/models/restore-default"


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    made = ConfigRig(tmp_path)
    made.log_in()
    try:
        yield made
    finally:
        made.close()


def test_learning_defaults_preserve_explicit_values_until_restored(rig: ConfigRig) -> None:
    fields = {
        "language.expression_quality_enabled": (False, True),
        "heartbeat.qq_emoji_visual_enabled": (False, True),
        "heartbeat.qq_emoji_collection_enabled": (True, False),
        "heartbeat.qq_emoji_registration_limit": (64, 500),
        "heartbeat.qq_emoji_inbound_match_enabled": (False, True),
        "heartbeat.qq_emoji_inbound_match_threshold": (0.95, 0.90),
        "heartbeat.qq_emoji_inbound_match_margin": (0.08, 0.03),
        "heartbeat.quote_auto_enabled": (False, True),
        "heartbeat.quote_distance_threshold": (17, 8),
        "heartbeat.quote_max_age_seconds": (0, 120),
    }
    overrides: dict[str, dict[str, bool | int | float]] = {}
    fresh = rig.client.get("/api/config").json()["config"]
    for path, (old, default) in fields.items():
        section, name = path.split(".")
        assert fresh[section][name] == default
        overrides.setdefault(section, {})[name] = old
    assert rig.client.put("/api/config", json={"changes": overrides}).status_code == 200
    for path, (old, default) in fields.items():
        section, name = path.split(".")
        assert load_runtime_config(rig.paths).model_dump()[section][name] == old
        restored = rig.client.post(RUNTIME_RESTORE, json=rig.reviewed_field(path))
        assert restored.json()["value"] == default
        assert load_runtime_config(rig.paths).model_dump()[section][name] == default


def test_runtime_restore_removes_only_that_override_and_restart_reads_new_defaults(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = rig.paths.runtime_config_file
    rig.paths.identity_file.write_text(IDENTITY, encoding="utf-8")
    identity = rig.paths.identity_file.read_bytes()
    assert rig.client.get("/api/config").json()["exists"] is False
    assert rig.client.post(RUNTIME_RESTORE, json={"field": "log_level"}).json()["changed"] is False
    assert not path.exists()
    # 与旧默认碰巧相同的显式值也要保留。
    path.write_text("[heartbeat]\nsaving_message_limit = 10 # 显式覆盖\n", encoding="utf-8")
    response = rig.client.put(
        "/api/config",
        json={
            "changes": {
                "heartbeat": {
                    "tick_interval_seconds": 13,
                    "recent_message_limit": 27,
                }
            }
        },
    )
    assert response.status_code == 200
    field = "heartbeat.tick_interval_seconds"
    assert rig.client.post(RUNTIME_RESTORE, json={"field": field}).json() == {
        "value": HeartbeatConfig().tick_interval_seconds,
        "changed": True,
        "restart_required": False,
    }
    raw = path.read_text(encoding="utf-8")
    assert "# 显式覆盖" in raw
    assert tomllib.loads(raw)["heartbeat"] == {
        "saving_message_limit": 10,
        "recent_message_limit": 27,
    }
    assert rig.paths.identity_file.read_bytes() == identity
    assert load_runtime_config(rig.paths).heartbeat.recent_message_limit == 27

    fields = HeartbeatConfig.model_fields
    for name, default in (
        ("tick_interval_seconds", 99.0),
        ("low_message_limit", 6),
        ("saving_message_limit", 11),
    ):
        monkeypatch.setattr(fields[name], "default", default)
    try:
        HeartbeatConfig.model_rebuild(force=True)
        RuntimeConfig.model_rebuild(force=True)
        assert rig.client.post(RUNTIME_RESTORE, json={"field": field}).json()["value"] == 99.0
        assert path.read_text(encoding="utf-8") == raw
        with open_core(rig.paths, fake_organs=True, clock=rig.clock, to_console=False) as core:
            heartbeat = core.settings.runtime.heartbeat
            assert heartbeat.tick_interval_seconds == 99.0
            assert heartbeat.low_message_limit == 6
            assert heartbeat.saving_message_limit == 10
            assert heartbeat.recent_message_limit == 27
    finally:
        monkeypatch.undo()
        HeartbeatConfig.model_rebuild(force=True)
        RuntimeConfig.model_rebuild(force=True)
        shutdown_logging()


def test_inbox_read_limit_saves_and_restores_live(rig: ConfigRig) -> None:
    client = rig.client
    path = rig.paths.runtime_config_file
    assert client.get("/api/config").json()["config"]["heartbeat"]["inbox_read_limit"] == 15

    saved = client.put(
        "/api/config",
        json={"changes": {"heartbeat": {"inbox_read_limit": 72, "recent_message_limit": 27}}},
    )
    assert saved.status_code == 200
    assert saved.json()["restart_required"] is False
    assert rig.service.runtime.heartbeat.inbox_read_limit == 72
    assert client.get("/api/config").json()["config"]["heartbeat"]["inbox_read_limit"] == 72
    assert load_runtime_config(rig.paths).heartbeat.inbox_read_limit == 72

    before = path.read_bytes()
    for invalid in (0, 201, 35.5):
        rejected = client.put(
            "/api/config", json={"changes": {"heartbeat": {"inbox_read_limit": invalid}}}
        )
        assert rejected.status_code == 422
    assert path.read_bytes() == before

    restored = client.post(RUNTIME_RESTORE, json={"field": "heartbeat.inbox_read_limit"})
    assert restored.status_code == 200
    assert restored.json() == {"value": 15, "changed": True, "restart_required": False}
    assert rig.service.runtime.heartbeat.inbox_read_limit == 15
    assert tomllib.loads(path.read_text(encoding="utf-8"))["heartbeat"] == {
        "recent_message_limit": 27,
    }
    assert client.get("/api/config").json()["config"]["heartbeat"]["inbox_read_limit"] == 15
    assert load_runtime_config(rig.paths).heartbeat.inbox_read_limit == 15


@pytest.mark.parametrize(
    "field",
    [
        "memory.enabled",
        "memory.recall_enabled",
        "memory.heuristic_recall_enabled",
        "memory.heuristic_topic_enabled",
        "memory.replyer_automatic_facts_enabled",
        "memory.heuristic_impression_window",
        "memory.heuristic_impression_min_interval_seconds",
        "memory.heuristic_profile_max_results",
        "memory.heuristic_max_results",
        "memory.heuristic_profile_chars",
        "memory.recall_feedback_enabled",
        "memory.index_batch",
        "memory.consolidation_enabled",
        "memory.consolidation_extract_enabled",
        "memory.consolidation_batch",
        "memory.conversation_batch",
        "memory.consolidation_min_interval_seconds",
        "memory.consolidation_attempt_limit",
        "memory.person_fact_writeback_enabled",
        "memory.semantic_deduplication_enabled",
        "memory.conversation_episodes_enabled",
        "memory.consolidation_half_life_days",
        "memory.reinforcement_enabled",
        "memory.reinforcement_max_half_life_days",
        "language.recall_enabled",
    ],
)
def test_language_and_memory_restore_preserves_other_overrides(rig: ConfigRig, field: str) -> None:
    changes = {
        "memory": {
            "enabled": False,
            "recall_enabled": False,
            "heuristic_recall_enabled": False,
            "heuristic_topic_enabled": False,
            "replyer_automatic_facts_enabled": False,
            "heuristic_impression_window": 16,
            "heuristic_impression_min_interval_seconds": 60,
            "heuristic_profile_max_results": 0,
            "heuristic_max_results": 2,
            "heuristic_profile_chars": 160,
            "recall_feedback_enabled": False,
            "index_batch": 321,
            "consolidation_enabled": False,
            "consolidation_extract_enabled": False,
            "consolidation_batch": 32,
            "conversation_batch": 48,
            "consolidation_min_interval_seconds": 3600,
            "consolidation_attempt_limit": 1,
            "person_fact_writeback_enabled": False,
            "semantic_deduplication_enabled": False,
            "conversation_episodes_enabled": False,
            "consolidation_half_life_days": 15.0,
            "reinforcement_enabled": False,
            "reinforcement_max_half_life_days": 90.0,
        },
        "language": {
            "recall_enabled": False,
        },
    }
    client = rig.client
    assert client.put("/api/config", json={"changes": changes}).status_code == 200
    path = rig.paths.runtime_config_file
    assert tomllib.loads(path.read_text(encoding="utf-8")) == changes
    section, name = field.split(".")
    defaults = RuntimeConfig().model_dump()
    default = defaults[section][name]
    assert changes[section].pop(name) != default
    restored = client.post(RUNTIME_RESTORE, json=rig.reviewed_field(field))
    assert restored.status_code == 200
    assert restored.json() == {"value": default, "changed": True, "restart_required": False}
    assert tomllib.loads(path.read_text(encoding="utf-8")) == changes
    page_config = client.get("/api/config").json()["config"]
    loaded = load_runtime_config(rig.paths).model_dump()
    metadata = runtime_fields()
    for group, values in changes.items():
        expected = {**defaults[group], **values}
        assert page_config[group] == {
            key: value
            for key, value in expected.items()
            if not metadata[f"{group}.{key}"]["x-aureus-meta"]["hidden"]
        }
        assert loaded[group] == expected


@pytest.mark.parametrize("edit_first", [True, False])
def test_legacy_recall_settings_share_one_control(rig: ConfigRig, edit_first: bool) -> None:
    path = rig.paths.runtime_config_file
    original = "[memory]\nheuristic_fact_max_results = 4\nquery_default_limit = 9\n"
    path.write_text(original, encoding="utf-8")
    client = rig.client
    view = client.get("/api/config").json()
    properties = view["schema"]["$defs"]["MemoryConfig"]["properties"]
    assert properties["heuristic_max_results"]["default"] == 5
    assert view["config"]["memory"]["heuristic_max_results"] == 7
    retired = "heuristic_fact_max_results"
    assert retired not in properties and retired not in view["config"]["memory"]
    for changes in ({"memory": {retired: 1}}, {f"memory.{retired}": 1}):
        assert client.put("/api/config", json={"changes": changes}).status_code == 403
    assert client.post(RUNTIME_RESTORE, json={"field": f"memory.{retired}"}).status_code == 403
    assert path.read_text(encoding="utf-8") == original
    if edit_first:
        update = {"memory": {"heuristic_max_results": 6}}
        assert client.put("/api/config", json={"changes": update}).status_code == 200
        assert load_runtime_config(rig.paths).memory.heuristic_max_results == 6
        assert retired not in tomllib.loads(path.read_text(encoding="utf-8"))["memory"]
    restored = client.post(RUNTIME_RESTORE, json={"field": "memory.heuristic_max_results"})
    assert restored.json() == {"value": 5, "changed": True, "restart_required": False}
    assert tomllib.loads(path.read_text(encoding="utf-8"))["memory"] == {"query_default_limit": 9}
    assert load_runtime_config(rig.paths).memory.heuristic_max_results == 5


@pytest.mark.parametrize("legacy_limit", [1, 20])
def test_removed_memory_controls_are_file_only(rig: ConfigRig, legacy_limit: int) -> None:
    path = rig.paths.runtime_config_file
    original = f"[memory]\nmax_results = {legacy_limit}\nremoval_operations_enabled = false\n"
    path.write_text(original, encoding="utf-8")
    view = rig.client.get("/api/config").json()
    properties = view["schema"]["$defs"]["MemoryConfig"]["properties"]
    assert "max_results" in view["schema"]["$defs"]["ExplorationConfig"]["properties"]
    for field, value in (("max_results", legacy_limit), ("removal_operations_enabled", True)):
        assert field not in properties and field not in view["config"]["memory"]
        assert (
            rig.client.put("/api/config", json={"changes": {"memory": {field: value}}}).status_code
            == 403
        )
        assert (
            rig.client.post(RUNTIME_RESTORE, json={"field": "memory." + field}).status_code == 403
        )
    assert path.read_text(encoding="utf-8") == original


def test_legacy_language_learning_setting_is_not_visible_or_restorable(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    original = "[language]\nlearning_enabled = false\nreference_chars = 1000\n"
    path.write_text(original, encoding="utf-8")
    client = rig.client
    setting = "language.learning_enabled"
    view = client.get("/api/config").json()
    assert "learning_enabled" not in view["config"]["language"]
    assert "learning_enabled" not in view["schema"]["$defs"]["LanguageConfig"]["properties"]
    assert (
        client.put(
            "/api/config", json={"changes": {"language": {"learning_enabled": True}}}
        ).status_code
        == 403
    )
    assert client.post(RUNTIME_RESTORE, json={"field": setting}).status_code == 403
    assert path.read_text(encoding="utf-8") == original


def test_settings_page_has_no_reference_chars(rig: ConfigRig) -> None:
    """设置页字段表不再有语言参考字数上限，旧文件照常读取（D120）。"""
    path = rig.paths.runtime_config_file
    original = "[language]\nreference_chars = 1500\n"
    path.write_text(original, encoding="utf-8")
    view = rig.client.get("/api/config").json()
    assert "reference_chars" not in view["config"]["language"]
    assert "reference_chars" not in view["schema"]["$defs"]["LanguageConfig"]["properties"]
    for changes in (
        {"language": {"reference_chars": 900}},
        {"language.reference_chars": 900},
    ):
        assert rig.client.put("/api/config", json={"changes": changes}).status_code == 403
    restored = rig.client.post(RUNTIME_RESTORE, json={"field": "language.reference_chars"})
    assert restored.status_code == 403
    assert path.read_text(encoding="utf-8") == original


def test_model_transport_switches_round_trip_without_clearing_temperatures(rig: ConfigRig) -> None:
    path = rig.paths.models_config_file
    path.write_text(
        '[[providers]]\nname = "local"\nprotocol = "openai"\n'
        '[[models]]\nname = "m"\nidentifier = "m"\nprovider = "local"\n'
        '[organs.replyer]\nmodels = ["m"]\ntemperature = 0.6\n',
        encoding="utf-8",
    )
    response = rig.client.get("/api/models").json()
    config = response["config"]
    for model in (response["defaults"]["models"], config["models"][0]):
        assert model["send_temperature"] is True
        assert model["force_stream"] is False

    config["models"][0].update(temperature=0, send_temperature=False, force_stream=True)
    assert rig.client.put("/api/models", json={"config": config}).status_code == 200
    saved = rig.client.get("/api/models").json()["config"]
    assert saved == config
    loaded = load_models_config(rig.paths)
    assert loaded.models[0].temperature == 0
    assert loaded.models[0].send_temperature is False
    assert loaded.models[0].force_stream is True
    assert loaded.organs["replyer"].temperature == 0.6

    saved["models"][0].update(send_temperature=True, force_stream=False)
    assert rig.client.put("/api/models", json={"config": saved}).status_code == 200
    assert rig.client.get("/api/models").json()["config"] == saved
    assert load_models_config(rig.paths).routes_for("replyer")[0].temperature == 0


def test_model_edit_preserves_sparse_values_and_has_no_restore(rig: ConfigRig) -> None:
    path = rig.paths.models_config_file
    path.write_text(
        '[[providers]]\nname = "local"\nprotocol = "openai"\ntimeout_seconds = 21\n'
        '[[models]]\nname = "m"\nidentifier = "m"\nprovider = "local"\n'
        'tool_calls = true # 旧配置\n[organs.replyer]\nmodels = ["m"]\n',
        encoding="utf-8",
    )
    config = rig.client.get("/api/models").json()["config"]
    config["providers"][0]["max_retry"] = 7
    config["models"][0]["temperature"] = 0.4
    config["models"][0]["name"] = "renamed"
    config["organs"]["replyer"]["models"] = ["renamed"]
    config["organs"]["replyer"]["max_tokens"] = 200
    assert (
        rig.client.put(
            "/api/models", json={"config": config, "rename": ["models", "m", "renamed"]}
        ).status_code
        == 200
    )
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert set(raw["models"][0]) == {"name", "identifier", "provider", "tool_calls", "temperature"}
    assert "strategy" not in raw["organs"]["replyer"]
    assert "# 旧配置" in path.read_text(encoding="utf-8")

    before = path.read_bytes()
    for section, name, field in (
        ("providers", "local", "timeout_seconds"),
        ("models", "renamed", "temperature"),
        ("organs", "replyer", "models"),
    ):
        params = {"section": section, "name": name, "field": field}
        assert rig.client.post(MODEL_RESTORE, json=params).status_code == 404
    assert path.read_bytes() == before
    loaded = load_models_config(rig.paths)
    assert loaded.providers[0].timeout_seconds == 21.0
    assert loaded.providers[0].max_retry == 7
    assert loaded.routes_for("replyer")[0].max_tokens == 200


def test_restore_permissions_unknown_keys_and_invalid_result_keep_files(rig: ConfigRig) -> None:
    runtime = rig.paths.runtime_config_file
    runtime.write_text("[web]\nport = 30000\nsession_days = 12\n", encoding="utf-8")
    before = runtime.read_bytes()
    assert rig.client.post(RUNTIME_RESTORE, json={"field": "web.port"}).status_code == 403
    assert rig.client.post(RUNTIME_RESTORE, json={"field": ".config_version"}).status_code == 422
    assert rig.client.post(RUNTIME_RESTORE, json={"field": "web.session_days"}).status_code == 403
    assert rig.client.post(RUNTIME_RESTORE, json={"field": "identity.name"}).status_code == 422
    assert runtime.read_bytes() == before
    assert (
        rig.client.post(RUNTIME_RESTORE, json=rig.reviewed_field("web.session_days")).status_code
        == 200
    )
    assert tomllib.loads(runtime.read_text(encoding="utf-8"))["web"] == {"port": 30000}


def test_restore_requires_login_and_non_default_password(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path, password_set=False)
    try:
        for endpoint in (RUNTIME_RESTORE, RUNTIME_RESTORE_ALL):
            assert rig.client.post(endpoint, json={}).status_code == 401
        rig.log_in("admin")
        for endpoint in (RUNTIME_RESTORE, RUNTIME_RESTORE_ALL):
            assert rig.client.post(endpoint, json={}).status_code == 403
    finally:
        rig.close()


def test_restore_all_requires_password_and_honors_the_shared_limit(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = rig.paths.runtime_config_file
    before = b'log_level = "DEBUG"\n'
    path.write_bytes(before)

    def reject_touch(_token: str) -> bool:
        pytest.fail("加载设置和执行总重置不应续期或清理登录状态")

    with monkeypatch.context() as context:
        context.setattr(rig.sessions, "touch", reject_touch)
        assert rig.client.get("/api/config").json()["pending_runtime"] == {"log_level": "INFO"}
        for body in ({}, {"password": "wrong"}, {"password": "wrong"}):
            response = rig.client.post(RUNTIME_RESTORE_ALL, json=body)
            assert response.status_code == 403
            assert response.json()["detail"] == "密码不对。"
            assert path.read_bytes() == before
        response = rig.client.post(RUNTIME_RESTORE_ALL, json={"password": GOOD})
        assert response.status_code == 429 and "Retry-After" in response.headers
    assert (
        rig.client.post(RUNTIME_RESTORE, json=rig.reviewed_field("web.session_days")).status_code
        == 429
    )
    assert path.read_bytes() == before
    assert rig.service.restart_required  # The file already differed before the denied requests.


def test_restore_all_removes_only_settings_overrides(rig: ConfigRig) -> None:
    paths = rig.paths
    kept_files = {
        paths.identity_file: IDENTITY.encode("utf-8"),
        paths.models_config_file: (
            b'# synthetic model settings\n[[providers]]\nname = "sample"\nprotocol = "openai"\n'
        ),
        paths.home / "prompts.toml": b"# synthetic prompt settings\n",
        paths.data_dir / "sample.txt": b"synthetic data",
    }
    for path, content in kept_files.items():
        path.write_bytes(content)
    paths.runtime_config_file.write_bytes(
        b'# keep this note\nconfig_version = 1\nlog_level = "DEBUG"\n'
        b'[heartbeat]\nadvance_biomodel = true\nplan_organ = "old"\n'
        b"inbox_read_limit = 72\n[cortisol]\nenabled = true\n"
        b"[hormones]\nanger_half_life_seconds = 731.0 # keep duration\njoy_enabled = false\n"
        b"[mood]\nhalf_life_seconds = 18000.0\nenabled = false\n"
        b'[exploration]\nsearch_endpoint = "https://search.example.test"\n'
        b"[web]\nport = 30000 # keep this comment\nsession_days = 12\n"
        b"[safety]\nmax_calls_per_minute = 21\n"
    )
    response = rig.client.post(
        RUNTIME_RESTORE_ALL, json={**rig.reviewed_reset(), "changes": {"web": {"port": 12345}}}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["changed"] == [
        "heartbeat.inbox_read_limit",
        "hormones.joy_enabled",
        "log_level",
        "mood.enabled",
    ]
    assert data["restart_required"] is False
    assert rig.service.restart_required  # The search endpoint remains a pending override.
    assert data["config"] == rig.client.get("/api/config").json()["config"]
    assert "advance_biomodel" not in data["config"]["heartbeat"]
    assert data["config"]["log_level"] == RuntimeConfig().log_level
    assert data["config"]["heartbeat"]["inbox_read_limit"] == HeartbeatConfig().inbox_read_limit
    text = paths.runtime_config_file.read_text(encoding="utf-8")
    raw = tomllib.loads(text)
    assert raw.pop("safety") == {"max_calls_per_minute": 21}
    assert raw == {
        "config_version": 1,
        "heartbeat": {"advance_biomodel": True, "plan_organ": "old"},
        "cortisol": {"enabled": True},
        "hormones": {"anger_half_life_seconds": 731.0},
        "mood": {"half_life_seconds": 18000.0},
        "exploration": {"search_endpoint": "https://search.example.test"},
        "web": {"port": 30000, "session_days": 12},
    }
    assert "# keep this note" in text and "# keep this comment" in text
    assert "anger_half_life_seconds = 731.0 # keep duration" in text
    assert all(path.read_bytes() == content for path, content in kept_files.items())
    assert rig.timeline.count_records() == 0
    rig.auth.confirm_password(GOOD, "127.0.0.1")


def test_restore_all_with_nothing_to_restore_does_not_create_a_file(rig: ConfigRig) -> None:
    response = rig.client.post(RUNTIME_RESTORE_ALL, json=rig.reviewed_reset())
    assert response.status_code == 200
    assert response.json()["changed"] == []
    assert response.json()["restart_required"] is False
    assert not rig.paths.runtime_config_file.exists()


def test_restore_all_disk_failure_keeps_every_override(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = rig.paths.runtime_config_file
    before = b'log_level = "DEBUG"\n[web]\nsession_days = 12\n'
    path.write_bytes(before)

    def fail_replace(_source: str, _destination: Path) -> None:
        raise OSError("synthetic replacement error")

    monkeypatch.setattr("aureus.common.toml_edit.os.replace", fail_replace)
    response = rig.client.post(RUNTIME_RESTORE_ALL, json=rig.reviewed_reset())
    assert response.status_code == 500
    assert path.read_bytes() == before
    assert not rig.service.restart_required
    assert list(rig.paths.config_dir.glob("*.tmp")) == []


def test_web_keeps_legacy_settings_off_the_page_and_preserves_file(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    legacy = {
        "advance_biomodel": True,
        "planning_enabled": False,
        "roleplay_mode": True,
        "plan_organ": "custom-plan",
        "reply_organ": "custom-reply",
    }
    legacy_toml = (
        "[heartbeat]\nadvance_biomodel = true\nplanning_enabled = false\nroleplay_mode = true\n"
        'plan_organ = "custom-plan"\nreply_organ = "custom-reply"\n'
        '[exploration]\nsearch_endpoint = "https://search.example.test"\n'
    )
    path.write_bytes(legacy_toml.encode("utf-8"))
    view = rig.client.get("/api/config").json()
    assert not set(legacy).intersection(view["config"]["heartbeat"])
    assert not set(legacy).intersection(view["schema"]["$defs"]["HeartbeatConfig"]["properties"])
    assert "exploration.search_endpoint" in view["no_default"]
    assert "safety.monthly_token_limit" not in view["no_default"]
    for field, value in legacy.items():
        changes = {"heartbeat": {field: value}}
        assert rig.client.put("/api/config", json={"changes": changes}).status_code == 403
        response = rig.client.post(RUNTIME_RESTORE, json={"field": f"heartbeat.{field}"})
        assert response.status_code == 403
    response = rig.client.post(RUNTIME_RESTORE, json={"field": "exploration.search_endpoint"})
    assert response.status_code == 422
    assert path.read_bytes() == legacy_toml.encode("utf-8")

    changes = {"heartbeat": {"planner_message_steering": False}}
    assert rig.client.put("/api/config", json={"changes": changes}).status_code == 200
    assert load_runtime_config(rig.paths).heartbeat.planner_message_steering is False
    response = rig.client.post(
        RUNTIME_RESTORE, json={"field": "heartbeat.planner_message_steering"}
    )
    assert response.status_code == 200 and response.json()["value"] is True
    assert load_runtime_config(rig.paths).heartbeat.planner_message_steering is True
    assert tomllib.loads(path.read_text(encoding="utf-8")) == tomllib.loads(legacy_toml)


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("heartbeat", "qq_emoji_semantic_enabled", False),
        ("heartbeat", "qq_emoji_semantic_refresh_seconds", 90),
        ("language", "use_vector_expression", False),
        ("judge", "organ", "old-judge"),
        ("judge", "timeout_seconds", 15),
        ("exploration", "organ", "old-explorer"),
        ("language", "organ", "old-learner"),
        ("language", "expression_quality_organ", "old-reviewer"),
        ("language", "expression_selector_organ", "old-selector"),
        ("diary", "organ", "old-writer"),
        ("persona_growth", "organ", "old-growth"),
    ],
)
def test_legacy_settings_hidden_and_not_writable(
    rig: ConfigRig, section: str, field: str, value: str | bool | int
) -> None:
    path = rig.paths.runtime_config_file
    raw_value = f'"{value}"' if isinstance(value, str) else str(value).lower()
    before = f"[{section}]\n{field} = {raw_value}\n".encode()
    path.write_bytes(before)
    client = rig.client
    view = client.get("/api/config").json()
    schema = view["schema"]
    definition = schema["properties"][section]["$ref"].rsplit("/", 1)[-1]
    assert field not in view["config"][section]
    assert field not in schema["$defs"][definition]["properties"]

    replacement = "new-organ" if isinstance(value, str) else not value
    for changes in ({section: {field: replacement}}, {f"{section}.{field}": replacement}):
        assert client.put("/api/config", json={"changes": changes}).status_code == 403
    assert client.post(RUNTIME_RESTORE, json={"field": f"{section}.{field}"}).status_code == 403
    assert path.read_bytes() == before
    assert not rig.service.restart_required


def test_j02_preview_binds_scope_and_keeps_protections(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        'log_level = "DEBUG"\n[safety]\nmonthly_token_limit = 500\n'
        '[qzone]\npost_enabled = false\nallowed_friend_account_ids = ["100123"]\n'
        "[snapshots]\nmax_total_megabytes = 2048\n[vision]\nenabled = false\n"
        "[people]\nhistory_in_reply_enabled = false\n[qq]\nchat_actions_enabled = false\n"
        "[body]\nsample_retention_days = 90\nsleep_enabled = false\n",
        encoding="utf-8",
    )
    before = path.read_bytes()
    preview = RUNTIME_RESTORE_ALL + "/preview"
    site = rig.client.post(preview, json={}).json()
    assert {row["key"] for row in site["changes"]} == {"log_level", "body.sleep_enabled"}
    section = rig.reviewed_reset(fields=["log_level", "safety.monthly_token_limit"])
    protected = rig.reviewed_reset(protected=True)
    changes = {
        row["key"]: row
        for row in rig.client.post(preview, json={"protected": True}).json()["changes"]
    }
    assert changes["safety.monthly_token_limit"]["after"] is None
    assert changes["snapshots.max_total_megabytes"]["before"] == 2048
    assert changes["qzone.allowed_friend_account_ids"]["before"] == ["100123"]
    assert changes["qzone.post_enabled"]["before"] is False
    assert path.read_bytes() == before
    for body, status in (
        ({"password": GOOD}, 422),
        ({**section, "password": "wrong"}, 403),
        ({**section, "fields": None}, 409),
        ({**section, "protected": True}, 409),
    ):
        assert rig.client.post(RUNTIME_RESTORE_ALL, json=body).status_code == status
        assert path.read_bytes() == before
    applied = rig.client.post(RUNTIME_RESTORE_ALL, json=section)
    assert applied.json()["changed"] == ["log_level"]
    assert applied.json()["config"]["body"]["sleep_enabled"] is False
    baseline = path.read_bytes()
    assert rig.client.post(RUNTIME_RESTORE_ALL, json=protected).status_code == 409
    assert path.read_bytes() == baseline
    reviewed = rig.reviewed_reset(protected=True, fields=["snapshots.max_total_megabytes"])
    assert rig.client.post(RUNTIME_RESTORE_ALL, json=reviewed).json()["changed"] == [
        "snapshots.max_total_megabytes"
    ]
    cold = load_runtime_config(rig.paths)
    assert cold.safety.monthly_token_limit == 500 and not cold.qzone.post_enabled
    assert cold.body.sample_retention_days == 90 and not cold.qq.chat_actions_enabled
    assert cold.qzone.allowed_friend_account_ids == ("100123",)


def test_vision_bulk_reset_restores_both_saved_quotas(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        "[vision]\nmax_images_per_request = 2\nhigh_detail_images_per_request = 8\n",
        encoding="utf-8",
    )
    preview = rig.reviewed_reset(
        protected=True,
        fields=["vision.max_images_per_request", "vision.high_detail_images_per_request"],
    )
    result = rig.client.post(RUNTIME_RESTORE_ALL, json=preview)
    assert result.status_code == 200
    assert result.json()["changed"] == [
        "vision.high_detail_images_per_request",
        "vision.max_images_per_request",
    ]
    assert load_runtime_config(rig.paths).vision.max_images_per_request == 6
    assert load_runtime_config(rig.paths).vision.high_detail_images_per_request == 3
    assert result.json()["config"]["vision"] == {
        "enabled": True,
        "max_images_per_request": 6,
        "high_detail_images_per_request": 3,
        "history_scan_limit": 20,
        "image_compression_threshold_mb": 1.5,
        "image_max_side": 512,
        "background_descriptions": True,
        "background_description_limit": 8,
        "similar_caption_hints": True,
        "continue_recognition_on_switch": True,
        "text_image_wait_seconds": 2.0,
    }


def test_retention_needs_review_and_expected_values(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    key = "body.sample_retention_days"
    path.write_text(
        "[body]\nsample_retention_days = 50\nsample_enabled = false\n", encoding="utf-8"
    )
    before = path.read_bytes()
    body = {"changes": {"body": {"sample_retention_days": 10}}}
    for params in (
        {},
        {"confirm_retention": True},
        {"expected": {key: 50}},
        {"confirm_retention": True, "expected": {key: 51}},
    ):
        assert rig.client.put("/api/config", json={**body, **params}).status_code == 409
    for value in ("10", True, 0, 1.5):
        assert (
            rig.client.put(
                "/api/config", json={"changes": {"body": {"sample_retention_days": value}}}
            ).status_code
            == 422
        )
    reset = rig.reviewed_field(key)
    assert rig.client.post(RUNTIME_RESTORE, json={"field": key}).status_code == 403
    assert (
        rig.client.post(RUNTIME_RESTORE, json={"field": key, "password": GOOD}).status_code == 409
    )
    assert path.read_bytes() == before
    confirmed = {**body, "expected": {key: 50}, "confirm_retention": True}
    assert rig.client.put("/api/config", json=confirmed).status_code == 200
    assert rig.client.post(RUNTIME_RESTORE, json=reset).status_code == 409
    assert load_runtime_config(rig.paths).body.sample_retention_days == 10
    assert (
        rig.client.put(
            "/api/config", json={"changes": {"body": {"sample_retention_days": 20}}}
        ).status_code
        == 200
    )
    assert rig.client.post(RUNTIME_RESTORE, json=rig.reviewed_field(key)).status_code == 200
    assert load_runtime_config(rig.paths).body.sample_retention_days == 30
