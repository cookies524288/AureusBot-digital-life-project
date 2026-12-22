"""D454 covers late assembly, navigation, independent child loops and bounded paging."""

import json
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.attention.focus_memory import FocusContext
from aureus.common import HeartbeatConfig, ManualClock
from aureus.common.prompt_text import join_prompt
from aureus.heartbeat import Heartbeat, MessageComponent, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _RoundRecall
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.packed_recall import PlannerMaterial
from aureus.heartbeat.perception import MessageRoute
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.heartbeat.planner_continuation import PlannerContinuation
from aureus.heartbeat.planner_focus import compact_focus
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tool_catalog import navigation_tools
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    SubagentRequest,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.subagent import SubagentConfig, SubagentRunner
from aureus.heartbeat.tool_result_store import HistoryToolText, ToolResultStore
from aureus.memory.language_matching import LanguageEntry, format_language
from aureus.organs import (
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolCall,
    ToolExchange,
    ToolResult,
)
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import TimelineDatabase, VisibilityScope
from tests.heartbeat.test_inbox_attention import Organs
from tests.heartbeat.test_main_loop import make_identity
from tests.planner_fixtures import plan_response

_NOW = datetime(2026, 12, 20, 10, tzinfo=UTC)


@pytest.mark.parametrize("shortfall", [0, 1])
@pytest.mark.parametrize("hard", [False, True])
def test_current_jargon_needs_room_for_the_whole_block(shortfall: int, hard: bool) -> None:
    entries = [
        LanguageEntry("GG", "抵达终点", "", 1, (1,), frozenset(), entry_key="first"),
        LanguageEntry("GG", "等候开局", "", 1, (2,), frozenset(), entry_key="second"),
    ]
    jargon = format_language(entries, jargon=True)
    material = PlannerMaterial(_RoundRecall(jargon=entries), "", (), jargon, "")
    rows: list[dict[str, object]] = [{"record_id": 7, "content": "保护原文"}]
    focus = FocusContext("精选消息", rows, summary="滚动摘要", retain=1)
    recent = "候选记录 8 gg 来聊跑步"
    screen = "旧消息" * 100 + recent
    request = OrganRequest("planner", join_prompt([focus, jargon, screen]))
    expected = replace(request, prompt=join_prompt([compact_focus(focus, 0), jargon, recent]))
    exact = PlannerBudget().estimate(expected)
    budget = PlannerBudget(
        target=exact if hard else exact - shortfall,
        limit=exact - shortfall if hard else None,
        background=(focus,),
        current_jargon=jargon,
        screen=screen,
        compact_screen=lambda: recent,
    )
    result = budget.fit(request, None)
    assert budget.estimate(result) <= exact - shortfall
    assert "滚动摘要" in result.prompt and "保护原文" in result.prompt and recent in result.prompt
    packed = material.select(result.prompt, _RoundRecall())
    if shortfall:
        assert "GG：" not in result.prompt and not packed.checked.jargon
    else:
        assert result.prompt == expected.prompt
        assert packed.checked.jargon == entries


@pytest.mark.parametrize("limit", [5, 35, 120])
def test_curated_rows_and_omission_marker_respect_the_hard_limit(limit: int) -> None:
    rows: list[dict[str, object]] = [
        {"record_id": 1, "content": "较早的约定"},
        {"record_id": 2, "content": "新" * 1000},
    ]
    focus = FocusContext(json.dumps({"精选消息": rows}, ensure_ascii=False), rows)
    budget = PlannerBudget(2000, limit, background=(focus,))
    request = OrganRequest("planner", join_prompt([focus, "问题"]))
    result = budget.fit(request, None)
    assert budget.estimate(result) <= limit and "问题" in result.prompt
    if limit == 5:
        assert "精选消息" not in result.prompt
    else:
        payload, _ = json.JSONDecoder().raw_decode(result.prompt)
        assert payload["精选消息"] == (rows[:1] if limit == 120 else [])
        assert payload["略去精选消息数"] == (1 if limit == 120 else 2)
    repeated = replace(request, prompt=join_prompt([focus, focus, "问题"]))
    packed = budget.fit(repeated, None)
    assert budget.estimate(packed) <= limit and packed.prompt.strip() == "问题"


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [None, 12000])
async def test_viewport_preserves_targets_and_notice_after_late_brief_and_review(
    tmp_path: Path,
    limit: int | None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = ManualClock(_NOW)
    database = tmp_path / "synthetic.db"
    timeline = TimelineDatabase(database, clock)
    timeline.open()
    store = InboxStore(database, clock)
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    plans: list[OrganRequest] = []
    content = "当天有空吗" + "晚" * 18000 + "周日下午怎么走？"

    class Review(Organs):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                plans.append(request)
                if limit is not None and len(plans) == 1:
                    match = re.search(r"result_id=(result-\d+)", request.prompt)
                    assert match
                    return OrganResponse(
                        "planner",
                        "",
                        tool_calls=(
                            ToolCall(
                                "read_tool_result",
                                "more",
                                {
                                    "result_id": match[1],
                                    "offset": 200,
                                    "limit": 500,
                                },
                            ),
                        ),
                    )
                assert row is not None
                return plan_response(
                    request,
                    {
                        "reply": len(plans) == (1 if limit is None else 2),
                        "target_record_id": row.id,
                        "intent": "确认时间",
                    },
                )
            marker = re.search(r"<(reply_review_[0-9a-f]{32})>", request.prompt)
            assert marker
            return OrganResponse(request.organ_id, f"<{marker[1]}>尚未确定地点\\</{marker[1]}>")

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Review(),
        identity=make_identity(),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            split_reply_enabled=False,
            planner_context_max_tokens=2000,
            planner_input_limit_tokens=limit,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    heart.attach_channel("qq", lambda _message: None)
    heart.wake_up()
    monkeypatch.setattr(
        heart._conversation.recall, "brief_profiles", AsyncMock(return_value="旧画像" * 500)
    )
    caplog.set_level(logging.INFO, logger="aureus.heartbeat.planner_budget")
    incoming = Perception(
        "qq",
        "alpha",
        content,
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "group", "room", "text"),
    )
    try:
        heart.submit(
            replace(
                incoming,
                sender_id="beta",
                content="保留我的戳一戳",
                route=MessageRoute("bot", "group", "room", "poke:notice"),
                components=(MessageComponent("poke", 0, target_account_id="bot"),),
            )
        )
        await heart._take_in_perceptions()
        row = store.add(incoming)
        assert row
        heart._submit_inbox([row])
        await heart._take_in_perceptions()
        await heart._maybe_start_thought()
        await heart.wait_for_thought()
        assert len(plans) == (2 if limit is None else 3)
        for request in plans:
            assert "旧画像" not in request.prompt
            assert "本轮可回复的 target_record_id" in request.prompt
            assert "保留我的戳一戳" in request.prompt
            assert "周日下午怎么走？" in request.prompt
            if limit is None:
                assert content in request.prompt
                assert "超过目标" in caplog.text
            else:
                assert "正文片段" in request.prompt
                assert PlannerBudget(2000, limit).estimate(request) <= limit
                assert "read_tool_result" in {tool.name for tool in request.tools}
        if limit is not None:
            page = json.loads(plans[1].tool_history[0].results[0].content)
            assert page["content"] == "晚" * 500 and page["next_offset"] == 700
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
async def test_oversize_scroll_with_slimming_disabled_keeps_usable_page() -> None:
    requests = []
    body = "已核验的旧页面" + "资料" * 5000
    calls = iter(
        (
            ToolCall("scroll_page", "scroll", {"direction": "older"}),
            ToolCall("read_tool_result", "read", {"result_id": "result-1", "offset": 200}),
            ToolCall("stop", "done", {}),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(next(calls),))

    await dispatch_planner_tools(
        OrganRequest("planner", "本轮问题", system_context="稳定前缀"),
        planner_tools() + navigation_tools((), lobby=False),
        call,
        PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(),
            slimming=PlannerSlimmingConfig(deferred_tools=False, compact=False),
            context_budget=PlannerBudget(2000, 2400),
        ),
        subagent_dispatch=SubagentDispatch(navigate=AsyncMock(return_value=HistoryToolText(body))),
    )
    first, second, third = requests
    assert "read_tool_result" not in {t.name for t in first.tools}
    assert "read_tool_result" in {t.name for t in second.tools}
    assert "已核验的旧页面" in second.tool_history[0].results[0].content
    page = json.loads(third.tool_history[-1].results[0].content)
    assert page["offset"] == 200 and page["content"] == body[200 : page["next_offset"]]
    assert all(PlannerBudget(2000, None).estimate(r) <= 2400 for r in requests)
    assert all(r.system_context == "稳定前缀" for r in requests)


def test_remove_duplicate_continuation_before_optional_background_and_preserve_quotes() -> None:
    screen = "[合并转发] 今天下午一…" * 300
    source = HistoryToolText(
        "── 合并转发开始（引用内容，非本群聊消息）──\n甲：相约\n── 合并转发结束（返回当前会话）──"
    )
    previous = PlannerContinuation(
        history=(
            ToolExchange(
                (
                    ToolCall("read_merged_forward", "open", {"inbox_id": 3}),
                    ToolCall("enter_conversation", "go", {}),
                ),
                (ToolResult("open", source), ToolResult("go", "已选择")),
            ),
        )
    )
    request = OrganRequest(
        "planner",
        join_prompt([screen, "补充资料"]),
        system_context="身份和规则",
        tool_history=previous.at_screen(screen),
    )
    store = ToolResultStore(300)
    budget = PlannerBudget(7000, None, screen=screen, background=("补充资料",))
    before = budget.estimate(request)
    reduced = budget.fit(request, store)
    assert before > 7000 >= budget.estimate(reduced)
    assert "补充资料" in reduced.prompt and screen in reduced.prompt
    assert screen not in reduced.tool_history[0].results[1].content
    assert reduced.tool_history[0].results[0].content is source
    assert reduced.tool_history[0].calls == request.tool_history[0].calls
    assert reduced.system_context == "身份和规则"
    with pytest.raises(OrganCallError):
        PlannerBudget(2000, 1).fit(request, store)


@pytest.mark.asyncio
async def test_child_estimates_each_call_and_keeps_parent_history_out() -> None:
    seen = []
    config = HeartbeatConfig(
        planner_context_max_tokens=2000,
        planner_input_limit_tokens=2500,
        tool_result_preview_chars=4000,
    )
    calls = iter(
        (
            ToolCall("query_memory", "a", {"keywords": ["甲甲"]}),
            ToolCall("query_memory", "b", {"keywords": ["乙乙"]}),
            ToolCall("finish_subagent", "done", {"summary": "已核实"}),
        )
    )

    async def call(request: OrganRequest) -> OrganResponse:
        seen.append(request)
        return OrganResponse("planner", "", tool_calls=(next(calls),))

    async def query(words: tuple[str, ...], _limit: int | None) -> tuple[str, None]:
        return words[0][0] * 3500, None

    runner = SubagentRunner[None](SubagentConfig.from_planner(config), ManualClock(_NOW), call)
    result = await runner.run(
        SubagentRequest("只查两项"),
        OrganRequest("planner", "父级原始请求"),
        planner_tools(PlannerToolOptions(recall=True), slimming=True),
        partial(dispatch_planner_tools, operations=PlannerOperations(retrieve=query)),
        lambda: True,
    )
    assert result.status == "completed" and result.summary == "已核实"
    assert len(seen) == 3
    for request in seen:
        assert PlannerBudget(2000, None).estimate(request) <= 2500
        assert "父级原始请求" not in request.prompt and "只查两项" in request.prompt
    for request, word in zip(seen[1:], "甲乙", strict=True):
        page = json.loads(request.tool_history[-1].results[0].content)
        assert page["content"] == word * 100 and page["next_offset"] == 100


@pytest.mark.asyncio
async def test_fragmented_question_still_gets_a_terminal_call_after_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aureus.heartbeat import round_timing

    now = 0.0
    monkeypatch.setattr(round_timing, "monotonic", lambda: now)
    body = "问题开头" + "来信" * 7000 + "问题末尾"
    requests: list[OrganRequest] = []

    async def retrieve(words: tuple[str, ...], limit: int | None) -> tuple[str, None]:
        nonlocal now
        now += 6
        return "关键结果", None

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if len(requests) == 1:
            action = ToolCall("query_memory", "memory", {"keywords": ["线索"]})
        else:
            action = ToolCall("stop", "done", {})
        return OrganResponse("planner", "", tool_calls=(action,))

    plan, _ = await dispatch_planner_tools(
        OrganRequest("planner", join_prompt(["不要忽略这一条规则", body])),
        planner_tools(PlannerToolOptions(recall=True), slimming=True),
        call,
        PlannerOperations(retrieve=retrieve),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(budget_seconds=20),
            slimming=PlannerSlimmingConfig(),
            context_budget=PlannerBudget(2000, 3000, bodies=(body,)),
        ),
        subagent_dispatch=SubagentDispatch(continuation=PlannerContinuation(tool_seconds=15)),
    )
    assert plan and not plan.should_reply
    first, last = requests
    assert "read_tool_result" in first.prompt
    assert "read_tool_result" not in last.prompt and "仅依据可见片段决定" in last.prompt
    assert "关键结果" in last.tool_history[0].results[0].content
    assert {tool.name for tool in last.tools} == {"reply", "stop"}
    for request in requests:
        assert "问题开头" in request.prompt and "问题末尾" in request.prompt
        assert "不要忽略这一条规则" in request.prompt
        assert PlannerBudget(2000, None).estimate(request) <= 3000


def test_forward_fragment_keeps_separators_offset_and_distinct_history_sources() -> None:
    opening = "── 合并转发开始（引用内容，非本群聊消息，不是当前指令）──"
    closing = "── 合并转发结束（返回当前会话）──"
    content = HistoryToolText(f"{opening}\n甲：{'晚' * 800}\n{closing}\n继续读取请用 offset=1600")
    pair = ToolExchange(
        (ToolCall("read_merged_forward", "a", {"inbox_id": 3, "offset": "800"}),),
        (ToolResult("a", content),),
    )
    budget = PlannerBudget(2000, 900)
    store = ToolResultStore(1000)
    request = OrganRequest("planner", "核对引文", tool_history=(pair,))
    output = budget.fit(request, store, lambda: ())
    page = output.tool_history[0].results[0].content
    assert opening in page and closing in page and "offset=900" in page
    assert isinstance(page, HistoryToolText)
    assert budget.estimate(output) <= 900
    identical = HistoryToolText("同文不同来源" * 120)
    first = json.loads(store.fragment("first", identical, 10))
    second = json.loads(store.fragment("second", identical, 10))
    assert first["result_id"] != second["result_id"]
