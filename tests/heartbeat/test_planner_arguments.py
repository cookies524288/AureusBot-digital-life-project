"""Planner 工具参数的显式归一化（D180）。"""

import logging
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError

from aureus.heartbeat.meme_lookup import MemeQuery
from aureus.heartbeat.planner_arguments import (
    format_semantic_feedback,
    format_validation_feedback,
    normalize_tool_arguments,
)
from aureus.heartbeat.planner_tool_catalog import _validate_tool_arguments
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.heartbeat.planning import Plan, parse_plan_data


def test_query_meme_strict_schema_and_guidance() -> None:
    def direct(*handles: int):
        options = PlannerToolOptions(
            query_meme=True,
            subagent=True,
            target_record_ids=handles,
            default_reply_target=handles[-1],
        )
        return next(
            tool for tool in planner_tools(options, slimming=True) if tool.name == "query_meme"
        )

    single, mixed = direct(-7), direct(17, -23)
    assert not single.deferred and single.category == "memory"
    definition = single.definition(with_judgment=True, with_monologue=False)
    assert definition == mixed.definition(with_monologue=False)
    assert "数字也可能只是数字" in definition.description
    assert "已经懂的不用查" in definition.description
    fields = definition.parameters["properties"]
    assert set(fields) == {"keyword", "target_record_id"}
    assert definition.parameters["required"] == ["keyword"]
    assert not {"enum", "default"} & fields["target_record_id"].keys()
    assert "多条候选时必填" in fields["target_record_id"]["description"]
    assert "monologue" in single.definition().parameters["properties"]
    for term in ("字", "0" * 200, "0083", "Ａb  c", "【输入】<tag>"):
        args = single.arguments.model_validate({"keyword": "  " + term + "  "})
        assert single.handle(args) == MemeQuery(term, -7)
        assert mixed.handle(args) is None
    for target in (None, 0, 4, -23, 17):
        args = mixed.arguments.model_validate({"keyword": "83", "target_record_id": target})
        assert mixed.handle(args) == (MemeQuery("83", target) if target in (-23, 17) else None)
        if target is None:
            assert single.handle(args) == MemeQuery("83", -7)
    invalid = [
        *(
            {"keyword": x}
            for x in ("", " ", "x" * 201, "词\n", "a\rb", "x\u0085", "\t词", 83, True, [], None)
        ),
        *({"target_record_id": x} for x in ("17", False, 17.0, [])),
        *(
            {field: None}
            for field in ("interest", "operation", "judgment", "reply", "reason", "text", "other")
        ),
    ]
    for overrides in invalid:
        data = {"keyword": "83", **overrides}
        assert normalize_tool_arguments("query_meme", data) == data
        assert _validate_tool_arguments(mixed, data)[1] is not None
    for raw in ([], None, {}, 83):
        assert _validate_tool_arguments(single, raw)[1] is not None


def _validated(
    name: str,
    arguments: dict[str, Any],
    options: PlannerToolOptions | None = None,
    *,
    slimming: bool = False,
) -> dict[str, Any]:
    tool = next(
        tool
        for tool in planner_tools(options or PlannerToolOptions(), slimming=slimming)
        if tool.name == name
    )
    normalized = normalize_tool_arguments(name, arguments)
    return tool.arguments.model_validate(normalized).model_dump()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("short", "短"), ("MEDIUM", "中"), (" Long ", "长"), ("中", "中")],
)
def test_length_accepts_chinese_and_english(raw: str, expected: str) -> None:
    data = _validated("reply", {"monologue": "我想回应", "length": raw})
    assert data["length"] == expected


def test_length_synonym_is_still_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("reply", {"monologue": "我想回应", "length": "中等"})
    assert caught.value.errors()[0]["loc"] == ("length",)


@pytest.mark.parametrize("value", ["yes", "否", True, "maybe"])
def test_reply_ignores_legacy_addressee_judgment(value: object) -> None:
    data = _validated("reply", {"addressed_to_me": value, "monologue": "我想回应"})
    assert "addressed_to_me" not in data
    assert data["monologue"] == "我想回应"


def test_other_tools_reject_legacy_reply_judgment() -> None:
    with pytest.raises(ValidationError) as caught:
        _validated("stop", {"addressed_to_me": "yes"})
    assert caught.value.errors()[0]["loc"] == ("addressed_to_me",)
    assert caught.value.errors()[0]["type"] == "extra_forbidden"


def test_blank_optional_fields_are_dropped() -> None:
    data = _validated(
        "reply",
        {
            "monologue": "我想回应",
            "intent": "  ",
            "reason": "",
            "length": "",
        },
    )
    assert data["intent"] is None
    assert data["reason"] is None
    assert data["length"] is None


@pytest.mark.parametrize(
    "arguments",
    [
        {"monologue": "等候回复。"},
        {"monologue": "我" * 200},
        {"monologue": ""},
        {"monologue": None},
        {},
    ],
)
def test_monologue_content_and_presence_are_not_restricted(arguments) -> None:
    data = _validated("reply", arguments)
    assert data["monologue"] == arguments.get("monologue")


def test_reply_schema_monologue_is_unconstrained() -> None:
    reply = next(tool for tool in planner_tools() if tool.name == "reply")
    schema = reply.definition().parameters
    assert schema["required"] == ["monologue"]
    assert "addressed_to_me" not in schema["properties"]
    monologue = schema["properties"]["monologue"]
    assert monologue["type"] == "string"
    assert "minLength" not in monologue
    assert "maxLength" not in monologue


def test_reply_sticker_followup_contract() -> None:
    name = "allow_sticker_followup"
    options = PlannerToolOptions(qq_conversation="group", group_play=True, emoji=True)
    tools = planner_tools(options)
    schema = tools[0].definition().parameters
    field = schema["properties"][name]
    assert field["type"] == "boolean" and field["default"] is True
    assert "false" in field["description"] and schema["required"] == ["monologue"]
    assert all(name not in tool.definition().parameters["properties"] for tool in tools[1:])
    targeted = planner_tools(replace(options, target_record_ids=(1, 3)), slimming=True)[0]
    assert targeted.definition(with_monologue=False).parameters["properties"][name] == field
    disabled = replace(options, emoji=False)
    assert name not in planner_tools(disabled)[0].definition().parameters["properties"]
    with pytest.raises(ValidationError):
        _validated("reply", {name: False}, disabled)
    for value in (True, False):
        with pytest.raises(ValidationError):
            _validated("reply", {"select_emoji": value}, options)


@pytest.mark.parametrize("value", [None, 0, 1, "false", "true", [], {}])
def test_sticker_followup_accepts_only_json_booleans(value: object) -> None:
    data = {"allow_sticker_followup": value}
    with pytest.raises(ValidationError) as caught:
        _validated("reply", data, PlannerToolOptions(emoji=True))
    assert caught.value.errors()[0]["loc"] == ("allow_sticker_followup",)
    assert parse_plan_data({"reply": True, "intent": "收到", **data}) is None


def test_catalog_split_preserves_dynamic_tool_contracts() -> None:
    options = PlannerToolOptions(
        agenda=True,
        interests=True,
        expressions=True,
        emoji=True,
        recall=True,
        platform_history=True,
        chat_operations=("groups", "meme"),
        qq_conversation="private",
    )
    offers = ("topic", "finding")
    private = planner_tools(options, slimming=True, lobby_motives=offers)
    assert [tool.name for tool in private] == [
        "reply",
        "stop",
        "chat_lookup",
        "query_memory",
        "read_merged_forward",
        "read_platform_history",
        "qq_poke",
        "qq_recall",
        "qq_send_face",
        "qq_send_asset",
        "qq_resend_image",
        "tool_search",
        "read_tool_result",
    ]
    assert [tool.name for tool in private if tool.deferred] == [
        "chat_lookup",
        "read_platform_history",
    ]
    reply, _, lookup, *_ = private
    schema = reply.definition(with_monologue=False).parameters
    assert schema["required"] == ["monologue"]
    assert schema["properties"]["motive"]["enum"] == ["finding", "topic"]
    assert set(schema["$defs"]) == {"_Commit", "_Resolution", "_Interest", "_Expression", "_Emoji"}
    with pytest.raises(ValidationError):
        reply.arguments.model_validate({"motive": "reflection"})
    operation = lookup.definition(with_monologue=False).parameters["properties"]
    assert "monologue" not in operation
    assert operation["operation"]["enum"] == ["groups", "meme"]
    assert lookup.handle(lookup.arguments.model_validate({"operation": "groups"})) is not None
    assert lookup.handle(lookup.arguments.model_validate({"operation": "reminders"})) is None

    group = replace(options, qq_conversation="group", target_record_ids=(77, -88))
    targeted = planner_tools(group, lobby_motives=offers)[0]
    fields = targeted.definition().parameters["properties"]
    assert "motive" not in fields and "mention_target" in fields
    assert "enum" not in fields["target_record_id"]
    for target in (77, -88):
        plan = targeted.handle(targeted.arguments.model_validate({"target_record_id": target}))
        assert isinstance(plan, Plan) and plan.target_record_id == target
    assert targeted.handle(targeted.arguments.model_validate({"target_record_id": 88})) is None
    with pytest.raises(ValidationError):
        targeted.arguments.model_validate({"target_record_id": 77, "motive": "topic"})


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


@pytest.mark.parametrize("raw", ["微笑14", "14", 14])
def test_emoji_id_is_normalized_for_group_reaction(raw: Any) -> None:
    data = _validated(
        "qq_react",
        {"target_record_id": "-9", "emoji_id": raw},
        PlannerToolOptions(qq_conversation="group"),
    )
    assert data["target_record_id"] == -9
    assert data["emoji_id"] == "14"


@pytest.mark.parametrize("raw", ["微笑", "14.0", "-5", "+14", "12345678901"])
def test_emoji_id_with_ambiguous_number_is_still_rejected(raw: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "qq_react",
            {"target_record_id": 9, "emoji_id": raw},
            PlannerToolOptions(qq_conversation="group"),
        )
    assert caught.value.errors()[0]["loc"] == ("emoji_id",)


def test_native_action_numbers_are_converted() -> None:
    data = _validated(
        "qq_resend_image",
        {"target_record_id": "9", "image_number": "2"},
        PlannerToolOptions(qq_conversation="private"),
    )
    assert data["target_record_id"] == 9
    assert data["image_number"] == 2


def test_nested_resolve_id_numeric_string_is_converted() -> None:
    data = _validated(
        "reply",
        {
            "monologue": "我想回应",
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
                "monologue": "我想回应",
                "reply": True,
                "should_reply": True,
                "thought": "不该记录",
                "confidence": 0.8,
            },
        )
    assert data["monologue"] == "我想回应"
    assert "reply" in caplog.text and "should_reply" in caplog.text
    assert "thought" in caplog.text and "confidence" in caplog.text
    assert "不该记录" not in caplog.text


@pytest.mark.parametrize("field", ["extra", "person_id", "target"])
def test_other_unknown_top_level_field_is_still_rejected(field: str) -> None:
    with pytest.raises(ValidationError) as caught:
        _validated(
            "reply",
            {"monologue": "我想回应", field: "不该记录"},
        )
    assert caught.value.errors()[0]["loc"] == (field,)
    assert caught.value.errors()[0]["type"] == "extra_forbidden"


def test_unknown_tool_arguments_are_not_normalized() -> None:
    arguments = {"keywords": "木卫二", "limit": "8", "extra": True}
    assert normalize_tool_arguments("not_a_tool", arguments) == arguments


def test_tool_schema_describes_accepted_argument_shapes() -> None:
    options = PlannerToolOptions(recall=True, qq_conversation="group")
    tools = {tool.name: tool for tool in planner_tools(options)}
    reply = tools["reply"].arguments.model_json_schema()
    assert "short" in reply["properties"]["length"]["description"]
    assert "mention_target" in reply["properties"]
    assert "qq_action" not in reply["properties"]
    keywords = tools["query_memory"].arguments.model_json_schema()["properties"]["keywords"][
        "description"
    ]
    assert "单个字符串" in keywords


def test_memory_and_assistant_tools_are_classified_as_memory() -> None:
    memory_tools = planner_tools(PlannerToolOptions(recall=True), slimming=True)
    memory_categories = {tool.name: tool.category for tool in memory_tools}
    assert memory_categories["query_memory"] == "memory"
    assert memory_categories["tool_search"] == "memory"
    assert memory_categories["read_tool_result"] == "memory"

    subagent_tools = planner_tools(PlannerToolOptions(subagent=True, subagent_async=True))
    subagent_categories = {tool.name: tool.category for tool in subagent_tools}
    assert subagent_categories["subagent"] == "memory"
    assert subagent_categories["subagent_status"] == "memory"
    assert subagent_categories["subagent_cancel"] == "memory"


def test_slimming_and_session_note_tools_normalize_ints_and_legacy_fields() -> None:
    search_data = _validated(
        "tool_search",
        {"query": "空间", "limit": "5", "monologue": "我查一下工具", "thought": "忽略"},
        slimming=True,
    )
    assert search_data["limit"] == 5

    read_data = _validated(
        "read_tool_result",
        {
            "result_id": "res-1",
            "offset": "10",
            "limit": "200",
            "monologue": "我读后续结果",
            "analysis": "忽略",
        },
        slimming=True,
    )
    assert (read_data["offset"], read_data["limit"]) == (10, 200)

    note_data = _validated(
        "manage_session_notes",
        {
            "action": "add",
            "content": "记得提醒",
            "note_id": " ",
            "reason": "用户明确交代",
            "evidence_ref": 123,
            "monologue": "我记一下",
            "confidence": 0.9,
        },
        PlannerToolOptions(session_notes=True),
    )
    assert note_data["note_id"] is None
    assert note_data["evidence_ref"] == "m123"

    note_update = _validated(
        "manage_session_notes",
        {
            "action": "update",
            "note_id": "7",
            "content": "更新提醒",
            "reason": "补充说明",
            "evidence_ref": "456",
            "monologue": "我改一下笔记",
        },
        PlannerToolOptions(session_notes=True),
    )
    assert note_update["note_id"] == 7
    assert note_update["evidence_ref"] == "m456"


def test_qq_and_qzone_tools_normalize_ids_booleans_and_ints() -> None:
    like_data = _validated(
        "qq_send_like",
        {"user_id": 123456, "times": "3", "monologue": "我点个赞", "thought": "忽略"},
        PlannerToolOptions(qq_conversation="private", qq_profile_like=True),
    )
    assert like_data["user_id"] == "123456"
    assert like_data["times"] == 3

    like_str = _validated(
        "qq_send_like",
        {"user_id": " 654321 ", "times": 1, "monologue": "我再点个赞"},
        PlannerToolOptions(qq_conversation="private", qq_profile_like=True),
    )
    assert like_str["user_id"] == "654321"

    browse_data = _validated(
        "qzone_browse_feeds",
        {
            "limit": "12",
            "page": "2",
            "include_read": " TRUE ",
            "monologue": "我看看动态",
            "reply": False,
        },
        PlannerToolOptions(qzone_browse=True),
    )
    assert browse_data["limit"] == 12
    assert browse_data["page"] == 2
    assert browse_data["include_read"] is True

    qzone_like = _validated(
        "qzone_like",
        {"feed_id": 9988, "unlike": " TRUE ", "monologue": "我取消点赞", "thought": "忽略"},
        PlannerToolOptions(qzone_like=True),
    )
    assert qzone_like["feed_id"] == "9988"
    assert qzone_like["unlike"] is True

    qzone_post = _validated(
        "qzone_post",
        {"source_id": "7", "intent": "分享今天的收获", "monologue": "我发条说说", "reason": "忽略"},
        PlannerToolOptions(qzone_only=True, qzone_post=True),
    )
    assert qzone_post["source_id"] == 7

    qzone_comment = _validated(
        "qzone_comment",
        {"feed_id": 7766, "intent": "表示赞同"},
        PlannerToolOptions(qzone_only=True, qzone_comment=True),
    )
    assert qzone_comment["feed_id"] == "7766" and "message_id" not in qzone_comment

    qzone_reply = _validated(
        "qzone_reply",
        {
            "feed_id": 7766,
            "message_id": 0,
            "intent": "表示赞同",
            "monologue": "我评一句",
            "thought": "忽略",
        },
        PlannerToolOptions(qzone_only=True, qzone_comment=True),
    )
    assert qzone_reply["feed_id"] == "7766"
    assert qzone_reply["message_id"] == "0"

    qzone_delete = _validated(
        "qzone_delete_post",
        {"feed_id": 5544, "monologue": "我删掉说说", "thought": "忽略"},
        PlannerToolOptions(qzone_only=True, qzone_delete=True),
    )
    assert qzone_delete["feed_id"] == "5544"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("qzone_browse_feeds", {"page": 0}),
        ("qzone_browse_feeds", {"include_read": "maybe"}),
        ("qzone_post", {"source_id": 1, "content": "direct"}),
        ("qzone_comment", {"feed_id": "post", "intent": "agree", "content": "direct"}),
        ("qzone_comment", {"feed_id": "post", "intent": "agree", "message_id": ""}),
        ("qzone_comment", {"feed_id": "post", "intent": "agree", "message_id": "target"}),
        ("qzone_comment", {"feed_id": "post", "intent": "agree", "reply": "target"}),
        ("qzone_comment", {"feed_id": "post", "intent": "agree", "should_reply": True}),
        ("qzone_reply", {"feed_id": "post", "intent": "agree"}),
        ("qzone_reply", {"feed_id": "post", "intent": "agree", "message_id": None}),
        ("qzone_reply", {"feed_id": "post", "intent": "agree", "message_id": " "}),
        ("qzone_reply", {"feed_id": "post", "intent": "agree", "comment_id": "target"}),
        ("qzone_reply", {"feed_id": "post", "message_id": "target", "content": "direct"}),
    ],
)
def test_qzone_rejects_invalid_pages_and_direct_public_text(
    tool: str, arguments: dict[str, Any]
) -> None:
    options = PlannerToolOptions(
        qzone_only=True, qzone_browse=True, qzone_post=True, qzone_comment=True
    )
    with pytest.raises(ValidationError):
        _validated(tool, arguments, options)


def test_reply_and_lookup_normalize_prefix_and_blank_optionals() -> None:
    reply_data = _validated(
        "reply",
        {
            "monologue": "我想回应",
            "target_record_id": "M123",
            "reply_reference": "   ",
        },
        PlannerToolOptions(target_record_ids=(123,)),
    )
    assert reply_data["target_record_id"] == 123
    assert reply_data["reply_reference"] is None

    chat_data = _validated(
        "chat_lookup",
        {"operation": "groups", "target_kind": "", "monologue": "我查群名单"},
        PlannerToolOptions(chat_operations=("groups",)),
    )
    assert chat_data["target_kind"] is None

    history_data = _validated(
        "read_platform_history",
        {"keyword": "  ", "limit": "5", "monologue": "我翻翻旧消息"},
        PlannerToolOptions(platform_history=True),
    )
    assert history_data["keyword"] is None
    assert history_data["limit"] == 5


def test_robot_mark_still_rejects_one_sided_blank_target() -> None:
    with pytest.raises(ValidationError):
        _validated(
            "robot_mark",
            {
                "is_robot": True,
                "reason": "测试单边空白",
                "platform": " ",
                "account_id": "12345",
                "monologue": "我标记一下",
            },
            PlannerToolOptions(robot_marks=True),
        )


def test_validation_and_semantic_feedback_never_leak_raw_input() -> None:
    secret_input = "私密聊天原文_绝不能泄露_999"
    with pytest.raises(ValidationError) as caught:
        _validated(
            "reply",
            {
                "monologue": secret_input,
                "extra_bad": secret_input,
            },
        )
    feedback = format_validation_feedback("reply", caught.value)
    deferred_feedback = format_validation_feedback("reply", caught.value, deferred_hidden=True)
    semantic_feedback = format_semantic_feedback("reply")
    assert secret_input not in feedback
    assert secret_input not in deferred_feedback
    assert "请先调用 tool_search" in deferred_feedback
    assert secret_input not in semantic_feedback
