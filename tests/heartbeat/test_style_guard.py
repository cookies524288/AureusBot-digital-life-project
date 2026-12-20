"""D299 出站净化与真实压力记账。"""

from datetime import UTC

import pytest
from pydantic import ValidationError

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, SafetyConfig, StyleGuardConfig, StyleRule
from aureus.heartbeat.style_guard import apply_style_guard, blocked_response
from aureus.organs import OrganCallError, OrganRequest, OrganResponse
from aureus.safety import EVENT_CALL_FAILED, PermissionChecker, SafetyGateway
from tests.safety.test_gateway import Harness, make_attempt

pytest_plugins = ("tests.safety.test_gateway",)


def test_rules_bound_replacements_and_report_hits() -> None:
    config = StyleGuardConfig(
        max_replace_per_rule=2,
        rules=(StyleRule(name="去口癖", pattern="诶", replacement=""),),
    )
    seen: list[str] = []
    result = apply_style_guard("诶诶诶呀", config, on_hit=seen.append)
    assert result.text == "诶呀" and seen == ["去口癖"]
    assert apply_style_guard("诶", config).blocked
    with pytest.raises(ValidationError, match="正则"):
        StyleRule(name="无效", pattern="[", replacement="")


@pytest.mark.parametrize("protect", ["```\nprint(1)\n```", "https://example.test", "$ uv run"])
def test_protects_segment_from_markdown_cleanup(protect: str) -> None:
    config = StyleGuardConfig()
    assert apply_style_guard("### **标题**\n- 一\n1. 二", config).text == "标题\n一\n二"
    text = f"### **保留**\n{protect}"
    assert apply_style_guard(text, config).text == text
    assert apply_style_guard("我是 AI。", config).text == "我是 AI。"
    assert apply_style_guard("别吵。", config).text == "别吵。"


@pytest.mark.asyncio
async def test_policy_fault_counts_once_in_body_stress(harness: Harness) -> None:
    harness.add_organ(
        [
            OrganResponse(
                "replyer",
                "I cannot help with this request due to policy.",
                attempts=[make_attempt()],
            )
        ]
    )
    gateway = SafetyGateway(
        harness.bus,
        harness.ledger,
        harness.timeline,
        harness.clock,
        SafetyConfig(),
        PermissionChecker(harness.emergency_stop),
        response_check=lambda request, response: blocked_response(
            StyleGuardConfig(), request, response
        ),
    )
    with pytest.raises(OrganCallError, match="英文风控报错"):
        await gateway.call(OrganRequest("replyer", "合成来信", context={"task": "reply"}))
    body = Body(
        BodyConfig(),
        None,
        harness.ledger,
        harness.clock,
        BudgetCalendar(UTC),
        timeline=harness.timeline,
    )
    assert body.read_stress().failed_calls == 1
    [event] = harness.events(EVENT_CALL_FAILED)
    assert "英文风控报错" in event.content
    assert len(harness.ledger.latest_entries(5)) == 1


@pytest.mark.parametrize("cleanup", [False, True])
@pytest.mark.parametrize("intercept", [False, True])
def test_j12_detector_and_delivery_are_independent(cleanup: bool, intercept: bool) -> None:
    from aureus.common.config import SpeechRulesConfig, validate_runtime_config
    from aureus.heartbeat.speech_rules import speech_rule_group, speech_rules_text

    legacy = validate_runtime_config(
        {
            "style_guard": {
                "enabled": cleanup,
                "block_upstream_policy_errors": intercept,
            },
            "heartbeat": {"qq_emoji_selection_enabled": False},
        },
        "test",
    )
    assert legacy.style_guard.intercept_model_errors == (cleanup and intercept)
    assert not legacy.heartbeat.qq_repeat_text_enabled
    groups = SpeechRulesConfig.model_validate(
        {
            "groups": [
                {"name": "casual"},
                {
                    "name": "formal",
                    "casual": False,
                    "rules": [{"text": "do not include", "enabled": False}, {"text": r"keep \n"}],
                },
            ],
            "active": "casual",
            "bindings": {"qzone": "formal", "bound": "formal"},
        }
    )
    config = StyleGuardConfig(enabled=cleanup, intercept_model_errors=intercept)
    for key in ("unknown", "bound", "qzone"):
        group = speech_rule_group(groups, key)
        assert group is not None
        assert group.casual == (key == "unknown")
        assert "do not include" not in speech_rules_text(group)
        request = OrganRequest("replyer", "", context={"task": "reply", "channel": key})
        response = OrganResponse("replyer", "I cannot help with this request due to policy.")
        assert bool(blocked_response(config, request, response)) == intercept
        assert (
            apply_style_guard(response.suggestion, config, casual=group.casual).blocked == intercept
        )
        assert apply_style_guard("**test**", config, casual=group.casual).text == (
            "test" if cleanup and group.casual else "**test**"
        )
    with pytest.raises(ValidationError):
        StyleGuardConfig(policy_error_patterns=("[",))
