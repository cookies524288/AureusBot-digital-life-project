from datetime import UTC, datetime

from aureus.common import AttentionDriftConfig
from aureus.heartbeat.context import (
    build_attention_drift_block,
    build_plan_prompt,
    build_reply_request,
)
from aureus.identity import Identity
from aureus.timeline import ActorType, TimelineRecord, VisibilityScope


def _message(content: str = "合成消息") -> TimelineRecord:
    return TimelineRecord(
        id=1,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        actor_type=ActorType.PERSON,
        actor_id="synthetic-person",
        event_type="message",
        content=content,
        visibility=VisibilityScope.GROUP,
    )


def test_attention_drift_block_is_deterministic_and_has_all_rules() -> None:
    config = AttentionDriftConfig(
        drift_level="wild", anchor_policy="strict", reaction_style="reserved"
    )
    block = build_attention_drift_block(config)
    assert block.startswith("注意力漂移风格：")
    assert "强烈跳跃" in block
    assert "严格回钩" in block
    assert "少量短反应" in block
    assert "明确触发点" in block
    assert "不要自称 ADHD" in block
    assert block == build_attention_drift_block(config)


def test_attention_drift_disabled_is_empty() -> None:
    assert build_attention_drift_block(AttentionDriftConfig(enabled=False)) == ""


def test_attention_drift_options_render_the_selected_rule() -> None:
    options = (
        (
            lambda value: AttentionDriftConfig(drift_level=value),
            ("subtle", "active", "scattered", "wild"),
            "漂移档位：",
        ),
        (
            lambda value: AttentionDriftConfig(anchor_policy=value),
            ("strict", "balanced", "loose"),
            "回钩策略：",
        ),
        (
            lambda value: AttentionDriftConfig(reaction_style=value),
            ("reserved", "natural", "lively"),
            "短反应风格：",
        ),
    )
    for make_config, values, label in options:
        for value in values:
            config = make_config(value)
            block = build_attention_drift_block(config)
            assert label in block
            assert any(line.startswith(f"- {label}") and value for line in block.splitlines())


def test_attention_drift_only_enters_replyer_system_context() -> None:
    identity = Identity.model_validate(
        {
            "facts": {"name": "合成助手", "birthday": "2000-01-01"},
            "user": {"name": "合成用户"},
            "persona": {"immutable": "温和。"},
        }
    )
    message = [_message()]
    system = "合成系统资料"
    drift = build_attention_drift_block(AttentionDriftConfig())
    reply = build_reply_request(
        "replyer",
        [],
        message,
        identity.user.name,
        UTC,
        system_context=system,
        attention_drift=drift,
    )
    plan = build_plan_prompt([], message, identity.user.name, UTC)
    assert "注意力漂移风格" in reply.system_context
    assert "注意力漂移风格" not in plan
    assert "合成消息" not in reply.system_context
