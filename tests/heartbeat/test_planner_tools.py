"""工具规划必须有真实、可校验的发言选择，不采用普通输出。"""

import json
import logging
from unittest.mock import AsyncMock

import pytest

from aureus.heartbeat.monologue import MonologueAction
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_navigation import LobbyAction
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tools import (
    PlannerAction,
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    PlatformAction,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning import EmojiIntent, Plan, ReplyLength, parse_plan, parse_plan_data
from aureus.heartbeat.platform_history import HistoryQuery
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.tool_result_store import PageToolText, ReadToolResult, ToolResultStore
from aureus.organs import OrganRequest, OrganResponse, ToolCall

_REPLY = ToolCall("reply", "reply-1", {"monologue": "我想只补充相关信息"})
_REPORT = {
    "others": [],
    "toward_me": [{"kind": "praise", "intensity": 0.5, "confidence": 1.0}],
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra",
    [
        {"judgment": None},
        {"judgment": _REPORT},
        {"monologue": "敏感词"},
        {"敏感词": "原始内容"},
        {"interest": None},
        {"target_record_id": "17"},
    ],
)
async def test_meme_correction_is_bounded_and_private(
    extra: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    requests: list[OrganRequest] = []
    events: list[PlannerAction] = []
    read = AsyncMock()

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        query = ToolCall("query_meme", str(len(requests)), {"keyword": "敏感词", **extra})
        return OrganResponse("planner", "", tool_calls=(query,))

    result = await dispatch_planner_tools(
        OrganRequest("planner", "当前输入"),
        planner_tools(PlannerToolOptions(query_meme=True, target_record_ids=(17,))),
        call,
        PlannerOperations(retrieve=AsyncMock(), query_meme=read),
        actions=events,
        policy=PlannerExecutionPolicy(
            with_monologue=False, loop_config=PlannerToolLoopConfig(max_error_retries=1)
        ),
    )
    assert result == (None, None)
    read.assert_not_awaited()
    assert len(requests) == 2
    [exchange] = requests[-1].tool_history
    assert "judgment" not in exchange.calls[0].arguments
    assert "修正" in exchange.results[0].content
    assert "敏感词" not in repr(events) + caplog.text + exchange.results[0].content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("reply", _REPLY.arguments),
        ("stop", {}),
        ("wait", {"seconds": 3}),
        ("robot_mark", {"is_robot": True, "reason": "自称机器人"}),
    ],
)
async def test_one_action_carries_private_judgment_in_one_tool_slot(
    name: str, arguments: dict[str, object]
) -> None:
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        decision = ToolCall(name, "one", {**arguments, "judgment": _REPORT})
        return OrganResponse("planner", "", tool_calls=(decision,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("An assessment cannot request another tool")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "message"),
        planner_tools(
            PlannerToolOptions(inbox=True, robot_marks=True, recall=True, conversation_wait=True)
        ),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(
                with_judgment=True, max_rounds=1, max_total_calls=1, max_calls_per_round=1
            )
        ),
    )
    [request] = requests
    assert {tool.name for tool in request.tools if "judgment" in tool.parameters["properties"]} == {
        "reply",
        "stop",
        "wait",
        "robot_mark",
    }
    assert all("judgment" not in tool.parameters.get("required", []) for tool in request.tools)
    assert plan and plan.judgment and plan.judgment.to_metadata() == _REPORT
    assert "judgment" not in plan.to_metadata()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("enabled", "report"),
    [
        (False, _REPORT),
        (True, "invalid"),
        (True, {**_REPORT, "others": [None]}),
        (
            True,
            {
                "others": [],
                "toward_me": [{"kind": "praise", "confidence": 10**400, "intensity": 1}],
            },
        ),
        (True, {**_REPORT, "extra": "x" * 4000}),
    ],
)
async def test_invalid_or_unsolicited_judgment_cannot_retry_or_leak(
    enabled: bool, report: object
) -> None:
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        reply = ToolCall(
            "reply", "one", {**_REPLY.arguments, "judgment": report, "after_reply": "continue"}
        )
        return OrganResponse("planner", "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("An assessment cannot request another tool")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "message"),
        planner_tools(PlannerToolOptions(viewport_enabled=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(with_judgment=enabled)),
        subagent_dispatch=SubagentDispatch(continuation=PlannerContinuation()),
    )
    [request] = requests
    assert ("judgment" in request.tools[0].parameters["properties"]) is enabled
    assert plan and plan.should_reply and plan.judgment is None
    assert plan.continuation is not None
    assert "judgment" not in repr(plan.continuation)


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["wait", "stop"])
async def test_combined_decision_uses_only_reply_judgment(finish: str) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply", "one", {**_REPLY.arguments, "judgment": _REPORT, "after_reply": "continue"}
        )
        args = {"seconds": 3} if finish == "wait" else {}
        last = ToolCall(finish, "two", {**args, "judgment": {"others": [], "toward_me": []}})
        return OrganResponse("planner", "", tool_calls=(reply, last))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("An assessment cannot request another tool")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "message"),
        planner_tools(PlannerToolOptions(conversation_wait=True, viewport_enabled=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(with_judgment=True)),
        subagent_dispatch=SubagentDispatch(continuation=PlannerContinuation()),
    )
    assert plan and plan.should_reply and plan.judgment
    assert plan.judgment.to_metadata() == _REPORT
    assert plan.wait_seconds == 0
    assert plan.continuation and plan.after_reply == "continue"
    assert plan.continuation.used_ids == {"one"}
    assert "judgment" not in repr(plan.continuation)


@pytest.mark.parametrize("subagent", [False, True])
def test_qzone_entry_is_independent_of_subagent(subagent: bool) -> None:
    options = PlannerToolOptions(lobby_qzone=True, subagent=subagent)
    visit = next(
        tool for tool in planner_tools(options, slimming=True) if tool.name == "visit_qzone"
    )
    assert not visit.deferred
    assert visit.handle(visit.arguments.model_validate({})) == LobbyAction("qzone")
    assert all(tool.name != "visit_qzone" for tool in planner_tools())


def test_viewed_page_stays_readable_after_archival_and_normal_results_use_preview() -> None:
    store = ToolResultStore(preview_chars=10)
    content = "long post followed by a new reply"
    page = store.preview("page", PageToolText(content))
    assert page == content
    archived = store.archive("page", page)
    assert "result_id=result-1" in archived and content not in archived
    restored = json.loads(store.read(ReadToolResult("result-1", 10, len(content))))
    assert restored["content"] == content[10:] and restored["next_offset"] is None
    ordinary = json.loads(store.preview("ordinary", content))
    assert ordinary["preview"] == content[:10] and ordinary["result_id"] == "result-2"


@pytest.mark.asyncio
async def test_qzone_pages_reach_planner_in_full_and_allow_explicit_revisit() -> None:
    options = PlannerToolOptions(qzone_only=True, qzone_browse=True)
    pages = [{}, {"page": 2}, {"page": 1, "include_read": True}]
    received: list[dict[str, object]] = []
    thread = "post" * 300 + "new reply"

    async def call(request: OrganRequest) -> OrganResponse:
        assert "qzone_browse_feeds" in {tool.name for tool in request.tools}
        index = len(request.tool_history)
        if index:
            assert request.tool_history[-1].results[0].content == thread
        action = (
            ToolCall("qzone_browse_feeds", f"page-{index}", pages[index])
            if index < len(pages)
            else ToolCall("stop", "exit", {})
        )
        return OrganResponse(request.organ_id, "", tool_calls=(action,))

    async def browse(action: PlatformAction) -> str:
        received.append(action.arguments)
        return PageToolText(thread)

    async def no_memory(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("Qzone browsing should not call chat memory tools")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "Read Qzone"),
        planner_tools(options, slimming=True),
        call,
        PlannerOperations(retrieve=no_memory, platform_call=browse),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(), slimming=PlannerSlimmingConfig()
        ),
    )
    assert plan is not None and not plan.should_reply
    assert received == [
        {"limit": 10, "page": 1, "include_read": False},
        {"limit": 10, "page": 2, "include_read": False},
        {"limit": 10, "page": 1, "include_read": True},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("other_person", [False, True])
async def test_robot_tool_defaults_to_current_sender_and_summarizes_reason(
    other_person: bool, caplog: pytest.LogCaptureFixture
) -> None:
    options = PlannerToolOptions(inbox=True, robot_marks=True)
    assert all(tool.name != "robot_mark" for tool in planner_tools())

    async def call(request: OrganRequest) -> OrganResponse:
        args = {"is_robot": True, "reason": "自称机器人；不应保存的聊天内容"}
        if other_person:
            args["person_id"] = "第三方"
        return OrganResponse(
            request.organ_id, "", tool_calls=(ToolCall("robot_mark", "one", args),)
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("标记不应召回")

    actions: list[PlannerAction] = []
    with caplog.at_level(logging.WARNING):
        plan, _ = await dispatch_planner_tools(
            OrganRequest("planner", "当前消息"),
            planner_tools(options),
            call,
            PlannerOperations(retrieve=retrieve),
            actions=actions,
        )
    assert "不应保存" not in str(actions)
    if other_person:
        # 有语义的未知字段不能被静默忽略，否则可能把当前发送者误标成机器人。
        assert plan is None
        assert actions[-1].status == "rejected"
        assert actions[-1].reason == "工具参数无效：person_id"
        assert "person_id" in caplog.text
        assert "第三方" not in caplog.text
    else:
        assert plan and plan.robot is True and plan.robot_target is None and not plan.should_reply
        assert plan.reason == "对方自称机器人"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ({"platform": " QQ ", "account_id": 12345}, ("QQ", "12345")),
        ({"platform": "matrix", "account_id": " bot.001 "}, ("matrix", "bot.001")),
        ({"platform": "matrix", "account_id": "@bot:example.org"}, ("matrix", "@bot:example.org")),
        ({"platform": "自定义", "account_id": "机器人-甲"}, ("自定义", "机器人-甲")),
        ({"platform": "qq"}, None),
        ({"account_id": "12345"}, None),
        ({"platform": None, "account_id": None}, None),
        ({"platform": " ", "account_id": "12345"}, None),
        ({"platform": "qq", "account_id": True}, None),
        ({"platform": "qq", "account_id": "123 OR 1=1"}, None),
        ({"platform": "qq", "account_id": "SELECT * FROM people"}, None),
        ({"platform": "qq; DROP", "account_id": "123"}, None),
        ({"platform": "qq", "account_id": "../123"}, None),
        ({"platform": "qq", "nickname": "某人"}, None),
    ],
)
async def test_robot_tool_uses_exact_account_or_rejects_invalid_target(
    target: dict[str, object], expected: tuple[str, str] | None
) -> None:
    options = PlannerToolOptions(inbox=True, robot_marks=True)
    tool = next(tool for tool in planner_tools(options) if tool.name == "robot_mark")
    assert "不要按昵称猜测" in tool.description

    async def call(request: OrganRequest) -> OrganResponse:
        args = {"is_robot": False, "reason": "收到身份说明", **target}
        return OrganResponse(
            request.organ_id, "", tool_calls=(ToolCall("robot_mark", "one", args),)
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("标记不应召回")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(options),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    )
    if expected is None:
        assert plan is None
        assert actions[-1].status == "rejected"
    else:
        assert plan and not plan.should_reply and plan.robot is False
        assert plan.robot_target == expected
        assert "robot_target" not in plan.to_metadata()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "calls, invalid",
    [
        ((), False),
        ((_REPLY,), True),
        ((ToolCall("reply", "bad-reason", {"reason": 42}),), False),
        ((ToolCall("reply", "bad-length", {"length": "invalid"}),), False),
        ((ToolCall("stop", "wrong-stop", {"unexpected": True}),), False),
        ((_REPLY, ToolCall("stop", "stop-1", {})), False),
        ((ToolCall("query_memory", "undeclared", {"keywords": ["木卫二"]}),), False),
    ],
)
async def test_missing_or_invalid_tool_cannot_authorize_reply(
    calls: tuple[ToolCall, ...], invalid: bool
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(
            request.organ_id,
            '{"reply":true,"intent":"不要采用普通输出"}',
            metadata={"tool_calls_invalid": invalid},
            tool_calls=calls,
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, str] | None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    assert await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    ) == (None, None)
    assert actions[-1].status == ("rejected" if calls or invalid else "not_run")
    assert all(not action.reference and action.status != "completed" for action in actions)


@pytest.mark.asyncio
async def test_missing_tool_call_retries_with_bounded_structured_feedback() -> None:
    requests: list[OrganRequest] = []
    responses = iter(((), (), (_REPLY,)))

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            request.organ_id, "普通文字不能作为回复许可", tool_calls=next(responses)
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应查询记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_error_retries=2)),
        actions=actions,
    )

    assert plan is not None and plan.should_reply
    assert len(requests) == 3
    assert "不要只输出普通文字" in requests[1].prompt
    assert requests[1].prompt == requests[2].prompt
    assert sum(action.reason == "没有选择工具，正在重试" for action in actions) == 2


@pytest.mark.asyncio
async def test_missing_tool_call_retries_stop_at_configured_budget() -> None:
    requests: list[OrganRequest] = []

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(request.organ_id, "普通文字", tool_calls=())

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应查询记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_error_retries=1)),
        actions=actions,
    )

    assert plan is None
    assert len(requests) == 2
    assert actions[-1].reason == "没有选择工具"
    assert sum(action.reason == "没有选择工具，正在重试" for action in actions) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "available, value, expected_mode",
    [
        (False, True, None),
        (False, "auto", None),
        (True, True, "always"),
        (True, False, "never"),
        (True, None, "auto"),
        (True, "always", "always"),
        (True, "never", "never"),
        (True, "auto", "auto"),
        (True, "701", None),
        (True, 1, None),
    ],
)
async def test_reply_quote_requires_capability_and_valid_mode(
    available: bool,
    value: bool | str | int | None,
    expected_mode: str | None,
) -> None:
    tools = planner_tools(PlannerToolOptions(quote_source=available))
    reply_tool = next(tool for tool in tools if tool.name == "reply")
    properties = reply_tool.arguments.model_json_schema()["properties"]
    assert ("quote_source" in properties) is available
    if available:
        assert properties["quote_source"]["default"] == "auto"
        assert properties["quote_source"]["enum"] == ["auto", "always", "never"]

    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall("reply", "quote-1", {**_REPLY.arguments, "quote_source": value})
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, str] | None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"), tools, call, PlannerOperations(retrieve=retrieve)
    )
    if expected_mode is not None:
        assert plan is not None and plan.quote_mode == expected_mode
        assert plan.quote_source is (expected_mode == "always")
    else:
        assert plan is None


def test_sticker_followup_legacy_selection_and_metadata() -> None:
    data = {"reply": True, "intent": "解释"}
    for selection in (None, False, True, {}, {"before_text": True}):
        plain = parse_plan_data({**data, "select_emoji": selection})
        assert plain and plain.allow_sticker_followup
        assert "allow_sticker_followup" not in plain.to_metadata()
        veto = parse_plan_data({**data, "select_emoji": selection, "allow_sticker_followup": False})
        if selection is None or selection is False:
            assert plain.emoji is None and veto and not veto.allow_sticker_followup
            assert parse_plan(json.dumps(veto.to_metadata())) == veto
        else:
            assert plain.emoji is not None and veto is None


@pytest.mark.parametrize(
    "choice",
    [
        {"reply_mode": "sticker"},
        {"reply_mode": "sticker_duel"},
        {"reply_mode": "repeat"},
        {"select_emoji": {}},
        {"select_emoji": {"emotion": "开心", "before_text": True}},
    ],
)
def test_sticker_followup_veto_rejects_conflicting_actions(choice: dict[str, object]) -> None:
    options = PlannerToolOptions(emoji=True, group_play=True, qq_conversation="group")
    reply = planner_tools(options)[0]
    veto = {**choice, "allow_sticker_followup": False}
    assert reply.handle(reply.arguments.model_validate(veto)) is None
    assert parse_plan_data({"reply": True, "intent": "接话", **veto}) is None
    for data in (choice, {**choice, "allow_sticker_followup": True}):
        plan = reply.handle(reply.arguments.model_validate(data))
        assert isinstance(plan, Plan) and plan.allow_sticker_followup
        assert plan.reply_mode == choice.get("reply_mode", "text")
        if "select_emoji" in choice:
            assert plan.emoji == (
                EmojiIntent("开心", True) if choice["select_emoji"] else EmojiIntent()
            )
        assert "allow_sticker_followup" not in plan.to_metadata()


@pytest.mark.asyncio
async def test_invalid_non_interest_argument_still_rejects_whole_call() -> None:
    """兴趣以外的字段不合格时整条拒绝，不因为丢弃兴趣而放行（D103、D115）。"""

    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply",
            "bad-length",
            {
                "length": "invalid",
                "monologue": "我想回应",
                "interest": {"action": "add", "text": "天文", "reason": "想看看"},
            },
        )
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, str] | None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    assert await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(interests=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    ) == (None, None)
    assert actions[-1].status == "rejected"
    assert actions[-1].reason == "工具参数无效：length"


@pytest.mark.asyncio
async def test_explicit_reply_needs_no_arguments() -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, "", tool_calls=(ToolCall("reply", "empty", {}),))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail("回复无需查询记忆")

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
    )
    assert plan is not None and plan.should_reply
    assert plan.monologue == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", [_REPLY, ToolCall("stop", "stop-1", {})])
async def test_only_explicit_terminal_choice_after_real_tool_result(finish: ToolCall) -> None:
    requests: list[OrganRequest] = []
    query = ToolCall("query_memory", "query-1", {"keywords": ["木卫二"]})

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse(
            request.organ_id, "", tool_calls=(finish if request.tool_history else query,)
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, tuple[str, ...]]:
        assert words == ("木卫二",) and limit is None
        return "限量内部记忆", words

    actions: list[PlannerAction] = []
    plan, recalled = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    )
    first, second = requests
    assert first.prompt == second.prompt
    [exchange] = second.tool_history
    assert exchange.calls == (query,)
    assert exchange.results[0].call_id == query.call_id
    assert exchange.results[0].content == "限量内部记忆"
    assert recalled == (("木卫二",),)
    assert plan is not None and plan.should_reply is (finish.name == "reply")
    assert [(action.action, action.status) for action in actions] == [
        ("query_memory", "requested"),
        ("query_memory", "completed"),
        (finish.name, "requested"),
        (finish.name, "completed"),
    ]
    assert plan.monologue == ("我想只补充相关信息" if finish.name == "reply" else "")
    assert "限量内部记忆" not in str(actions)
    assert "木卫二" not in str(actions)


@pytest.mark.asyncio
@pytest.mark.parametrize("summarize_reply", [False, True], ids=["after_history", "default"])
async def test_successful_reply_plan_always_keeps_private_monologue(summarize_reply: bool) -> None:
    monologue = "我想接着刚才的话题回应木卫二"

    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply",
            "reply-reference",
            {"monologue": monologue},
        )
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(summarize_reply=summarize_reply),
        actions=actions,
    )
    assert plan is not None and plan.should_reply
    assert actions[-1].status == "completed"
    assert plan.monologue == monologue
    assert monologue not in str(actions[-1].to_metadata())
    if not summarize_reply:
        assert actions[-1].reason == "已选择回复"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("options", "terminal"),
    [
        (PlannerToolOptions(), ToolCall("stop", "stop-reference", {})),
        (
            PlannerToolOptions(chat_rechecks=True),
            ToolCall("wait", "wait-reference", {"seconds": 5}),
        ),
    ],
    ids=["stop", "wait"],
)
async def test_non_reply_terminal_action_keeps_reference_empty(
    options: PlannerToolOptions, terminal: ToolCall
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, "", tool_calls=(terminal,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(options),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    )
    assert plan is not None and not plan.should_reply
    assert actions[-1].status == "completed"
    assert actions[-1].reference == ""
    assert "reference" not in actions[-1].to_metadata()


@pytest.mark.asyncio
async def test_common_model_argument_shapes_are_normalized_before_validation() -> None:
    options = PlannerToolOptions(
        chat_rechecks=True,
        qq_conversation="group",
        target_record_ids=(7,),
    )

    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply",
            "normalized",
            {
                "addressed_to_me": True,
                "monologue": "我想回应这条消息",
                "intent": "",
                "length": "medium",
                "followup_seconds": "8",
                "target_record_id": "7",
                "mention_user_id": 2100,
                "reply": True,
            },
        )
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(options),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    )
    assert plan is not None
    assert "addressed_to_me" not in plan.to_metadata()
    assert plan.length is ReplyLength.MEDIUM
    assert plan.followup_seconds == 8
    assert plan.target_record_id == 7
    assert plan.mention_user_id == "2100"
    assert actions[-1].status == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("arguments", "field"),
    [
        ({"length": "invalid", "monologue": "我想回应"}, "length"),
        (
            {"monologue": "我想回应", "target": "第三方"},
            "target",
        ),
        (
            {"monologue": "我想回应", "person_id": "第三方"},
            "person_id",
        ),
    ],
)
async def test_invalid_reply_arguments_report_specific_field(
    arguments: dict[str, object], field: str
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(
            request.organ_id, "", tool_calls=(ToolCall("reply", "invalid", arguments),)
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    assert await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    ) == (None, None)
    assert actions[-1].status == "rejected"
    assert actions[-1].reason == f"工具参数无效：{field}"


@pytest.mark.asyncio
async def test_query_memory_accepts_single_string_keywords() -> None:
    responses = iter(
        (
            (ToolCall("query_memory", "query", {"keywords": "木卫二"}),),
            (_REPLY,),
        )
    )
    retrieved: list[tuple[tuple[str, ...], int | None]] = []

    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(request.organ_id, "", tool_calls=next(responses))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, tuple[str, ...]]:
        retrieved.append((words, limit))
        return "合成结果", words

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(2, 1, 2, 2)),
    )
    assert retrieved == [(("木卫二",), None)]
    assert plan is not None and plan.should_reply


@pytest.mark.asyncio
async def test_one_character_keyword_reports_index_and_rejects_call() -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        return OrganResponse(
            request.organ_id,
            "",
            tool_calls=(ToolCall("query_memory", "short", {"keywords": "梗"}),),
        )

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    assert await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(recall=True)),
        call,
        PlannerOperations(retrieve=retrieve),
        actions=actions,
    ) == (None, None)
    assert actions[-1].status == "rejected"
    assert actions[-1].reason == "工具参数无效：keywords.0"


@pytest.mark.asyncio
async def test_rejected_unknown_argument_logs_name_without_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply",
            "extra",
            {
                "monologue": "我想回应",
                "person_id": "不该记录",
            },
        )
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    actions: list[PlannerAction] = []
    with caplog.at_level(logging.WARNING):
        assert await dispatch_planner_tools(
            OrganRequest("planner", "当前消息"),
            planner_tools(),
            call,
            PlannerOperations(retrieve=retrieve),
            actions=actions,
        ) == (None, None)
    assert actions[-1].reason == "工具参数无效：person_id"
    assert "person_id" in caplog.text
    assert "不该记录" not in caplog.text


@pytest.mark.asyncio
async def test_validation_log_does_not_include_chat_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def call(request: OrganRequest) -> OrganResponse:
        reply = ToolCall(
            "reply",
            "bad-length",
            {"length": "invalid", "monologue": "聊天正文"},
        )
        return OrganResponse(request.organ_id, "", tool_calls=(reply,))

    async def retrieve(words: tuple[str, ...], limit: int | None) -> None:
        pytest.fail(f"不应读取记忆：{words}，limit={limit}")

    with caplog.at_level(logging.WARNING):
        assert await dispatch_planner_tools(
            OrganRequest("planner", "当前消息"),
            planner_tools(),
            call,
            PlannerOperations(retrieve=retrieve),
        ) == (None, None)
    assert "length" in caplog.text
    assert "聊天正文" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("revoke_before_execution", [True, False])
async def test_qq_native_aborts_round_when_scope_revoked(revoke_before_execution: bool) -> None:
    authorized = True
    calls: list[str] = []

    async def call(request: OrganRequest) -> OrganResponse:
        calls.append("plan")
        return OrganResponse(
            request.organ_id,
            "",
            tool_calls=(
                ToolCall("qq_send_face", "face", {"face_id": 14, "monologue": "我想发个笑脸"}),
            ),
        )

    async def record(action: MonologueAction, text: str) -> int:
        nonlocal authorized
        assert (action, text) == ("tool", "我想发个笑脸")
        calls.append("monologue")
        if revoke_before_execution:
            authorized = False
        return 1

    async def native(_request: QQNativeRequest) -> QQNativeResult:
        nonlocal authorized
        calls.append("native")
        authorized = False
        return QQNativeResult("completed", "平台回执不可进入下轮")

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("本轮不应查询记忆")

    actions: list[PlannerAction] = []
    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(qq_conversation="private")),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        actions=actions,
        still_authorized=lambda: authorized,
        record_monologue=record,
        subagent_dispatch=SubagentDispatch(native=native),
    )
    assert plan is None
    assert calls == (
        ["plan", "monologue"] if revoke_before_execution else ["plan", "monologue", "native"]
    )
    assert actions[-1].action == "qq_send_face"
    assert actions[-1].status == "rejected"
    assert "会话已被抢占" in actions[-1].reason


@pytest.mark.asyncio
async def test_platform_history_and_its_pages_stay_in_the_tool_exchange() -> None:
    text = "已读原文" * 400
    calls = iter(
        (
            ToolCall("tool_search", "find", {"query": "旧消息"}),
            ToolCall("read_platform_history", "history", {"limit": 5}),
            ToolCall("read_tool_result", "page", {"result_id": "result-1", "offset": 1000}),
            ToolCall("stop", "done", {}),
        )
    )
    recorded: dict[str, str] = {}

    async def planner(request: OrganRequest) -> OrganResponse:
        call = next(calls)
        if call.name == "stop":
            assert json.loads(request.tool_history[-1].results[0].content)["content"] == text[1000:]
        return OrganResponse("planner", "", tool_calls=(call,))

    async def read_history(_query: HistoryQuery) -> str:
        return text

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("Unexpected memory query")

    async def record_activity(name: str, status: str, summary: str, projection: str) -> None:
        assert status == "completed"
        recorded[name] = summary

    await dispatch_planner_tools(
        OrganRequest("planner", "查询历史"),
        planner_tools(PlannerToolOptions(platform_history=True), slimming=True),
        planner,
        PlannerOperations(retrieve=retrieve, read_history=read_history),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(), slimming=PlannerSlimmingConfig()
        ),
        subagent_dispatch=SubagentDispatch(record_activity=record_activity),
    )
    assert "limit=5" in recorded["read_platform_history"]
    assert "offset=1000" in recorded["read_tool_result"]
    for name in ("read_platform_history", "read_tool_result"):
        assert "成功：已查询，结果已交给规划器" in recorded[name]
        assert "已读原文" not in recorded[name]


@pytest.mark.asyncio
async def test_record_activity_logs_arguments_and_untruncated_result() -> None:
    long_detail = "检索结果内容" * 100
    recorded: list[tuple[str, str, str]] = []
    sent = False

    async def call(_request: OrganRequest) -> OrganResponse:
        nonlocal sent
        if not sent:
            sent = True
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall(
                        "qq_send_face",
                        "c1",
                        {"face_id": 14, "monologue": "发个表情缓和一下"},
                    ),
                ),
            )
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "c2", {}),))

    async def native(_req: QQNativeRequest) -> QQNativeResult:
        return QQNativeResult("completed", f"第一行\n{long_detail}")

    async def retrieve(_words: tuple[str, ...], _limit: int | None) -> None:
        return None

    async def record_activity(tool_name: str, status: str, summary: str, projection: str) -> None:
        if tool_name == "qq_send_face":
            assert projection == f"qq_send_face(face_id=14) -> 成功：第一行 {long_detail}"
        recorded.append((tool_name, status, summary))

    await dispatch_planner_tools(
        OrganRequest("planner", "当前消息"),
        planner_tools(PlannerToolOptions(qq_conversation="group")),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig()),
        subagent_dispatch=SubagentDispatch(native=native, record_activity=record_activity),
    )
    assert len(recorded) == 2
    first_name, first_status, first_summary = recorded[0]
    assert first_name == "qq_send_face"
    assert first_status == "completed"
    assert "face_id=14" in first_summary
    assert "monologue=" not in first_summary
    assert f"成功：第一行 {long_detail}" in first_summary
    assert "\n" not in first_summary
    assert recorded[1][0] == "stop"
    assert recorded[1][1] == "completed"
