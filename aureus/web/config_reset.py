"""Reviewed runtime resets and retention safeguards (D463, D469)."""

import hashlib
import json
from collections.abc import MutableMapping
from typing import Any

from tomlkit.toml_document import TOMLDocument

from aureus.common import ConfigError, RuntimeConfig
from aureus.common.config_heartbeat_planning import MEMO_LIMIT_HINT

MEMO_LIMIT = "heartbeat.memos_max_items"
FOLLOWUP_COOLDOWN = "qq_emoji_followup_cooldown_seconds"
DUEL_COOLDOWN = "qq_emoji_duel_cooldown_seconds"
RETIRED_OVERRIDES = {
    "heartbeat.planner_steering_max_interrupts": "inbox_debounce_max_restarts",
    "heartbeat.priority_handoff_enabled": "idle_priority_handoff_enabled",
    "heartbeat.thoughts_enabled": "open_loops_enabled",
    "heartbeat.thoughts_max_active": "open_loops_max_active",
    "heartbeat.thoughts_decay_hours": "open_loops_decay_hours",
    "style_guard.intercept_model_errors": "block_upstream_policy_errors",
    "memory.heuristic_max_results": "heuristic_fact_max_results",
    "chinese_typo.correction_delay_seconds": "recall_delay_seconds",
}


RETENTION_WARNINGS = {
    "heartbeat.thoughts_max_active": "减少上限会让旧念头更早被放下，历史记录仍保留。",
    "heartbeat.thoughts_decay_hours": "缩短半衰期会让念头更早被放下，历史记录仍保留。",
    MEMO_LIMIT: MEMO_LIMIT_HINT,
    "body.sample_retention_days": (
        "正常启动时永久删除超期身体读数，即使停止采样也会清理。最短保留期为 1 天。"
    ),
    "snapshots.max_total_megabytes": (
        "启动时从最旧的快照 ZIP 开始永久删除，直到达到清理目标。最新一份即使超出目标也会保留。"
    ),
}


def protected_reset(key: str) -> bool:
    """Keep authorization, publication, lists, quotas and retention out of preferences."""
    return (
        key in RETENTION_WARNINGS
        or key.startswith(
            (
                "safety.",
                "web.",
                "qq.",
                "qzone.",
                "initiative.",
                "exploration.",
                "persona_growth.",
                "speech_rules.",
                "heartbeat.chat_",
                "heartbeat.qq_repeat",
                "heartbeat.qq_reaction_",
            )
        )
        or key
        in {
            "style_guard.rules",
            "style_guard.policy_error_patterns",
            "chinese_typo.blacklist",
            "heartbeat.qq_emoji_collection_enabled",
            "heartbeat.qq_emoji_review_auto_register",
            "heartbeat.qq_emoji_registration_limit",
            "heartbeat.qq_emoji_selection_enabled",
            "heartbeat.qq_emoji_play_enabled",
            "heartbeat.qq_emoji_duel_enabled",
            "heartbeat.qq_emoji_followup_enabled",
            "heartbeat.qq_emoji_visual_enabled",
            "heartbeat.qq_emoji_maintenance_enabled",
            "heartbeat.qq_emoji_inbound_match_enabled",
            "heartbeat.qq_emoji_image_similarity_enabled",
            "heartbeat.qq_emoji_replacement_suggestion_enabled",
            "heartbeat.nightly_reflection_enabled",
            "heartbeat.associative_thoughts_enabled",
            "heartbeat.broadcast_cognitive_state",
            "heartbeat.identity_changes_in_prompt",
            "heartbeat.thoughts_enabled",
            "heartbeat.memos_enabled",
            "heartbeat.planner_subagent_async_enabled",
            "heartbeat.working_memory_capacity",
            "heartbeat.working_memory_retain",
            "heartbeat.remember_action_outcomes",
            "body.energy_enabled",
            "body.state_in_prompt_enabled",
            "body.sample_enabled",
            "people.history_in_reply_enabled",
            "people.history_in_reply_limit",
            "vision.enabled",
            "vision.background_descriptions",
            "vision.similar_caption_hints",
            "vision.continue_recognition_on_switch",
            "vision.text_image_wait_seconds",
            "vision.background_description_limit",
            "vision.max_images_per_request",
            "vision.high_detail_images_per_request",
            "vision.history_scan_limit",
            "language.expression_selector_enabled",
            "language.expression_quality_enabled",
            "language.recall_enabled",
            "indexing.auto_build_enabled",
            "judge.enabled",
            "judge.state_context_enabled",
            "diary.enabled",
            "diary.max_input_chars",
            "memory.enabled",
            "memory.record_lived_episodes",
            "memory.consolidation_enabled",
            "memory.consolidation_extract_enabled",
            "memory.recall_enabled",
            "memory.graph_recall_enabled",
            "memory.heuristic_recall_enabled",
            "memory.recall_feedback_enabled",
            "heartbeat.reflection_daily_limit",
            "heartbeat.planner_max_calls_per_round",
            "heartbeat.planner_max_total_calls",
            "heartbeat.planner_max_rounds",
            "heartbeat.planner_tool_budget_seconds",
            "heartbeat.planner_duplicate_call_limit",
            "heartbeat.planner_subagent_enabled",
            "heartbeat.planner_subagent_organ",
            "heartbeat.fact_boundary_guard_enabled",
            "heartbeat.max_reply_messages",
            "agenda.max_open_per_person",
            "agenda.max_due_days",
            "agenda.expire_grace_days",
            "interests.max_changes_per_day",
            "interests.max_active",
            "body.user_reserve_fraction",
            "language.cleanup_enabled",
            "language.cleanup_batch_limit",
            "language.cleanup_interval_hours",
            "people.profile_alias_maintenance_in_reply_enabled",
            "people.profile_content_maintenance_in_reply_enabled",
            "style_guard.intercept_model_errors",
            "style_guard.enabled",
        }
    )


class RuntimeConflictError(ConfigError):
    """A reviewed value or reset is no longer current."""


def field_value(values: dict[str, Any], key: str) -> Any:
    """Look up a dotted key in the nested runtime view."""
    if key in values:
        return values[key]
    section, _, field = key.rpartition(".")
    return (values[section] if section else values)[field]


def check_expected(
    current: dict[str, Any], keys: set[str], expected: dict[str, Any] | None
) -> None:
    """Reject stale field baselines while allowing independent edits."""
    if expected is None:
        return

    def matches(key: str) -> bool:
        before = field_value(current, key)
        return (
            key in expected
            and before == expected[key]
            and isinstance(before, bool) == isinstance(expected[key], bool)
        )

    if not all(matches(key) for key in keys):
        raise RuntimeConflictError("设置已变更，请重新读取并核对后再提交。")


def reset_snapshot(document: TOMLDocument, keys: set[str], running: dict[str, Any]) -> str:
    """Bind reset scope, settings and activation to the reviewed preview."""
    # Include explicit default overrides and the running baseline used for activation labels.
    contents = (
        document.as_string(),
        sorted(keys),
        running,
        RuntimeConfig().model_dump(mode="json"),
    )
    return hashlib.sha256(json.dumps(contents, sort_keys=True).encode()).hexdigest()


def normalize_debounce(table: MutableMapping[str, Any], keys: set[str]) -> None:
    """Keep the unedited value when splitting an old shared switch (D142)."""
    if keys.isdisjoint({"heartbeat.message_debounce_mode", "heartbeat.planner_message_steering"}):
        return
    if table.pop("inbox_debounce_enabled", None) is False:
        table.setdefault("message_debounce_mode", "off")
        table.setdefault("planner_message_steering", False)


_OUTPUT_GATES = {
    "style_guard": ("enabled", "intercept_model_errors"),
    "heartbeat": ("qq_emoji_selection_enabled", "qq_repeat_text_enabled"),
}


def preserve_output_gates(table: MutableMapping[str, Any], section: str, keys: set[str]) -> None:
    """Pin the effective value before editing the old parent switch (D466, D468)."""
    if section not in _OUTPUT_GATES:
        return
    parent, independent = _OUTPUT_GATES[section]
    if f"{section}.{parent}" in keys and independent not in table:
        old = table.pop("block_upstream_policy_errors", True) if section == "style_guard" else True
        table[independent] = table.get(parent, True) and old


def remove_overrides(document: TOMLDocument, keys: set[str]) -> list[str]:
    """Remove only selected overrides, retaining the semantics of legacy pairs."""
    changed: list[str] = []
    default = RuntimeConfig().heartbeat.qq_emoji_duel_cooldown_seconds

    heartbeat = document.get("heartbeat")
    if isinstance(heartbeat, MutableMapping):
        normalize_debounce(heartbeat, keys)
    for section, (_, independent) in _OUTPUT_GATES.items():
        table = document.get(section)
        if isinstance(table, MutableMapping) and f"{section}.{independent}" not in keys:
            preserve_output_gates(table, section, keys)
    for key in sorted(keys):
        section, _, field = key.rpartition(".")
        table = document.get(section) if section else document
        if not isinstance(table, MutableMapping):
            continue
        if section in _OUTPUT_GATES:
            parent, independent = _OUTPUT_GATES[section]
            if (
                field == independent
                and f"{section}.{parent}" not in keys
                and table.get(parent) is False
            ):
                if table.get(field) is not True:
                    table[field] = True
                    changed.append(key)
                if section == "style_guard":
                    table.pop("block_upstream_policy_errors", None)
                continue
        legacy = RETIRED_OVERRIDES.get(key)
        if legacy and legacy in table:
            del table[legacy]
            if field not in table:
                changed.append(key)
        if key in {"heartbeat.memos_enabled", MEMO_LIMIT}:
            for retired_key in ("thought_todo_retention_days", "thought_todo_max_pending"):
                if retired_key in table:
                    del table[retired_key]
        if (
            key == f"heartbeat.{DUEL_COOLDOWN}"
            and f"heartbeat.{FOLLOWUP_COOLDOWN}" not in keys
            and table.get(FOLLOWUP_COOLDOWN, default) != default
        ):
            if table.get(DUEL_COOLDOWN) != default:
                table[DUEL_COOLDOWN] = default
                changed.append(key)
            continue
        if field in table:
            if key == f"heartbeat.{FOLLOWUP_COOLDOWN}" and f"heartbeat.{DUEL_COOLDOWN}" not in keys:
                if DUEL_COOLDOWN not in table and table[field] != default:
                    table[DUEL_COOLDOWN] = table[field]
                elif table.get(DUEL_COOLDOWN) == default:
                    del table[DUEL_COOLDOWN]
            del table[field]
            changed.append(key)

    return changed
