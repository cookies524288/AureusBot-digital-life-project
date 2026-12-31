"""运行配置接口：按字段保存、只读项优先拒绝、敏感节确认密码（D84）。"""

import logging
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aureus.common import HeartbeatConfig, RuntimeConfig
from aureus.common.config import CortisolConfig, HormonesConfig, load_runtime_config
from aureus.web.config_files import HIDDEN_CONFIG, BiochemicalWriteError, ConfigService
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD

ORIGINAL = """# 用户保留的说明
config_version = 1
log_level = "INFO"  # 保留行尾注释

[diary]
# write_after_hour = 22
max_chars = 1500  # 别的字段保持原样

[heartbeat]
tick_interval_seconds = 60.0  # 别的节保持原样
"""


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    made = ConfigRig(tmp_path)
    made.log_in()
    yield made
    made.close()


def test_roleplay_status_reports_only_the_active_read_only_flag(tmp_path: Path) -> None:
    rig = ConfigRig(tmp_path, runtime=RuntimeConfig(heartbeat=HeartbeatConfig(roleplay_mode=True)))
    try:
        rig.log_in()
        view = rig.client.get("/api/config").json()
        assert view["roleplay_mode"] is True
        assert "roleplay_mode" not in view["config"]["heartbeat"]
        assert "heartbeat.roleplay_mode" not in view["pending_runtime"]
        change = {"changes": {"heartbeat": {"roleplay_mode": False}}}
        assert rig.client.put("/api/config", json=change).status_code == 403
        assert rig.service.runtime.heartbeat.roleplay_mode
    finally:
        rig.close()


def test_qq_request_modes_apply_independently_live(rig: ConfigRig) -> None:
    view = rig.client.get("/api/config").json()
    fields = view["schema"]["$defs"]["QQConfig"]["properties"]
    for field in ("friend_request_mode", "group_invitation_mode"):
        assert view["config"]["qq"][field] == "off"
        meta = fields[field]["x-aureus-meta"]
        assert (meta["tab"], meta["group"], meta["effect"]) == ("qq", "requests", "live")
        assert set(meta["choice_labels"]) == set(fields[field]["enum"])

    for key, value in (("friend_request_mode", "accept_all"), ("group_invitation_mode", "auto")):
        result = rig.client.put("/api/config", json={"changes": {"qq": {key: value}}})
        assert result.status_code == 200 and not result.json()["restart_required"]
        assert getattr(rig.service.runtime.qq, key) == value
        assert getattr(load_runtime_config(rig.paths).qq, key) == value
    for key, value in (("friend_request_mode", True), ("group_invitation_mode", "accept_all")):
        result = rig.client.put("/api/config", json={"changes": {"qq": {key: value}}})
        assert result.status_code == 422
    saved = rig.client.get("/api/config").json()["config"]["qq"]
    assert saved["friend_request_mode"] == "accept_all"
    assert saved["group_invitation_mode"] == "auto"
    manual = {"friend_request_mode": "manual", "group_invitation_mode": "manual"}
    assert rig.client.put("/api/config", json={"changes": {"qq": manual}}).status_code == 200
    cold = load_runtime_config(rig.paths).qq
    assert cold.friend_request_mode == cold.group_invitation_mode == "manual"


def test_initiative_windows_apply_independently_live(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text("[initiative]\nanswer_window_hours = 1.0\n", encoding="utf-8")
    view = rig.client.get("/api/config").json()
    assert view["config"]["initiative"]["group_answer_window_hours"] == 6.0
    before = path.read_bytes()
    invalid = {"initiative": {"answer_window_hours": 2.0, "group_answer_window_hours": 0.0}}
    assert rig.client.put("/api/config", json={"changes": invalid}).status_code == 422
    assert path.read_bytes() == before
    changes = {"initiative": {"group_answer_window_hours": 2.5}}
    result = rig.client.put("/api/config", json={"changes": changes})
    assert not result.json()["restart_required"]
    assert rig.service.runtime.initiative.group_answer_window_hours == 2.5
    assert (
        rig.service.runtime.initiative.answer_window_hours
        == RuntimeConfig().initiative.answer_window_hours
    )
    saved = rig.client.get("/api/config").json()["config"]["initiative"]
    cold = load_runtime_config(rig.paths).initiative
    assert cold.answer_window_hours == saved["answer_window_hours"] == 1.0
    assert cold.group_answer_window_hours == saved["group_answer_window_hours"] == 2.5
    assert cold.group_cooldown_hours == 6.0


def test_live_edit_checks_running_pair_before_replacing_file(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text("[heartbeat]\ntyping_jitter_max_seconds = 6.0\n", encoding="utf-8")
    original = path.read_bytes()
    running = rig.service.runtime.heartbeat
    before = running.typing_jitter_min_seconds
    changes = {"heartbeat": {"typing_jitter_min_seconds": 5.0}}
    rejected = rig.client.put("/api/config", json={"changes": changes})
    assert rejected.status_code == 422 and "运行值" in rejected.json()["detail"]
    assert path.read_bytes() == original and running.typing_jitter_min_seconds == before
    changes["heartbeat"]["typing_jitter_max_seconds"] = 7.0
    result = rig.client.put("/api/config", json={"changes": changes})
    assert result.is_success and not result.json()["restart_required"]
    assert (running.typing_jitter_min_seconds, running.typing_jitter_max_seconds) == (5, 7)


def test_live_style_edit_keeps_independent_gate_and_resets_legacy_pair(rig: ConfigRig) -> None:
    running = rig.service.runtime.style_guard
    result = rig.client.put("/api/config", json={"changes": {"style_guard": {"enabled": False}}})
    assert result.is_success and not result.json()["restart_required"]
    assert not running.enabled and running.intercept_model_errors
    rig.paths.runtime_config_file.write_text("[style_guard]\nenabled = false\n", encoding="utf-8")
    rig.service._runtime = load_runtime_config(rig.paths)
    running = rig.service.runtime.style_guard
    assert not running.enabled and not running.intercept_model_errors
    reset = rig.client.post("/api/config/restore-defaults", json=rig.reviewed_reset(protected=True))
    assert reset.is_success and not reset.json()["restart_required"]
    assert reset.json()["changed"] == ["style_guard.enabled", "style_guard.intercept_model_errors"]
    assert running.enabled and running.intercept_model_errors


def save_original(rig: ConfigRig) -> None:
    rig.paths.runtime_config_file.write_bytes(ORIGINAL.encode("utf-8"))


@pytest.mark.parametrize("method", ["get", "put"])
def test_runtime_routes_require_login_and_a_changed_password(tmp_path: Path, method: str) -> None:
    rig = ConfigRig(tmp_path, password_set=False)
    try:
        assert rig.client.request(method, "/api/config", json={}).status_code == 401
        rig.log_in("admin")
        assert rig.client.request(method, "/api/config", json={}).status_code == 403
    finally:
        rig.close()


@pytest.mark.parametrize(
    ("method", "route", "content", "detail"),
    [
        ("PUT", "/api/config", b"{", "请求内容不是合法的 JSON。"),
        ("PUT", "/api/config", b"[]", "请求内容必须是对象。"),
        ("PUT", "/api/config", b'{"changes": []}', "提交的配置改动必须是对象。"),
        (
            "POST",
            "/api/config/restore-default",
            b'{"field": 123}',
            "需要指定一项要恢复默认的设置。",
        ),
        ("POST", "/api/config/restore-defaults", b"[]", "请求内容必须是对象。"),
    ],
)
def test_configuration_json_is_validated_after_login(
    tmp_path: Path, method: str, route: str, content: bytes, detail: str
) -> None:
    rig = ConfigRig(tmp_path)
    headers = {"Content-Type": "application/json"}
    try:
        assert (
            rig.client.request(method, route, content=content, headers=headers).status_code == 401
        )
        rig.log_in()
        response = rig.client.request(method, route, content=content, headers=headers)
        assert response.status_code == 422
        assert response.json() == {"detail": detail}
    finally:
        rig.close()


def test_missing_config_returns_defaults_schema_readonly_and_password_sections(
    rig: ConfigRig,
) -> None:
    data = rig.client.get("/api/config").json()
    assert data["exists"] is False
    defaults = RuntimeConfig().model_dump(mode="json")
    schema = RuntimeConfig.model_json_schema()
    for key in HIDDEN_CONFIG:
        section, _, field = key.partition(".")
        definition = schema["properties"][section]["$ref"].rsplit("/", 1)[-1]
        defaults[section].pop(field, None)
        schema["$defs"][definition]["properties"].pop(field, None)
    defaults["heartbeat"].pop("chat_meme_glossary")
    assert data["chat_meme_glossary_count"] == 0
    assert data["config"] == defaults
    schema["$defs"]["SpeechRulesConfig"]["properties"]["bindings"]["default"] = {}
    assert data["schema"] == schema
    assert "$defs" in data["schema"]
    assert data["readonly"] == [
        "config_version",
        "web.enabled",
        "web.allow_remote",
        "web.port",
        "qq.enabled",
        "qq.endpoint",
        "qq.account_id",
        "qq.allowed_group_id",
        "qq.token_key",
        "qq.action_timeout_seconds",
        "qq.reconnect_seconds",
        "qq.inbound_event_queue_limit",
        "qq.inbound_event_backpressure_timeout_seconds",
        "heartbeat.chat_meme_glossary",
        *(f"cortisol.{name}" for name in CortisolConfig.model_fields),
        *(
            f"hormones.{name}"
            for name in HormonesConfig.model_fields
            if name != "enabled" and not name.endswith("_enabled")
        ),
        "mood.half_life_seconds",
    ]
    assert set(data["biochemical_sources"]) == {
        key for key in data["readonly"] if key.partition(".")[0] in {"cortisol", "hormones", "mood"}
    }
    assert "人体研究" in data["biochemical_sources"]["cortisol.half_life_seconds"]
    assert "工程设定" in data["biochemical_sources"]["hormones.anger_half_life_seconds"]
    assert "工程设定" in data["biochemical_sources"]["mood.half_life_seconds"]
    assert data["password_sections"] == ["safety", "web"]


def test_runtime_schema_exposes_metadata_without_hidden_config_or_secret_values(
    rig: ConfigRig,
) -> None:
    secret = "synthetic-private-qq-token"
    local_path = str(rig.paths.home)
    glossary = "synthetic-private-glossary-definition"
    rig.paths.runtime_config_file.write_text(
        f'[heartbeat.chat_meme_glossary]\n"测试" = "{glossary}"\n', encoding="utf-8"
    )
    rig.service.write_key("AUREUS_KEY_QQ_ONEBOT", secret)
    response = rig.client.get("/api/config")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data == rig.service.view_runtime()
    schema = data["schema"]
    log = schema["properties"]["log_level"]["x-aureus-meta"]
    assert log["title"] == "日志级别"
    assert log["hint"] == "控制日志记录的详细程度。"
    assert log["effect"] == "restart"
    assert log["choice_labels"]["WARNING"] == "警告"
    heartbeat = schema["$defs"]["HeartbeatConfig"]["properties"]
    reminder = heartbeat["chat_reminders_enabled"]["x-aureus-meta"]
    assert (reminder["tab"], reminder["group"]) == ("heartbeat", "")
    assert heartbeat["chat_meme_glossary"]["x-aureus-meta"]["readonly_reason"]
    assert "planning_enabled" not in heartbeat
    assert "theme_pack" not in schema["$defs"]["WebConfig"]["properties"]
    assert data["chat_meme_glossary_count"] == 1
    assert secret not in response.text
    assert glossary not in response.text
    assert local_path.replace("\\", "\\\\") not in response.text


@pytest.mark.parametrize("save_first", [False, True])
def test_priority_handoff_settings_restore_legacy_value(rig: ConfigRig, save_first: bool) -> None:
    field = "priority_handoff_enabled"
    legacy = "idle_priority_handoff_enabled"
    path = rig.paths.runtime_config_file
    path.write_text(f"[heartbeat]\n{legacy} = false\n", encoding="utf-8")
    data = rig.client.get("/api/config").json()
    fields = data["schema"]["$defs"]["HeartbeatConfig"]["properties"]
    assert data["config"]["heartbeat"][field] is False
    assert legacy not in fields and fields[field]["x-aureus-meta"]["effect"] == "live"
    if save_first:
        saved = rig.client.put("/api/config", json={"changes": {"heartbeat": {field: True}}})
        assert saved.status_code == 200 and not saved.json()["restart_required"]
        assert legacy not in path.read_text(encoding="utf-8")
    restored = rig.client.post("/api/config/restore-default", json={"field": f"heartbeat.{field}"})
    assert restored.status_code == 200 and restored.json()["value"] is True
    assert load_runtime_config(rig.paths).heartbeat.priority_handoff_enabled is True
    assert legacy not in path.read_text(encoding="utf-8")


def test_thought_and_memo_limits_are_editable_and_validated(rig: ConfigRig) -> None:
    data = rig.client.get("/api/config").json()
    fields = data["schema"]["$defs"]["HeartbeatConfig"]["properties"]
    for name, default, maximum, depends, effect in (
        ("thoughts_max_active", 8, 30, "heartbeat.thoughts_enabled", "restart"),
        ("memos_max_items", 20, 100, "heartbeat.memos_enabled", "live"),
    ):
        assert data["config"]["heartbeat"][name] == default
        field = fields[name]
        assert (field["type"], field["minimum"], field["maximum"]) == ("integer", 1, maximum)
        meta = field["x-aureus-meta"]
        assert meta["tab"] == "heartbeat" and not meta["hidden"]
        assert meta["effect"] == effect and meta["depends_on"] == depends
        for invalid in (0, maximum + 1, 1.5):
            response = rig.client.put(
                "/api/config", json={"changes": {"heartbeat": {name: invalid}}}
            )
            assert response.status_code == 422
    warning = data["retention_warnings"]["heartbeat.memos_max_items"]
    assert warning == fields["memos_max_items"]["x-aureus-meta"]["hint"]
    assert "确认后永久删除" in warning and "暂停新增" in warning
    changes = {"thoughts_max_active": 12, "memos_max_items": 40, "memos_enabled": False}
    saved = rig.client.put("/api/config", json={"changes": {"heartbeat": changes}})
    assert saved.status_code == 200 and saved.json()["restart_required"]
    config = load_runtime_config(rig.paths).heartbeat
    assert (config.thoughts_max_active, config.memos_max_items, config.memos_enabled) == (
        12,
        40,
        False,
    )


def test_chat_settings_save_scalars_but_only_report_glossary_size(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    original = '[heartbeat.chat_meme_glossary]\n"本机测试词" = "未发布的释义" # 保留\n'
    path.write_text(original, encoding="utf-8")
    response = rig.client.get("/api/config")
    data = response.json()
    assert data["chat_meme_glossary_count"] == 1
    assert "chat_meme_glossary" not in data["config"]["heartbeat"]
    assert "本机测试词" not in response.text and "未发布的释义" not in response.text
    changes = {
        "heartbeat": {
            "qq_emoji_followup_enabled": False,
            "qq_emoji_followup_seconds": 5.5,
            "qq_emoji_play_enabled": False,
            "short_reply_skip_split_max_chars": 24,
            "chat_reminders_enabled": False,
            "chat_nudges_enabled": False,
            "chat_rechecks_enabled": False,
            "chat_group_lookup_enabled": False,
            "chat_meme_lookup_enabled": False,
            "chat_assets_enabled": False,
        },
        "qq": {
            "chat_actions_enabled": False,
            "poke_response_enabled": False,
            "poke_cooldown_seconds": 6.5,
            "follow_recall_enabled": True,
        },
    }
    response = rig.client.put("/api/config", json={"changes": changes})
    assert response.status_code == 200 and response.json()["restart_required"] is True
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    for section, fields in changes.items():
        for key, value in fields.items():
            assert raw[section][key] == value and type(raw[section][key]) is type(value)
    assert original in path.read_text(encoding="utf-8")
    before = path.read_bytes()
    for value, code in [({"替换": "拒绝"}, 422), ("替换", 403)]:
        response = rig.client.put(
            "/api/config", json={"changes": {"heartbeat": {"chat_meme_glossary": value}}}
        )
        assert response.status_code == code
    for field in ["heartbeat.chat_meme_glossary", "qq.endpoint"]:
        response = rig.client.post("/api/config/restore-default", json={"field": field})
        assert response.status_code == 403
    assert path.read_bytes() == before
    response = rig.client.post("/api/config/restore-defaults", json=rig.reviewed_reset())
    assert response.status_code == 200 and "未发布的释义" not in response.text
    assert "chat_meme_glossary" not in response.json()["config"]["heartbeat"]
    assert original in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [0, 0.30, 0.73, 1])
def test_followup_threshold_survives_unrelated_save_and_resets_alone(
    rig: ConfigRig, value: float
) -> None:
    endpoint = "/api/config"
    field = "qq_emoji_followup_threshold"
    key = f"heartbeat.{field}"
    before = rig.client.get(endpoint).json()
    schema = before["schema"]["$defs"]["HeartbeatConfig"]["properties"][field]
    assert (schema["default"], schema["minimum"], schema["maximum"]) == (0.42, 0, 1)
    meta = schema["x-aureus-meta"]
    assert meta["tab"] == "emoji" and meta["title"] == "补图匹配阈值"
    assert meta["effect"] == "live" and "0.35" in meta["hint"]
    assert key not in before["readonly"] and key not in before["no_default"]
    saved = rig.client.put(endpoint, json={"changes": {"heartbeat": {field: value}}})
    assert saved.status_code == 200 and not saved.json()["restart_required"]
    assert saved.json()["changed"] == [key]
    view = rig.client.get(endpoint).json()
    assert not view["pending_runtime"]
    assert rig.service.runtime.heartbeat.qq_emoji_followup_threshold == value
    assert view["config"]["heartbeat"][field] == value
    changed = {"heartbeat": {"qq_emoji_semantic_threshold": 0.55}}
    assert rig.client.put(endpoint, json={"changes": changed}).status_code == 200
    cold = load_runtime_config(rig.paths).heartbeat
    assert cold.qq_emoji_followup_threshold == value and cold.qq_emoji_semantic_threshold == 0.55
    reset = rig.client.post(f"{endpoint}/restore-default", json=rig.reviewed_field(key))
    assert reset.status_code == 200 and reset.json()["changed"] is True
    assert reset.json()["value"] == 0.42
    assert key not in rig.client.get(endpoint).json()["pending_runtime"]
    cold = load_runtime_config(rig.paths).heartbeat
    assert cold.qq_emoji_followup_threshold == 0.42 and cold.qq_emoji_semantic_threshold == 0.55


def test_d232_legacy_cooldown_is_preserved_when_followup_setting_changes(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        "[heartbeat]\nqq_emoji_followup_cooldown_seconds = 75.0\n[body]\nsleep_enabled = false\n",
        encoding="utf-8",
    )
    viewed = rig.client.get("/api/config").json()["config"]["heartbeat"]
    assert viewed["qq_emoji_followup_cooldown_seconds"] == 75.0
    assert viewed["qq_emoji_duel_cooldown_seconds"] == 75.0

    response = rig.client.put(
        "/api/config",
        json={"changes": {"heartbeat": {"qq_emoji_followup_threshold": 0.73}}},
    )
    assert response.status_code == 200 and not response.json()["restart_required"]
    assert rig.service.runtime.heartbeat.effective_qq_emoji_duel_cooldown_seconds == 180.0
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert raw["heartbeat"]["qq_emoji_followup_threshold"] == 0.73
    assert raw["heartbeat"]["qq_emoji_followup_cooldown_seconds"] == 75.0
    assert "qq_emoji_duel_cooldown_seconds" not in raw["heartbeat"]
    assert load_runtime_config(rig.paths).heartbeat.effective_qq_emoji_duel_cooldown_seconds == 75.0

    response = rig.client.put(
        "/api/config",
        json={"changes": {"heartbeat": {"qq_emoji_followup_cooldown_seconds": 30.0}}},
    )
    assert response.status_code == 200
    assert response.json()["changed"] == ["heartbeat.qq_emoji_followup_cooldown_seconds"]
    assert rig.service.runtime.heartbeat.qq_emoji_followup_cooldown_seconds == 30.0
    assert rig.service.runtime.heartbeat.effective_qq_emoji_duel_cooldown_seconds == 180.0
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert raw["heartbeat"]["qq_emoji_followup_cooldown_seconds"] == 30.0
    assert raw["heartbeat"]["qq_emoji_duel_cooldown_seconds"] == 75.0
    loaded = load_runtime_config(rig.paths).heartbeat
    assert loaded.qq_emoji_followup_cooldown_seconds == 30.0
    assert loaded.effective_qq_emoji_duel_cooldown_seconds == 75.0

    response = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_followup_cooldown_seconds"},
    )
    assert response.status_code == 200 and response.json()["changed"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_followup_cooldown_seconds" not in raw["heartbeat"]
    assert raw["heartbeat"]["qq_emoji_duel_cooldown_seconds"] == 75.0
    assert load_runtime_config(rig.paths).heartbeat.effective_qq_emoji_duel_cooldown_seconds == 75.0

    response = rig.client.post(
        "/api/config/restore-default", json={"field": "heartbeat.qq_emoji_duel_cooldown_seconds"}
    )
    assert response.status_code == 200 and response.json()["changed"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_duel_cooldown_seconds" not in raw["heartbeat"]
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0


def test_d232_new_config_save_and_single_restore_survive_reload(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    data = rig.client.get("/api/config").json()
    assert data["config"]["heartbeat"]["qq_emoji_followup_cooldown_seconds"] == 60.0
    assert data["config"]["heartbeat"]["qq_emoji_duel_cooldown_seconds"] == 180.0
    defaults = rig.client.post("/api/config/restore-defaults", json=rig.reviewed_reset())
    assert defaults.status_code == 200 and defaults.json()["changed"] == []
    assert not path.exists()
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0

    no_op = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_followup_cooldown_seconds"},
    )
    assert no_op.status_code == 200 and not no_op.json()["changed"]
    assert not path.exists()

    saved = rig.client.put(
        "/api/config",
        json={"changes": {"heartbeat": {"qq_emoji_followup_cooldown_seconds": 30.0}}},
    )
    assert saved.status_code == 200
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert raw["heartbeat"]["qq_emoji_followup_cooldown_seconds"] == 30.0
    assert raw["heartbeat"]["qq_emoji_duel_cooldown_seconds"] == 180.0
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 30.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0

    restored = rig.client.post(
        "/api/config/restore-default", json={"field": "heartbeat.qq_emoji_duel_cooldown_seconds"}
    )
    assert restored.status_code == 200 and not restored.json()["changed"]
    assert (
        tomllib.loads(path.read_text(encoding="utf-8"))["heartbeat"][
            "qq_emoji_duel_cooldown_seconds"
        ]
        == 180.0
    )

    restored = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_followup_cooldown_seconds"},
    )
    assert restored.status_code == 200 and restored.json()["changed"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_followup_cooldown_seconds" not in raw["heartbeat"]
    assert "qq_emoji_duel_cooldown_seconds" not in raw["heartbeat"]
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0
    restored_all = rig.client.post("/api/config/restore-defaults", json=rig.reviewed_reset())
    assert restored_all.status_code == 200
    assert restored_all.json()["changed"] == []
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_followup_cooldown_seconds" not in raw.get("heartbeat", {})
    assert "qq_emoji_duel_cooldown_seconds" not in raw.get("heartbeat", {})
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0


def test_d232_restore_all_discards_old_shared_cooldown(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        "[heartbeat]\nqq_emoji_followup_cooldown_seconds = 75.0\n",
        encoding="utf-8",
    )
    rig.service._runtime = load_runtime_config(rig.paths)
    running = rig.service.runtime.heartbeat
    assert running.effective_qq_emoji_duel_cooldown_seconds == 75.0
    assert (
        rig.client.get("/api/config").json()["config"]["heartbeat"][
            "qq_emoji_duel_cooldown_seconds"
        ]
        == 75.0
    )
    restored = rig.client.post("/api/config/restore-defaults", json=rig.reviewed_reset())
    assert restored.status_code == 200
    values = restored.json()["config"]["heartbeat"]
    assert values["qq_emoji_followup_cooldown_seconds"] == 60.0
    assert values["qq_emoji_duel_cooldown_seconds"] == 180.0
    assert restored.json()["changed"] == [
        "heartbeat.qq_emoji_duel_cooldown_seconds",
        "heartbeat.qq_emoji_followup_cooldown_seconds",
    ]
    assert not restored.json()["restart_required"]
    assert running.effective_qq_emoji_duel_cooldown_seconds == 180.0
    assert running.qq_emoji_followup_cooldown_seconds == 60.0
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_followup_cooldown_seconds" not in raw.get("heartbeat", {})
    assert "qq_emoji_duel_cooldown_seconds" not in raw.get("heartbeat", {})
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0
    restored = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_duel_cooldown_seconds"},
    )
    assert restored.status_code == 200 and not restored.json()["changed"]


def test_d232_restoring_duel_override_cleans_toml_when_followup_uses_default(
    rig: ConfigRig,
) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        "[heartbeat]\nqq_emoji_duel_cooldown_seconds = 210.0\n",
        encoding="utf-8",
    )
    restored = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_duel_cooldown_seconds"},
    )
    assert restored.status_code == 200 and restored.json()["changed"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_duel_cooldown_seconds" not in raw["heartbeat"]
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 180.0


def test_d232_restoring_unmodified_legacy_followup_keeps_old_duel_interval(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    path.write_text(
        "[heartbeat]\nqq_emoji_followup_cooldown_seconds = 75.0\n",
        encoding="utf-8",
    )
    restored = rig.client.post(
        "/api/config/restore-default",
        json={"field": "heartbeat.qq_emoji_followup_cooldown_seconds"},
    )
    assert restored.status_code == 200 and restored.json()["changed"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    assert "qq_emoji_followup_cooldown_seconds" not in raw["heartbeat"]
    assert raw["heartbeat"]["qq_emoji_duel_cooldown_seconds"] == 75.0
    reloaded = load_runtime_config(rig.paths).heartbeat
    assert reloaded.qq_emoji_followup_cooldown_seconds == 60.0
    assert reloaded.effective_qq_emoji_duel_cooldown_seconds == 75.0


@pytest.mark.parametrize(
    ("field", "title"),
    [
        ("similar_caption_hints", "参考相似图片说明"),
        ("continue_recognition_on_switch", "切换会话后继续识图"),
    ],
)
def test_image_switch_saved_running_and_reviewed_reset(
    rig: ConfigRig, field: str, title: str
) -> None:
    endpoint = "/api/config"
    key = f"vision.{field}"
    before = rig.client.get(endpoint).json()
    schema = before["schema"]["$defs"]["VisionConfig"]["properties"][field]
    assert schema["default"] is True and schema["type"] == "boolean"
    meta = schema["x-aureus-meta"]
    assert meta["tab"] == "vision" and meta["title"] == title
    assert meta["effect"] == "live" and not meta.get("depends_on")
    assert key not in before["readonly"] and key not in before["no_default"]
    result = rig.client.put(endpoint, json={"changes": {"vision": {field: False}}})
    assert result.status_code == 200 and not result.json()["restart_required"]
    assert result.json()["changed"] == [key]
    view = rig.client.get(endpoint).json()
    assert view["config"]["vision"] == {**before["config"]["vision"], field: False}
    assert not view["pending_runtime"]
    assert rig.service.runtime.vision.model_dump()[field] is False
    cold = ConfigService(rig.paths, load_runtime_config(rig.paths))
    assert cold.runtime.vision.model_dump()[field] is False
    assert not cold.view_runtime()["pending_runtime"]
    saved = rig.paths.runtime_config_file.read_bytes()
    for invalid in ("false", 0, 1, None):
        response = rig.client.put(endpoint, json={"changes": {"vision": {field: invalid}}})
        assert response.status_code == 422
    assert rig.paths.runtime_config_file.read_bytes() == saved
    reset = f"{endpoint}/restore-default"
    result = rig.client.post(reset, json=rig.reviewed_field(key))
    assert result.status_code == 200 and result.json()["changed"]
    assert result.json()["value"] is True and not result.json()["restart_required"]
    assert not rig.client.get(endpoint).json()["pending_runtime"]
    assert load_runtime_config(rig.paths).vision.model_dump()[field] is True


def test_image_wait_updates_live_and_supports_reset(rig: ConfigRig) -> None:
    endpoint = "/api/config"
    field = "text_image_wait_seconds"
    key = f"vision.{field}"
    before = rig.client.get(endpoint).json()
    schema = before["schema"]["$defs"]["VisionConfig"]["properties"][field]
    assert schema["default"] == 2.0 and schema["type"] == "number"
    assert (schema["minimum"], schema["maximum"]) == (0, 5)
    meta = schema["x-aureus-meta"]
    assert meta["tab"] == "vision" and meta["title"] == "纯文本识图等待上限（秒）"
    assert meta["effect"] == "live" and not meta.get("depends_on")
    assert key not in before["readonly"] and key not in before["no_default"]
    for value in (0, 5, 0.25):
        result = rig.client.put(endpoint, json={"changes": {"vision": {field: value}}})
        assert result.status_code == 200 and not result.json()["restart_required"]
        assert result.json()["changed"] == [key]
        view = rig.client.get(endpoint).json()
        assert view["config"]["vision"] == {**before["config"]["vision"], field: value}
        assert not view["pending_runtime"]
        assert rig.service.runtime.vision.text_image_wait_seconds == value
        cold = ConfigService(rig.paths, load_runtime_config(rig.paths))
        assert cold.runtime.vision.text_image_wait_seconds == value
        assert not cold.view_runtime()["pending_runtime"]
    saved = rig.paths.runtime_config_file.read_bytes()
    for invalid in ("2", False, True, -0.01, 5.01, None):
        assert (
            rig.client.put(endpoint, json={"changes": {"vision": {field: invalid}}}).status_code
            == 422
        )
    assert rig.paths.runtime_config_file.read_bytes() == saved
    reset = rig.client.post(f"{endpoint}/restore-default", json=rig.reviewed_field(key))
    assert reset.status_code == 200 and reset.json()["changed"]
    assert reset.json()["value"] == 2.0 and not reset.json()["restart_required"]
    assert not rig.client.get(endpoint).json()["pending_runtime"]
    assert load_runtime_config(rig.paths).vision.text_image_wait_seconds == 2.0


def test_vision_settings_schema_save_reload_and_restore(rig: ConfigRig) -> None:
    data = rig.client.get("/api/config").json()
    fields = data["schema"]["$defs"]["VisionConfig"]["properties"]
    assert fields["max_images_per_request"]["maximum"] == 10
    assert fields["max_images_per_request"]["default"] == 6
    assert fields["high_detail_images_per_request"]["default"] == 3
    assert fields["high_detail_images_per_request"]["minimum"] == 0
    assert fields["high_detail_images_per_request"]["maximum"] == 10
    threshold = "image_compression_threshold_mb"
    assert fields[threshold]["type"] == "number"
    assert fields[threshold]["minimum"] == 0 and fields[threshold]["maximum"] == 8
    assert data["config"]["vision"][threshold] == fields[threshold]["default"] == 1.5
    changes = {"enabled": False, "image_max_side": 1024, threshold: 0.75}
    result = rig.client.put("/api/config", json={"changes": {"vision": changes}})
    assert result.status_code == 200 and result.json()["restart_required"]
    loaded = load_runtime_config(rig.paths).vision
    assert not loaded.enabled and loaded.image_max_side == 1024 and loaded.background_descriptions
    assert loaded.image_compression_threshold_mb == 0.75
    assert rig.client.get("/api/config").json()["config"]["vision"] == loaded.model_dump()
    assert (
        rig.client.put(
            "/api/config", json={"changes": {"vision": {"image_max_side": 0}}}
        ).status_code
        == 422
    )
    restored = rig.client.post(
        "/api/config/restore-default", json={"field": "vision.image_max_side"}
    )
    assert (
        restored.status_code == 200 and load_runtime_config(rig.paths).vision.image_max_side == 512
    )
    assert (
        rig.client.put("/api/config", json={"changes": {"vision": {threshold: 8.1}}}).status_code
        == 422
    )
    restored = rig.client.post("/api/config/restore-default", json={"field": f"vision.{threshold}"})
    assert restored.status_code == 200 and restored.json()["changed"]
    assert load_runtime_config(rig.paths).vision.image_compression_threshold_mb == 1.5
    saved = rig.client.put(
        "/api/config",
        json={
            "changes": {
                "vision": {"max_images_per_request": 0, "high_detail_images_per_request": 8}
            }
        },
    )
    assert saved.status_code == 200
    assert load_runtime_config(rig.paths).vision.high_detail_images_per_request == 8
    for field, expected in (("max_images_per_request", 6), ("high_detail_images_per_request", 3)):
        restored = rig.client.post(
            "/api/config/restore-default", json=rig.reviewed_field(f"vision.{field}")
        )
        assert restored.status_code == 200 and restored.json()["value"] == expected
    assert load_runtime_config(rig.paths).vision.max_images_per_request == 6
    assert load_runtime_config(rig.paths).vision.high_detail_images_per_request == 3
    saved = rig.paths.runtime_config_file.read_bytes()
    for invalid in (True, False, 0.5, -1, 11):
        response = rig.client.put(
            "/api/config", json={"changes": {"vision": {"high_detail_images_per_request": invalid}}}
        )
        assert response.status_code == 422
    assert rig.paths.runtime_config_file.read_bytes() == saved


def test_d171_reaction_ids_save_validate_and_restore(rig: ConfigRig) -> None:
    field = "qq_reaction_allowed_ids"
    key = f"heartbeat.{field}"
    defaults = rig.client.get("/api/config").json()["config"]["heartbeat"]
    assert len(defaults[field]) == 49 and defaults[field][:3] == ["76", "307", "285"]
    assert defaults["qq_reaction_probability"] == 0.04
    assert defaults["qq_reaction_keyword_probability"] == 0.1
    for values in (["0", "429"], []):
        reply = rig.client.put("/api/config", json={"changes": {"heartbeat": {field: values}}})
        assert reply.status_code == 200
        assert rig.client.get("/api/config").json()["config"]["heartbeat"][field] == values
    path = rig.paths.runtime_config_file
    before = path.read_bytes()
    for invalid in ([True], ["01"], ["face"], "76"):
        reply = rig.client.put("/api/config", json={"changes": {"heartbeat": {field: invalid}}})
        assert reply.status_code == 422
    assert path.read_bytes() == before
    restored = rig.client.post("/api/config/restore-default", json=rig.reviewed_field(key))
    assert restored.status_code == 200 and restored.json()["value"] == defaults[field]


@pytest.mark.parametrize(
    "changes",
    [
        {"cortisol": {"enabled": True}},
        {"cortisol": {"rise_seconds": 900.0}},
        {"cortisol": {}},
        {"cortisol": False},
        {"cortisol.rise_seconds": 900.0},
        {"cortisol.rise_seconds": None},
        {"log_level": "DEBUG", "cortisol": {"enabled": False, "rise_seconds": 1000.0}},
        {"hormones": {"anger_half_life_seconds": 123.0}},
        {"hormones": {"max_retaliations": 3, "enabled": False}},
        {"hormones": False},
        {"hormones.anger_half_life_seconds": 123.0},
        {"hormones.anger_half_life_seconds.invalid": False},
        {"mood": {"half_life_seconds": 3600.0}},
        {"mood": {"half_life_seconds": 3600.0, "enabled": False}},
        {"mood": False},
        {"mood.half_life_seconds": 3600.0, "log_level": "DEBUG"},
    ],
)
def test_biochemical_write_targets_are_rejected_atomically(
    rig: ConfigRig, changes: dict[str, Any]
) -> None:
    path = rig.paths.runtime_config_file
    before = (
        b"[cortisol]\nenabled = true\nrise_seconds = 900.0\n"
        b"[hormones]\nanger_half_life_seconds = 123.0\n"
        b"[mood]\nhalf_life_seconds = 3600.0\n"
    )
    path.write_bytes(before)
    response = rig.client.put("/api/config", json={"changes": changes})
    assert response.status_code == 403
    assert "只能在 config/aureus.toml" in response.json()["detail"]
    with pytest.raises(BiochemicalWriteError):
        rig.service.write_runtime(changes)
    assert not rig.service.restart_required
    assert path.read_bytes() == before


def test_toml_single_key_revert_uses_current_developer_default(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    keep = b"[cortisol]\nenabled = true  # keep\n"
    override = b"rise_seconds = 900.0\n"
    path.write_bytes(keep + override)
    config = load_runtime_config(rig.paths).cortisol
    assert config.enabled is True and config.rise_seconds == 900.0
    data = rig.client.get("/api/config").json()
    assert data["config"]["cortisol"] == config.model_dump()
    defaults = CortisolConfig()
    schema = data["schema"]["$defs"]["CortisolConfig"]["properties"]
    assert {key: field["default"] for key, field in schema.items()} == defaults.model_dump()

    path.write_bytes(keep)
    reloaded = load_runtime_config(rig.paths).cortisol
    assert reloaded.enabled is True and reloaded.rise_seconds == defaults.rise_seconds
    assert rig.client.get("/api/config").json()["config"]["cortisol"] == reloaded.model_dump()
    assert (
        rig.client.put("/api/config", json={"changes": {"log_level": "DEBUG"}}).status_code == 200
    )
    assert keep in path.read_bytes() and b"rise_seconds" not in path.read_bytes()
    assert load_runtime_config(rig.paths).cortisol == reloaded


def test_each_biochemical_restore_is_rejected_but_switches_are_editable(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    before = (
        b"[hormones]\nanger_half_life_seconds = 123.0 # keep\n[mood]\nhalf_life_seconds = 3600.0\n"
    )
    path.write_bytes(before)
    protected = rig.client.get("/api/config").json()["biochemical_sources"]
    for field in protected:
        response = rig.client.post("/api/config/restore-default", json={"field": field})
        assert response.status_code == 403, field
        with pytest.raises(BiochemicalWriteError):
            rig.service.restore_runtime(field)
        assert path.read_bytes() == before
    assert not rig.service.restart_required
    changes = {"hormones": {"anger_enabled": False}, "mood": {"enabled": False}}
    response = rig.client.put("/api/config", json={"changes": changes})
    assert response.status_code == 200
    running = load_runtime_config(rig.paths)
    assert not running.hormones.anger_enabled and not running.mood.enabled
    assert running.hormones.anger_half_life_seconds == 123.0
    assert running.mood.half_life_seconds == 3600.0
    for field in ("hormones.anger_enabled", "mood.enabled"):
        response = rig.client.post("/api/config/restore-default", json={"field": field})
        assert response.status_code == 200 and response.json()["value"] is True
    assert b"anger_half_life_seconds = 123.0 # keep" in path.read_bytes()


@pytest.mark.parametrize(
    "changes",
    [
        {"config_version": 2},
        {"web": {"enabled": False}},
        {"web": {"allow_remote": True}},
        {"web": {"port": 12345}},
    ],
)
def test_readonly_changes_are_rejected_before_password_checks_and_do_not_consume_limits(
    rig: ConfigRig, changes: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    save_original(rig)
    confirmations: list[bool] = []
    original = rig.auth.confirm_password

    def confirm(*args: Any) -> None:
        confirmations.append(True)
        original(*args)

    monkeypatch.setattr(rig.auth, "confirm_password", confirm)
    for _ in range(8):
        response = rig.client.put("/api/config", json={"changes": changes, "password": "wrong"})
        assert response.status_code == 403
        assert "只能在本机直接编辑" in response.json()["detail"]
        assert rig.paths.runtime_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert confirmations == []
    assert (
        rig.client.put(
            "/api/config", json={"changes": {"web": {"session_days": 9}}, "password": GOOD}
        ).status_code
        == 200
    )
    assert confirmations == [True]


@pytest.mark.parametrize(
    "field, value",
    [
        ("enabled", True),
        ("endpoint", "ws://127.0.0.1:9000/onebot"),
        ("account_id", "12345"),
        ("allowed_group_id", "8000"),
        ("token_key", "AUREUS_KEY_QQ_TEST"),
        ("action_timeout_seconds", 12.0),
        ("reconnect_seconds", 6.0),
        ("inbound_event_queue_limit", 1200),
        ("inbound_event_backpressure_timeout_seconds", 120.0),
    ],
)
def test_qq_page_settings_reject_edit_and_restore_without_touching_config(
    rig: ConfigRig, field: str, value: Any
) -> None:
    save_original(rig)
    path = rig.paths.runtime_config_file
    before = path.read_bytes()
    key = f"qq.{field}"

    edited = rig.client.put("/api/config", json={"changes": {"qq": {field: value}}})
    restored = rig.client.post("/api/config/restore-default", json={"field": key})

    assert edited.status_code == 403
    assert restored.status_code == 403
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "changes", [{"safety": {"max_calls_per_minute": 21}}, {"web": {"session_days": 9}}]
)
def test_sensitive_sections_require_the_current_password(
    rig: ConfigRig, changes: dict[str, Any]
) -> None:
    for password in (None, "wrong"):
        response = rig.client.put("/api/config", json={"changes": changes, "password": password})
        assert response.status_code == 403
        assert response.json()["detail"] == "密码不对。"
        assert not rig.paths.runtime_config_file.exists()
    assert (
        rig.client.put("/api/config", json={"changes": changes, "password": GOOD}).status_code
        == 200
    )


def test_sensitive_confirmations_are_rate_limited(rig: ConfigRig) -> None:
    body = {"changes": {"safety": {"max_calls_per_minute": 21}}, "password": "wrong"}
    for _ in range(3):
        assert rig.client.put("/api/config", json=body).status_code == 403
    body["password"] = GOOD
    response = rig.client.put("/api/config", json=body)
    assert response.status_code == 429
    assert "Retry-After" in response.headers


def test_unchanged_sensitive_and_readonly_fields_are_ignored_before_confirmation(
    rig: ConfigRig,
) -> None:
    save_original(rig)
    config = rig.client.get("/api/config").json()["config"]
    before = rig.paths.runtime_config_file.stat().st_mtime_ns
    response = rig.client.put(
        "/api/config",
        json={
            "changes": {
                "web": config["web"],
                "safety": {
                    "max_consecutive_failures": config["safety"]["max_consecutive_failures"]
                },
                "config_version": config["config_version"],
            },
            "password": "wrong",
        },
    )
    assert response.json() == {"ok": True, "changed": [], "restart_required": False}
    assert rig.paths.runtime_config_file.stat().st_mtime_ns == before
    assert rig.paths.runtime_config_file.read_bytes() == ORIGINAL.encode("utf-8")


@pytest.mark.parametrize(
    "changes",
    [
        {"unknown": {"value": 1}},
        {"diary": {"unknown": 1}},
        {"diary": {"write_after_hour": 99}},
        {"diary": {"write_after_hour": "21"}},
        {"diary": {"write_after_hour": True}},
        {"diary": {"write_after_hour": 22.0}},
        {"exploration": {"enabled": True}, "interests": {"enabled": False}},
        {"log_level": {"wrong": 1}},
        {"diary": False},
    ],
)
def test_invalid_runtime_config_is_rejected_without_file_changes(
    rig: ConfigRig, changes: dict[str, Any]
) -> None:
    save_original(rig)
    response = rig.client.put("/api/config", json={"changes": changes})
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert str(rig.paths.home) not in response.text
    assert rig.paths.runtime_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert rig.service.restart_required is False


@pytest.mark.parametrize(
    "changes",
    [
        {"log_level": None},
        {"log_level": []},
        {"diary": {"write_after_hour": None}},
        {"diary": {"write_after_hour": [21]}},
        {"diary": {"write_after_hour": {"nested": 21}}},
    ],
)
def test_only_scalar_values_and_one_section_level_are_accepted(
    rig: ConfigRig, changes: dict[str, Any]
) -> None:
    response = rig.client.put("/api/config", json={"changes": changes})
    assert response.status_code == 422
    assert response.json()["detail"] == "配置的值只能是开关、数字或文字。"
    assert not rig.paths.runtime_config_file.exists()


def test_save_keeps_comments_and_other_sections_and_reports_changed_fields(rig: ConfigRig) -> None:
    save_original(rig)
    response = rig.client.put("/api/config", json={"changes": {"diary": {"write_after_hour": 21}}})
    assert response.json() == {
        "ok": True,
        "changed": ["diary.write_after_hour"],
        "restart_required": False,
    }
    assert rig.service.runtime.diary.write_after_hour == 21
    text = rig.paths.runtime_config_file.read_text(encoding="utf-8")
    assert ORIGINAL.split("[diary]")[0] in text
    assert ORIGINAL.split("[heartbeat]")[1] in text
    assert "# write_after_hour = 22" in text
    assert "max_chars = 1500  # 别的字段保持原样" in text
    assert text.index("max_chars") < text.index("write_after_hour = 21") < text.index("[heartbeat]")
    assert rig.client.get("/api/config").json()["config"]["diary"]["write_after_hour"] == 21
    assert rig.client.get("/api/overview").json()["restart_required"] is False
    before = rig.paths.runtime_config_file.stat().st_mtime_ns
    assert rig.client.put(
        "/api/config", json={"changes": {"diary": {"write_after_hour": 21}}}
    ).json() == {
        "ok": True,
        "changed": [],
        "restart_required": False,
    }
    assert rig.paths.runtime_config_file.stat().st_mtime_ns == before


def test_missing_sections_are_created_and_logs_only_contain_field_names(
    rig: ConfigRig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    response = rig.client.put(
        "/api/config",
        json={"changes": {"time": {"timezone": "Asia/Shanghai"}, "log_level": "DEBUG"}},
    )
    assert response.json()["changed"] == ["time.timezone", "log_level"]
    raw = tomllib.loads(rig.paths.runtime_config_file.read_text(encoding="utf-8"))
    assert raw["time"]["timezone"] == "Asia/Shanghai"
    assert raw["log_level"] == "DEBUG"
    messages = "\n".join(
        record.message for record in caplog.records if record.name == "aureus.web.config_files"
    )
    assert "time.timezone" in messages and "log_level" in messages
    assert "Asia/Shanghai" not in messages and "DEBUG" not in messages
    assert rig.timeline.count_records() == 0
    assert ConfigService(rig.paths).restart_required is False  # 新进程自然清零。


@pytest.mark.parametrize("content", ["[diary", "[diary]\nwrite_after_hour = 99"])
def test_broken_file_returns_422_without_a_local_path(rig: ConfigRig, content: str) -> None:
    rig.paths.runtime_config_file.write_text(content, encoding="utf-8")
    response = rig.client.get("/api/config")
    assert response.status_code == 422
    assert "aureus.toml" in response.json()["detail"]
    assert str(rig.paths.home) not in response.text


def test_write_failure_preserves_bytes_and_restart_flag(
    rig: ConfigRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_original(rig)

    def fail(*args: Any) -> None:
        raise OSError("disk failed")

    monkeypatch.setattr("aureus.common.toml_edit.os.replace", fail)
    response = rig.client.put(
        "/api/config",
        json={"changes": {"log_level": "DEBUG", "heartbeat": {"typing_delay_enabled": False}}},
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "写不进配置文件。"
    assert rig.service.runtime.heartbeat.typing_delay_enabled
    assert rig.paths.runtime_config_file.read_bytes() == ORIGINAL.encode("utf-8")
    assert rig.service.restart_required is False
    assert list(rig.paths.config_dir.glob("*.tmp")) == []


def test_reflection_controls_are_visible_validated_and_reloaded(rig: ConfigRig) -> None:
    data = rig.client.get("/api/config").json()
    fields = data["schema"]["$defs"]["HeartbeatConfig"]["properties"]
    key = "nightly_reflection_enabled"
    assert fields[key]["x-aureus-meta"]["title"] == "自主反思"
    for name, default, minimum, maximum in (
        ("reflection_daily_limit", 3, 1, 24),
        ("reflection_cooldown_hours", 4, 0.25, 168),
        ("reflection_lookback_hours", 24, 1, 168),
    ):
        field = fields[name]
        assert data["config"]["heartbeat"][name] == default
        assert (field["minimum"], field["maximum"]) == (minimum, maximum)
        meta = field["x-aureus-meta"]
        assert meta["tab"] == "heartbeat" and not meta["hidden"] and "反思" in meta["title"]
        assert meta["effect"] == "live" and meta["depends_on"] == "heartbeat." + key
        for value in (0, maximum + 1):
            response = rig.client.put("/api/config", json={"changes": {"heartbeat": {name: value}}})
            assert response.status_code == 422
    changes = {
        key: False,
        "reflection_daily_limit": 2,
        "reflection_cooldown_hours": 0.5,
        "reflection_lookback_hours": 7,
    }
    saved = rig.client.put("/api/config", json={"changes": {"heartbeat": changes}})
    assert saved.status_code == 200 and saved.json()["restart_required"]
    config = load_runtime_config(rig.paths).heartbeat
    assert all(getattr(config, name) == value for name, value in changes.items())


def test_sticker_weight_and_index_settings_reopen_together(rig: ConfigRig) -> None:
    data = rig.client.get("/api/config").json()
    fields = data["schema"]["$defs"]["HeartbeatConfig"]["properties"]
    key = "qq_emoji_cooldown_seconds"
    meta = fields[key]["x-aureus-meta"]
    assert meta["effect"] == "live" and fields[key]["default"] == 180.0
    assert "跨会话" in meta["hint"] and "仍可选中" in meta["hint"]
    assert "最短间隔" not in meta["hint"]
    values = {
        "heartbeat": {
            key: 0.0,
            "qq_emoji_inbound_match_enabled": True,
            "qq_emoji_selection_enabled": False,
            "qq_emoji_image_similarity_enabled": False,
        },
        "indexing": {"auto_build_enabled": True, "batch_size": 1, "interval_seconds": 0.0},
    }
    saved = rig.client.put("/api/config", json={"changes": values})
    assert saved.status_code == 200 and saved.json()["restart_required"]
    path = rig.paths.runtime_config_file
    before = path.read_bytes()
    for bad in (
        {"heartbeat": {key: 86401}},
        {"indexing": {"batch_size": 0}},
        {"indexing": {"interval_seconds": -1}},
    ):
        assert rig.client.put("/api/config", json={"changes": bad}).status_code == 422
        assert path.read_bytes() == before
    loaded = load_runtime_config(rig.paths)
    viewed = rig.client.get("/api/config").json()["config"]
    for section, expected in values.items():
        for name, value in expected.items():
            assert getattr(getattr(loaded, section), name) == viewed[section][name] == value
    assert loaded.heartbeat.qq_emoji_followup_cooldown_seconds == 60.0
    assert loaded.heartbeat.effective_qq_emoji_duel_cooldown_seconds == 180.0


@pytest.mark.parametrize("legacy", [True, False])
def test_independent_output_settings_survive_parent_edits_and_restore(
    rig: ConfigRig, legacy: bool
) -> None:
    path = rig.paths.runtime_config_file
    parents = {
        "style_guard": {"enabled": False},
        "heartbeat": {"qq_emoji_selection_enabled": False},
    }
    if legacy:
        path.write_text(
            "[style_guard]\nenabled = false\nblock_upstream_policy_errors = true\n"
            "[heartbeat]\nqq_emoji_selection_enabled = false\n",
            encoding="utf-8",
        )
        rig.service.write_runtime({"log_level": "DEBUG"})
    else:
        rig.service.write_runtime(parents)

    def values() -> tuple[bool, bool]:
        config = load_runtime_config(rig.paths)
        return config.style_guard.intercept_model_errors, config.heartbeat.qq_repeat_text_enabled

    assert values() == (not legacy, not legacy)
    rig.service.write_runtime({"style_guard": {"enabled": True}})
    assert values() == (not legacy, not legacy)
    rig.service.write_runtime(parents)
    assert values() == (not legacy, not legacy)
    for name in ("heartbeat.qq_repeat_text_enabled", "style_guard.intercept_model_errors"):
        rig.client.post(
            "/api/config/restore-default", json=rig.reviewed_field(name)
        ).raise_for_status()
    assert values() == (True, True)
    for name in ("heartbeat.qq_emoji_selection_enabled", "style_guard.enabled"):
        rig.client.post(
            "/api/config/restore-default", json=rig.reviewed_field(name)
        ).raise_for_status()
    assert values() == (True, True)
    assert "block_upstream_policy_errors" not in path.read_text(encoding="utf-8")
