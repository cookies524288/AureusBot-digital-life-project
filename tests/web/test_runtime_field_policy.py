"""R45. Exercise runtime edits and resets through the authenticated Web routes."""

import tomllib
from collections.abc import Iterator
from pathlib import Path
from random import Random
from typing import Any

import pytest
import tomlkit

from aureus.common import RuntimeConfig, load_runtime_config
from aureus.heartbeat.speech_rules import speech_rule_group, speech_rules_text
from aureus.heartbeat.style_guard import apply_style_guard
from aureus.heartbeat.typo_generator import ChineseTypoGenerator
from tests.common.test_config_metadata import runtime_fields
from tests.web.config_rig import ConfigRig
from tests.web.test_timeline_api import GOOD

_API = "/api/config"
_RESET = f"{_API}/restore-default"
_RESET_ALL = f"{_API}/restore-defaults"
_SESSION = "qq.group:123"
_MODE = "message_debounce_mode"
_STEER = "planner_message_steering"
_CAP = "planner_steering_max_interrupts"


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[ConfigRig]:
    made = ConfigRig(tmp_path)
    try:
        made.log_in()
        yield made
    finally:
        made.close()


def _rule_changes(name: str) -> dict[str, Any]:
    return {
        "speech_rules": {
            "groups": [
                {"name": "global", "rules": [], "casual": True},
                {
                    "name": name,
                    "rules": [{"text": name, "enabled": True}],
                    "casual": False,
                },
            ],
            "active": "global",
            "bindings": {_SESSION: name},
        },
        "style_guard": {
            "rules": [{"name": name, "pattern": "hello", "replacement": name, "enabled": True}],
            "policy_error_patterns": [f"blocked-{name}"],
        },
        "chinese_typo": {"blacklist": [name], "error_rate": 0.5},
    }


def _check_rules(config: RuntimeConfig, name: str) -> None:
    bound = speech_rule_group(config.speech_rules, _SESSION)
    assert bound is not None and not bound.casual and name in speech_rules_text(bound)
    assert speech_rules_text(speech_rule_group(config.speech_rules, "other")) == ""
    assert apply_style_guard("hello", config.style_guard).text == name
    assert apply_style_guard(f"blocked-{name}", config.style_guard).blocked
    generator = ChineseTypoGenerator(
        config.chinese_typo,
        {"shi4": ["市"]},
        {"市": 20},
        {},
        lambda _: ["shi4"],
        list,
        Random(1),
    )
    assert generator._change(name) == (name, ())
    assert generator._change("世") == ("市", ("世",))


def test_structured_edit_clear_readback_and_cold_behavior(rig: ConfigRig) -> None:
    for name in ("事", "式"):
        changes = _rule_changes(name)
        response = rig.client.put(_API, json={"changes": changes})
        assert response.status_code == 200, response.text
        readback = rig.client.get(_API).json()["config"]
        cold = load_runtime_config(rig.paths)
        for section, fields in changes.items():
            for key, value in fields.items():
                assert readback[section][key] == cold.model_dump(mode="json")[section][key] == value
        _check_rules(cold, name)

    clear = {
        "speech_rules": {"groups": [], "bindings": {}, "active": ""},
        "style_guard": {"rules": [], "policy_error_patterns": []},
        "chinese_typo": {"blacklist": []},
    }
    response = rig.client.put(_API, json={"changes": clear})
    assert response.status_code == 200, response.text
    readback = rig.client.get(_API).json()["config"]
    config = load_runtime_config(rig.paths)
    for section, fields in clear.items():
        for key, value in fields.items():
            assert readback[section][key] == config.model_dump(mode="json")[section][key] == value
    assert speech_rule_group(config.speech_rules, _SESSION) is None
    assert apply_style_guard("hello", config.style_guard).text == "hello"
    assert not apply_style_guard("blocked-式", config.style_guard).blocked


def test_malformed_rule_edits_never_commit_other_fields(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    before = b'log_level = "WARNING"\n'
    path.write_bytes(before)
    invalid = [
        {"speech_rules": {"groups": [{"name": "a", "rules": [{"text": None}]}]}},
        {"speech_rules": {"groups": [{"name": "a", "casual": 1}]}},
        {"speech_rules": {"bindings": {_SESSION: "unknown"}}},
        {"speech_rules": {"bindings": {_SESSION: []}}},
        {"style_guard": {"rules": [{"name": "x", "pattern": "a", "replacement": r"\g<missing>"}]}},
        {"style_guard": {"policy_error_patterns": ["["]}},
        {"style_guard": {"policy_error_patterns": ["x{99999999999}"]}},
        {"chinese_typo": {"blacklist": [42]}},
        {"heartbeat": {"qq_reaction_allowed_ids": [None]}},
        {"qzone": {"allowed_friend_account_ids": [{"id": "123"}]}},
        {"heartbeat": {"inbox_debounce_enabled": False}},
    ]
    for entry in invalid:
        response = rig.client.put(_API, json={"changes": {"log_level": "DEBUG", **entry}})
        assert response.status_code == 422, response.text
        assert path.read_bytes() == before and not rig.service.restart_required


def test_j04_hidden_overrides_group_dependencies_and_legacy_reset(rig: ConfigRig) -> None:
    path = rig.paths.runtime_config_file
    defaults = RuntimeConfig().model_dump(mode="json")
    fields = runtime_fields()
    hidden: dict[str, dict[str, Any]] = {}
    for key, node in fields.items():
        if node["x-aureus-meta"]["hidden"]:
            section, name = key.split(".")
            hidden.setdefault(section, {})[name] = defaults[section][name]
    hidden["heartbeat"].update(
        planner_input_limit_tokens=4200, advance_biomodel=True, session_notes_enabled=False
    )
    hidden["memory"]["knowledge_vector_enabled"] = False
    path.write_text(tomlkit.dumps(hidden), encoding="utf-8")
    view = rig.client.get(_API).json()
    for section, values in hidden.items():
        definition = view["schema"]["properties"][section]["$ref"].rsplit("/", 1)[-1]
        properties = view["schema"]["$defs"][definition]["properties"]
        assert values.keys().isdisjoint(view["config"][section])
        assert values.keys().isdisjoint(properties)
        for field, value in values.items():
            changes = {section: {field: value}}
            assert rig.client.put(_API, json={"changes": changes}).status_code == 403
            assert rig.client.post(_RESET, json={"field": f"{section}.{field}"}).status_code == 403

    initial = tomllib.loads(path.read_text(encoding="utf-8"))
    initial["heartbeat"].update(inbox_debounce_enabled=False, inbox_debounce_max_restarts=3)
    initial["web"]["session_days"] = 9
    initial.update(_rule_changes("事"))
    path.write_text(tomlkit.dumps(initial), encoding="utf-8")
    before = path.read_bytes()
    invalid = {"log_level": "DEBUG", "speech_rules": {"active": "missing"}}
    assert rig.client.put(_API, json={"changes": invalid}).status_code == 422
    rejected = rig.client.post(
        _RESET,
        json={
            "field": "speech_rules.groups",
            "password": GOOD,
            "expected": {"speech_rules.groups": initial["speech_rules"]["groups"]},
        },
    )
    assert rejected.status_code == 422 and "不存在的组" in rejected.json()["detail"]
    assert rig.client.post(_RESET, json={"field": "web.session_days"}).status_code == 403
    assert path.read_bytes() == before and not rig.service.restart_required
    restored = rig.client.post(_RESET, json=rig.reviewed_field("web.session_days"))
    assert (
        restored.status_code == 200 and restored.json()["value"] == defaults["web"]["session_days"]
    )
    _check_rules(load_runtime_config(rig.paths), "事")
    ordinary = rig.client.post(_RESET_ALL, json=rig.reviewed_reset())
    assert ordinary.status_code == 200
    ordinary_config = load_runtime_config(rig.paths)
    assert ordinary_config.chinese_typo.error_rate == RuntimeConfig().chinese_typo.error_rate
    assert ordinary_config.chinese_typo.blacklist == ("事",)
    assert apply_style_guard("hello", ordinary_config.style_guard).text == "事"
    restored = rig.client.post(_RESET_ALL, json=rig.reviewed_reset(protected=True))
    assert restored.status_code == 200, restored.text
    readback = rig.client.get(_API).json()["config"]
    assert restored.json()["config"] == readback
    assert readback["speech_rules"] == defaults["speech_rules"]
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    for section, overrides in hidden.items():
        assert raw[section] == overrides
    cold = load_runtime_config(rig.paths)
    assert cold.heartbeat.planner_input_limit_tokens == 4200
    assert not cold.heartbeat.session_notes_enabled and not cold.memory.knowledge_vector_enabled
    assert cold.speech_rules == RuntimeConfig().speech_rules
    assert speech_rule_group(cold.speech_rules, _SESSION) is None
    assert apply_style_guard("hello", cold.style_guard).text == "hello"


def test_single_binding_reset_keeps_active_group_and_rules(rig: ConfigRig) -> None:
    assert rig.client.put(_API, json={"changes": _rule_changes("事")}).status_code == 200
    schema = rig.client.get(_API).json()["schema"]
    assert schema["$defs"]["SpeechRulesConfig"]["properties"]["bindings"]["default"] == {}
    response = rig.client.post(_RESET, json=rig.reviewed_field("speech_rules.bindings"))
    assert response.status_code == 200 and response.json()["value"] == {}
    config = load_runtime_config(rig.paths)
    assert not config.speech_rules.bindings and len(config.speech_rules.groups) == 2
    group = speech_rule_group(config.speech_rules, _SESSION)
    assert group is not None and group.name == "global"
    assert apply_style_guard("hello", config.style_guard).text == "事"


@pytest.mark.parametrize("layout", ["old", "mixed", "new"])
def test_debounce_edits_and_resets_keep_unedited_successors(rig: ConfigRig, layout: str) -> None:
    path = rig.paths.runtime_config_file
    initial: dict[str, Any] = {}
    if layout != "new":
        initial.update(inbox_debounce_enabled=False, inbox_debounce_max_restarts=4)
    if layout != "old":
        initial.update(message_debounce_mode="fast", planner_steering_max_interrupts=0)
    if layout == "new":
        initial["planner_message_steering"] = False
    defaults = RuntimeConfig().heartbeat.model_dump()
    for field, value in ((_MODE, "natural"), (_STEER, True), (_CAP, 2)):
        for edit in (False, True):
            path.write_text(tomlkit.dumps({"heartbeat": initial}), encoding="utf-8")
            expected = load_runtime_config(rig.paths).heartbeat.model_dump()
            if edit:
                update = {"heartbeat": {field: value}}
                response = rig.client.put(_API, json={"changes": update})
                assert response.status_code == 200
                expected[field] = value
                assert load_runtime_config(rig.paths).heartbeat.model_dump() == expected
            response = rig.client.post(_RESET, json={"field": f"heartbeat.{field}"})
            assert response.status_code == 200 and response.json()["value"] == defaults[field]
            expected[field] = defaults[field]
            assert load_runtime_config(rig.paths).heartbeat.model_dump() == expected
            assert rig.client.get(_API).json()["config"]["heartbeat"][field] == defaults[field]
            response = rig.client.post(_RESET_ALL, json=rig.reviewed_reset())
            assert response.status_code == 200, response.text
            assert load_runtime_config(rig.paths).heartbeat.model_dump() == defaults
            assert tomllib.loads(path.read_text(encoding="utf-8")).get("heartbeat", {}) == {}
