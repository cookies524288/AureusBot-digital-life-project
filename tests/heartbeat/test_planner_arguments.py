"""Planner 工具参数的显式归一化（D180）。"""

import logging
from typing import Any

import pytest
from pydantic import ValidationError

from aureus.heartbeat.planner_arguments import normalize_tool_arguments
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools


def _validated(
    name: str,
    arguments: dict[str, Any],
    options: PlannerToolOptions | None = None,
) -> dict[str, Any]:
    tool = next(
        tool for tool in planner_tools(options or PlannerToolOptions()) if tool.name == name
    )
    normalized = normalize_tool_arguments(name, arguments)
    return tool.arguments.model_validate(normalized).model_dump()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("short", "短"), ("MEDIUM", "中"), (" Long ", "长"), ("中", "中")],
)
def test_length_accepts_chinese_and_english(raw: str, expected: str) -> None:
    data = _validated("reply", {"addressed_to_me": "yes", "reply_reference": "回应", "length": raw})
    assert data["length"] == expected


def test_length_synonym_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("reply", {"addressed_to_me": "yes", "reply_reference": "回应", "length": "中等"})
    assert caught.value.errors()[0]["loc"] == ("length",)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("是", "yes"),
        ("否", "no"),
        ("不确定", "uncertain"),
        (True, "yes"),
        (False, "no"),
        ("True", "yes"),
        ("FALSE", "no"),
    ],
)
def test_addressed_to_me_accepts_chinese_and_boolean(raw: Any, expected: str) -> None:
    data = _validated("reply", {"addressed_to_me": raw, "reply_reference": "回应"})
    assert data["addressed_to_me"] == expected


def test_addressed_to_me_unknown_word_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("reply", {"addressed_to_me": "maybe", "reply_reference": "回应"})
    assert caught.value.errors()[0]["loc"] == ("addressed_to_me",)


def test_blank_optional_fields_are_dropped() -> None:
    data = _validated(
        "reply",
        {
            "addressed_to_me": "yes",
            "reply_reference": "回应",
            "intent": "  ",
            "reason": "",
            "length": "",
        },
    )
    assert data["intent"] is None
    assert data["reason"] is None
    assert data["length"] is None


def test_blank_reply_reference_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("reply", {"addressed_to_me": "yes", "reply_reference": ""})
    assert caught.value.errors()[0]["loc"] == ("reply_reference",)


def test_numeric_string_limit_is_converted() -> None:
    data = _validated(
        "query_memory",
        {"keywords": ["木卫二"], "limit": " 8 "},
        PlannerToolOptions(recall=True),
    )
    assert data["limit"] == 8


@pytest.mark.parametrize("raw", ["8.0", "八", "8 条"])
def test_ambiguous_numeric_string_is_still_rejected(raw: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "query_memory",
            {"keywords": ["木卫二"], "limit": raw},
            PlannerToolOptions(recall=True),
        )
    assert caught.value.errors()[0]["loc"] == ("limit",)


def test_out_of_range_limit_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "query_memory",
            {"keywords": ["木卫二"], "limit": "21"},
            PlannerToolOptions(recall=True),
        )
    assert caught.value.errors()[0]["loc"] == ("limit",)


def test_single_keyword_string_becomes_array() -> None:
    data = _validated("query_memory", {"keywords": "木卫二"}, PlannerToolOptions(recall=True))
    assert data["keywords"] == ["木卫二"]


def test_keyword_string_splits_dedupes_and_caps() -> None:
    data = _validated(
        "query_memory",
        {"keywords": "木卫二，海王星、土卫六 木卫二 天狼星"},
        PlannerToolOptions(recall=True),
    )
    assert data["keywords"] == ["木卫二", "海王星", "土卫六"]


@pytest.mark.parametrize("raw", ["梗", ["梗"]])
def test_one_character_keyword_is_still_rejected(raw: Any) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("query_memory", {"keywords": raw}, PlannerToolOptions(recall=True))
    assert caught.value.errors()[0]["loc"] == ("keywords", 0)


def test_emoji_id_extracts_trailing_digits() -> None:
    data = _validated(
        "reply",
        {
            "addressed_to_me": "yes",
            "reply_reference": "回应",
            "qq_action": {"kind": "face", "emoji_id": "微笑14"},
        },
        PlannerToolOptions(qq_actions=True),
    )
    assert data["qq_action"]["emoji_id"] == "14"


def test_emoji_id_without_digits_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "reply",
            {
                "addressed_to_me": "yes",
                "reply_reference": "回应",
                "qq_action": {"kind": "face", "emoji_id": "微笑"},
            },
            PlannerToolOptions(qq_actions=True),
        )
    assert caught.value.errors()[0]["loc"] == ("qq_action", "emoji_id")


@pytest.mark.parametrize("raw", ["14.0", "-5", "+14", "12345678901"])
def test_emoji_id_with_ambiguous_number_is_still_rejected(raw: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "reply",
            {
                "addressed_to_me": "yes",
                "reply_reference": "回应",
                "qq_action": {"kind": "face", "emoji_id": raw},
            },
            PlannerToolOptions(qq_actions=True),
        )
    assert caught.value.errors()[0]["loc"] == ("qq_action", "emoji_id")


def test_numeric_emoji_id_becomes_string() -> None:
    data = _validated(
        "reply",
        {
            "addressed_to_me": "yes",
            "reply_reference": "回应",
            "qq_action": {"kind": "face", "emoji_id": 14},
        },
        PlannerToolOptions(qq_actions=True),
    )
    assert data["qq_action"]["emoji_id"] == "14"


def test_nested_qq_action_numbers_are_converted() -> None:
    data = _validated(
        "reply",
        {
            "addressed_to_me": "yes",
            "reply_reference": "回应",
            "qq_action": {
                "kind": "recall",
                "source": "history",
                "history_record_id": "9",
                "image_number": "2",
            },
        },
        PlannerToolOptions(qq_actions=True),
    )
    assert data["qq_action"]["history_record_id"] == 9
    assert data["qq_action"]["image_number"] == 2


def test_nested_resolve_id_numeric_string_is_converted() -> None:
    data = _validated(
        "reply",
        {
            "addressed_to_me": "yes",
            "reply_reference": "回应",
            "resolve": [{"id": "3", "result": "done"}],
        },
        PlannerToolOptions(agenda=True),
    )
    assert data["resolve"][0]["id"] == 3


def test_history_before_id_numeric_string_is_converted() -> None:
    data = _validated(
        "read_platform_history",
        {"before": {"source": "inbox", "id": "12"}},
        PlannerToolOptions(platform_history=True),
    )
    assert data["before"]["id"] == 12


def test_legacy_planning_fields_are_dropped_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        data = _validated(
            "reply",
            {
                "addressed_to_me": "yes",
                "reply_reference": "回应",
                "reply": True,
                "should_reply": True,
                "thought": "不该记录",
                "confidence": 0.8,
            },
        )
    assert data["addressed_to_me"] == "yes"
    assert "reply" in caplog.text and "should_reply" in caplog.text
    assert "thought" in caplog.text and "confidence" in caplog.text
    assert "不该记录" not in caplog.text


@pytest.mark.parametrize("field", ["extra", "person_id", "target"])
def test_other_unknown_top_level_field_is_still_rejected(field: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "reply",
            {"addressed_to_me": "yes", "reply_reference": "回应", field: "不该记录"},
        )
    assert caught.value.errors()[0]["loc"] == (field,)
    assert caught.value.errors()[0]["type"] == "extra_forbidden"


def test_unknown_tool_arguments_are_not_normalized() -> None:
    arguments = {"keywords": "木卫二", "limit": "8", "extra": True}
    assert normalize_tool_arguments("not_a_tool", arguments) == arguments


def _schema_definition(schema: dict[str, Any], property_name: str) -> dict[str, Any]:
    for candidate in schema["properties"][property_name]["anyOf"]:
        if "$ref" in candidate:
            return schema["$defs"][candidate["$ref"].rsplit("/", 1)[-1]]
    raise AssertionError(f"{property_name} 没有模型定义")


def test_tool_schema_describes_accepted_argument_shapes() -> None:
    tools = {
        tool.name: tool for tool in planner_tools(PlannerToolOptions(recall=True, qq_actions=True))
    }
    reply = tools["reply"].arguments.model_json_schema()
    assert "short" in reply["properties"]["length"]["description"]
    emoji_description = _schema_definition(reply, "qq_action")["properties"]["emoji_id"][
        "description"
    ]
    assert "微笑14" not in emoji_description
    keywords = tools["query_memory"].arguments.model_json_schema()["properties"]["keywords"][
        "description"
    ]
    assert "单个字符串" in keywords
