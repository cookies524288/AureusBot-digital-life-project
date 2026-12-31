"""T11. Image settings retain their own preferences across disable, restart and reset."""

import tomllib
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from aureus.common import AureusPaths, MemoryConfig
from aureus.common.config import load_runtime_config
from aureus.web.config_files import ConfigService
from tests.common.test_config_metadata import COMMENTED_FIELD, EXAMPLE
from tests.web.config_rig import ConfigRig

CONTROLS = {
    "image_write_enabled": (True, "memory.enabled"),
    "image_self_enabled": (True, "memory.image_write_enabled"),
    "image_stickers_enabled": (True, "memory.image_write_enabled"),
    "image_forwards_enabled": (True, "memory.image_write_enabled"),
    "image_local_compensation_enabled": (True, "memory.image_write_enabled"),
    "image_paid_compensation_enabled": (False, "memory.image_local_compensation_enabled"),
    "image_recall_enabled": (True, "memory.recall_enabled"),
    "image_auto_recall_enabled": (True, "memory.image_recall_enabled"),
    "image_exact_recall_enabled": (True, "memory.image_recall_enabled"),
    "image_similar_recall_enabled": (True, "memory.image_recall_enabled"),
    "image_text_recall_enabled": (True, "memory.image_recall_enabled"),
    "image_query_tool_enabled": (True, "memory.image_recall_enabled"),
    "image_sticker_auto_enabled": (False, "memory.image_auto_recall_enabled"),
    "image_replyer_enabled": (True, "memory.image_auto_recall_enabled"),
}
LIMITS = {
    "image_query_count": (3, 1, 8, "memory.image_recall_enabled"),
    "image_candidate_limit": (8, 1, 100, "memory.image_recall_enabled"),
    "image_result_limit": (3, 1, 20, "memory.image_auto_recall_enabled"),
    "image_planner_chars": (800, 0, 4000, "memory.image_auto_recall_enabled"),
    "image_replyer_chars": (400, 0, 2000, "memory.image_replyer_enabled"),
    "image_similarity_explicit": (0.72, 0, 1, "memory.image_similar_recall_enabled"),
    "image_similarity_context": (0.80, 0, 1, "memory.image_similar_recall_enabled"),
    "image_similarity_high": (0.90, 0, 1, "memory.image_similar_recall_enabled"),
}
ENDPOINT = "/api/config"
ACQUISITION_CONTROLS = {
    "image_write_enabled",
    "image_self_enabled",
    "image_stickers_enabled",
    "image_forwards_enabled",
    "image_local_compensation_enabled",
    "image_paid_compensation_enabled",
}


def test_strict_controls_and_documented_defaults() -> None:
    example = tomllib.loads(COMMENTED_FIELD.sub(r"\1", EXAMPLE.read_text(encoding="utf-8")))
    for name, (default, _) in CONTROLS.items():
        assert example["memory"][name] is default
        for value in (0, 1, "false", None):
            with pytest.raises(ValidationError, match=name):
                MemoryConfig.model_validate({name: value})
    with pytest.raises(ValidationError, match="extra_forbidden"):
        MemoryConfig.model_validate({"image_history_auto_enabled": True})
    for name, (default, low, high, _) in LIMITS.items():
        assert example["memory"][name] == default
        if isinstance(default, int):
            for endpoint in (low, high):
                assert getattr(MemoryConfig.model_validate({name: endpoint}), name) == endpoint
        invalid = [True, False, "0", -1, high + 1, float("nan"), float("inf"), float("-inf")]
        if isinstance(default, int):
            invalid.append(1.5)
        for value in invalid:
            with pytest.raises(ValidationError, match=name):
                MemoryConfig.model_validate({name: value})


def test_similarity_floors_are_atomic_on_edit_and_reset(tmp_path: Path) -> None:
    def thresholds(low: float, middle: float, high: float) -> dict[str, float]:
        return dict(
            image_similarity_explicit=low,
            image_similarity_context=middle,
            image_similarity_high=high,
        )

    with closing(ConfigRig(tmp_path)) as rig:
        rig.log_in()

        def save(values: dict[str, float]) -> int:
            return rig.client.put(ENDPOINT, json={"changes": {"memory": values}}).status_code

        assert save(thresholds(0, 0.5, 1)) == 200
        assert save(thresholds(0.81, 0.85, 0.98)) == 200
        before = rig.paths.runtime_config_file.read_bytes()
        for wrong in ((0, 0, 1), (0, 1, 1), (1, 0.8, 0.9), (0.2, 0.1, 0.9), (0.1, 0.9, 0.8)):
            assert save(thresholds(*wrong)) == 422
        context = "memory.image_similarity_context"
        assert (
            rig.client.post(
                ENDPOINT + "/restore-default", json=rig.reviewed_field(context)
            ).status_code
            == 422
        )
        assert rig.paths.runtime_config_file.read_bytes() == before
        keys = [f"memory.{name}" for name in thresholds(0, 0, 0)]
        reset = rig.client.post(
            ENDPOINT + "/restore-defaults", json=rig.reviewed_reset(fields=keys)
        )
        assert reset.status_code == 200 and set(reset.json()["changed"]) == set(keys)
        assert not rig.client.get(ENDPOINT).json()["pending_runtime"]


def test_controls_and_activation(tmp_path: Path) -> None:
    home = AureusPaths(tmp_path)
    home.ensure_directories()
    home.runtime_config_file.write_text(
        "[memory]\nenabled = false\nrecall_enabled = false\n", encoding="utf-8"
    )
    active = load_runtime_config(home)
    initial = active.memory.model_copy()
    with closing(ConfigRig(tmp_path, runtime=active)) as rig:
        rig.log_in()
        before = rig.client.get(ENDPOINT).json()
        schema = before["schema"]["$defs"]["MemoryConfig"]["properties"]
        original = before["config"]["memory"]
        assert not original["enabled"] and not original["recall_enabled"]
        for name, (default, parent) in CONTROLS.items():
            node = schema[name]
            assert node["default"] is original[name] is default
            assert node["type"] == "boolean"
            meta = node["x-aureus-meta"]
            assert meta["tab"] == "memory" and meta["depends_on"] == parent
            assert meta["effect"] == ("restart" if name in ACQUISITION_CONTROLS else "live")
            assert not meta["hidden"]
            assert f"memory.{name}" not in before["readonly"] + before["no_default"]

        changes: dict[str, bool | int | float] = {
            name: not default for name, (default, _) in CONTROLS.items()
        }
        for name, (default, low, high, parent_key) in LIMITS.items():
            node = schema[name]
            assert node["default"] == original[name] == default
            assert (node["minimum"], node["maximum"]) == (low, high)
            assert node["type"] == ("integer" if isinstance(default, int) else "number")
            meta = node["x-aureus-meta"]
            assert meta["depends_on"] == parent_key and meta["effect"] == "live"
            assert f"memory.{name}" not in before["readonly"] + before["no_default"]
            changes[name] = low if isinstance(default, int) else round(default - 0.1, 2)
        response = rig.client.put(ENDPOINT, json={"changes": {"memory": changes}})
        pending = {f"memory.{name}": original[name] for name in ACQUISITION_CONTROLS}
        keys = {f"memory.{name}" for name in changes}
        assert response.status_code == 200 and response.json()["restart_required"]
        assert set(response.json()["changed"]) == keys
        saved = rig.client.get(ENDPOINT).json()
        assert saved["config"]["memory"] == {**original, **changes}
        assert saved["pending_runtime"] == pending
        live = {name: value for name, value in changes.items() if name not in ACQUISITION_CONTROLS}
        assert rig.service.runtime.memory == initial.model_copy(update=live)
        cold = ConfigService(home, load_runtime_config(home))
        assert cold.runtime.memory == initial.model_copy(update=changes)
        assert not cold.view_runtime()["pending_runtime"]

        reviewed = rig.reviewed_reset(fields=sorted(keys))
        parent = "memory.image_write_enabled"
        reset = rig.client.post(f"{ENDPOINT}/restore-default", json=rig.reviewed_field(parent))
        assert reset.status_code == 200 and reset.json()["value"] is True
        assert rig.client.post(f"{ENDPOINT}/restore-defaults", json=reviewed).status_code == 409
        assert load_runtime_config(home).memory.image_paid_compensation_enabled
        del pending[parent]
        keys.remove(parent)
        assert rig.client.get(ENDPOINT).json()["pending_runtime"] == pending
        reset = rig.client.post(
            f"{ENDPOINT}/restore-defaults", json=rig.reviewed_reset(fields=sorted(keys))
        )
        assert reset.status_code == 200 and set(reset.json()["changed"]) == keys
        assert not rig.client.get(ENDPOINT).json()["pending_runtime"]
        assert load_runtime_config(home).memory == rig.service.runtime.memory == initial
