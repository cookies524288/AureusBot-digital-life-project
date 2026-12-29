"""D500 keeps the current tool exchange, its private audit and later model inputs distinct."""

import asyncio
import json
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, create_autospec

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common.sqlite import open_connection, write_transaction
from aureus.heartbeat.events import EVENT_TOOL_CALLED
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.meme_lookup import MemeObservation, MemeQuery, MemeReceipt
from aureus.heartbeat.planner_session_notes import PlannerSessionNotes
from aureus.heartbeat.planner_slimming import PlannerSlimmingConfig
from aureus.heartbeat.planner_tool_activity import make_record_tool
from aureus.heartbeat.planner_tools import (
    PlannerExecutionPolicy,
    PlannerOperations,
    PlannerToolLoopConfig,
    PlannerToolOptions,
    SubagentDispatch,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.platform_history import ForwardFailure
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.heartbeat.qq_native_tools import QQNativeRequest
from aureus.heartbeat.session_notes import NoteRejectedError, SessionSettingsStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_chat_capabilities import GROUP, plugins, received
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.prompt_assertions import dialogue_text

pytestmark = pytest.mark.asyncio
_PRIVATE = "unverified-copy-7239"
_ORIGINAL = "unchanged shared experience"


async def _dispatch(
    env: MemoryEnv,
    tool: ToolCall,
    *,
    options: PlannerToolOptions | None = None,
    operations: PlannerOperations[object] | None = None,
    delegates: SubagentDispatch[object] | None = None,
    allowed: Callable[[], bool] | None = None,
) -> str:
    heart = env.build()
    record = partial(heart._conversation.planning._record_tool_activity, "origin")
    await dispatch_planner_tools(
        OrganRequest("planner", "current"),
        planner_tools(options or PlannerToolOptions(qq_conversation="group")),
        AsyncMock(return_value=OrganResponse("planner", "", tool_calls=(tool,))),
        operations or PlannerOperations(retrieve=AsyncMock()),
        policy=PlannerExecutionPolicy(loop_config=PlannerToolLoopConfig(max_rounds=1)),
        still_authorized=allowed,
        subagent_dispatch=replace(delegates or SubagentDispatch(), record_activity=record),
    )
    [activity] = heart.focus_memory_store.activities()
    assert activity["scope_label"] == "origin"
    assert _PRIVATE not in str(await heart._focus_memory.tiered_context())
    return activity["summary"]


@pytest.mark.parametrize(
    "receipt,expected",
    [
        (
            QQNativeResult("completed", "QQ 已确认动作，消息号 422。", "200", "111"),
            "user_id=200, message_id=111) -> 成功：QQ 已确认动作，消息号 422。",
        ),
        (QQNativeResult("failed", "平台未确认发送。"), ") -> 失败：平台未确认发送。"),
        (QQNativeResult("rejected", "当前会话没有权限。"), ") -> 已拒绝：当前会话没有权限。"),
        (QQNativeResult("failed", ""), ") -> 失败：详情未知"),
    ],
)
async def test_native_receipt_and_resolved_subject(
    env: MemoryEnv, receipt: QQNativeResult, expected: str
) -> None:
    tool = ToolCall("qq_poke", "1", {"target_record_id": "42", "monologue": _PRIVATE})
    summary = await _dispatch(
        env, tool, delegates=SubagentDispatch(native=AsyncMock(return_value=receipt))
    )
    assert summary.startswith("qq_poke(target_record_id=42") and summary.endswith(expected)
    [event] = env.records(EVENT_TOOL_CALLED)
    assert event.metadata["status"] == receipt.status
    assert _PRIVATE not in event.content


@pytest.mark.parametrize("cancel", [False, True])
async def test_native_late_or_cancelled_receipt_is_not_evidence(
    env: MemoryEnv, cancel: bool
) -> None:
    allowed = True

    async def native(_request: QQNativeRequest) -> QQNativeResult:
        nonlocal allowed
        if cancel:
            raise asyncio.CancelledError
        allowed = False
        return QQNativeResult("completed", _PRIVATE, "876", "543")

    action = _dispatch(
        env,
        ToolCall("qq_react", "1", {"target_record_id": 9, "emoji_id": "66"}),
        delegates=SubagentDispatch(native=native),
        allowed=lambda: allowed,
    )
    if cancel:
        with pytest.raises(asyncio.CancelledError):
            await action
    else:
        await action
    [event] = env.records(EVENT_TOOL_CALLED)
    assert _PRIVATE not in event.content
    [activity] = FocusMemoryStore(env.database).activities()
    summary = activity["summary"]
    assert summary.startswith("qq_react(target_record_id=9, emoji_id=66) -> ")
    assert ("已取消" if cancel else "已拒绝") in summary
    assert all(value not in summary for value in ("成功", _PRIVATE, "876", "543"))


async def test_resolved_reply_is_only_a_plan(env: MemoryEnv) -> None:
    summary = await _dispatch(
        env,
        ToolCall(
            "reply",
            "1",
            {
                "monologue": _PRIVATE,
                "reason": _PRIVATE,
                "mention_user_id": "333",
                "judgment": {"reason": _PRIVATE},
                "interest": {"action": _PRIVATE},
                "resolve": [{"id": 5, "result": "done", "reason": _PRIVATE}],
            },
        ),
        options=PlannerToolOptions(
            qq_conversation="group", target_record_ids=(-14,), interests=True, agenda=True
        ),
    )
    assert "mention_user_id=333" in summary and "target_record_id=-14" in summary
    assert 'resolve=[{"id": 5, "result": "done"}]' in summary and "interest" not in summary
    assert summary.endswith(" -> 计划：选择回复，送达结果未知")
    [audit] = env.records(EVENT_TOOL_CALLED)
    assert _PRIVATE in audit.content and "judgment" not in audit.content


@pytest.mark.parametrize("name", ["query_meme", "chat_lookup"])
async def test_meme_page_hides_handle_and_definition_from_both_projections(
    env: MemoryEnv, name: str
) -> None:
    heart = env.build()
    record = partial(heart._conversation.planning._record_tool_activity, "origin")
    requests: list[OrganRequest] = []
    args = (
        {"keyword": _PRIVATE} if name == "query_meme" else {"operation": " meme ", "text": _PRIVATE}
    )
    calls = iter(
        (
            ToolCall(name, "read", args),
            ToolCall("read_tool_result", "page", {"result_id": " result-1 ", "offset": 32}),
            ToolCall("read_tool_result", "invalid", {"result_id": "result-1", "offset": 500}),
            ToolCall("stop", "done", {}),
        )
    )

    async def planner(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        return OrganResponse("planner", "", tool_calls=(next(calls),))

    text = "文" * 32 + _PRIVATE
    receipt = MemeReceipt(text, MemeObservation(MemeQuery(_PRIVATE, 7), "miss"), lambda: None)
    await dispatch_planner_tools(
        OrganRequest("planner", "current"),
        planner_tools(
            PlannerToolOptions(query_meme=True, target_record_ids=(7,), chat_operations=("meme",)),
            slimming=True,
        ),
        planner,
        PlannerOperations(
            retrieve=AsyncMock(),
            query_meme=AsyncMock(return_value=receipt),
            chat_lookup=AsyncMock(return_value=text),
        ),
        policy=PlannerExecutionPolicy(
            loop_config=PlannerToolLoopConfig(),
            slimming=PlannerSlimmingConfig(deferred_tools=False, preview_chars=30),
        ),
        subagent_dispatch=SubagentDispatch(record_activity=record),
    )
    preview, page, invalid = (exchange.results[0].content for exchange in requests[-1].tool_history)
    assert json.loads(preview)["result_id"] == "result-1"
    assert json.loads(page)["content"] == _PRIVATE
    assert "超出" in invalid
    events = env.records(EVENT_TOOL_CALLED)
    activities = heart.focus_memory_store.activities()
    assert len(events) == len(activities) == 4
    for summary in [
        *(event.content for event in events),
        *(item["summary"] for item in activities),
    ]:
        assert _PRIVATE not in summary and "result-1" not in summary


@pytest.mark.parametrize("name", ["query_meme", "chat_lookup"])
@pytest.mark.parametrize("status", ["completed", "failed", "rejected", "cancelled"])
async def test_meme_activity_protects_both_records(env: MemoryEnv, name: str, status: str) -> None:
    heart = env.build()
    arguments = {"keyword": _PRIVATE, "monologue": _PRIVATE, _PRIVATE: "result-1"}
    if name == "chat_lookup":
        arguments.update(operation=" meme ", text=_PRIVATE)
    record = make_record_tool(
        partial(heart._conversation.planning._record_tool_activity, "scope"), name, arguments
    )
    receipt = None
    if status in ("completed", "failed"):
        observation = MemeObservation(
            MemeQuery(_PRIVATE, 42), "miss" if status == "completed" else "failed"
        )
        receipt = MemeReceipt(_PRIVATE, observation, lambda: None)
    await record(status, _PRIVATE, evidence=receipt)
    await record("completed", "duplicate")
    [event] = env.records(EVENT_TOOL_CALLED)
    [activity] = heart.focus_memory_store.activities()
    assert event.content == activity["summary"]
    assert event.metadata["status"] == status
    assert _PRIVATE not in event.content and "result-1" not in event.content
    assert (receipt.detail if receipt else "详情未知") in event.content


@pytest.mark.parametrize("failure", [False, True])
async def test_forward_path_and_failure_without_body(env: MemoryEnv, failure: bool) -> None:
    result = ForwardFailure("无法读取指定的合并转发，请检查 card 序号。") if failure else _PRIVATE
    summary = await _dispatch(
        env,
        ToolCall("read_merged_forward", "1", {"inbox_id": 7, "path": [2, 1]}),
        options=PlannerToolOptions(merged_forward=True),
        operations=PlannerOperations(
            retrieve=AsyncMock(), read_history=AsyncMock(return_value=result)
        ),
    )
    assert "inbox_id=7, path=[2, 1]" in summary
    assert summary.endswith(f"失败：{result}" if failure else "已查询：详情未知")
    assert _PRIVATE not in env.records(EVENT_TOOL_CALLED)[0].content


@pytest.mark.parametrize("operation", ["create_reminder", "owner_nudge"])
@pytest.mark.parametrize("owner", [True, False])
async def test_registered_action_keeps_only_the_actual_receipt(
    env: MemoryEnv, owner: bool, operation: str
) -> None:
    inbox = InboxStore(env.path / "chat.db", env.clock)
    chat = plugins(inbox, env.clock)
    member = received(inbox)
    source = received(inbox, owner=True) if owner else member
    summary = await _dispatch(
        env,
        ToolCall(
            "chat_lookup",
            "1",
            {
                "operation": operation,
                "text": _PRIVATE,
                "target_kind": "group",
                "target_id": GROUP,
                "seconds": 30,
            },
        ),
        options=PlannerToolOptions(chat_operations=(operation,)),
        operations=PlannerOperations(
            retrieve=AsyncMock(), chat_lookup=partial(chat.run, source, writable=True)
        ),
    )
    assert f"operation={operation}, seconds=30, target_kind=group, target_id={GROUP}" in summary
    if owner:
        assert "成功：已登记 #1" in summary and "不保证发言" in summary
    else:
        assert "已拒绝：未获准" in summary and "成功" not in summary


@pytest.mark.parametrize("case", ["added", "locked", "unverified"])
async def test_note_result_uses_the_store_receipt_only(env: MemoryEnv, case: str) -> None:
    store = create_autospec(SessionSettingsStore, instance=True)
    store.bot_change.return_value = 17
    if case == "locked":
        store.bot_change.side_effect = NoteRejectedError("便笺已锁定")
    original = env.timeline.append("message", _PRIVATE, ActorType.USER)
    notes = PlannerSessionNotes(store, "scope", [original], AsyncMock())
    change = notes.bind(lambda: True)
    if case == "unverified":
        change = AsyncMock(return_value=f"成功：已变更注意事项 #17。{_PRIVATE}")
    summary = await _dispatch(
        env,
        ToolCall(
            "manage_session_notes",
            "1",
            {
                "action": "add",
                "content": _PRIVATE,
                "reason": _PRIVATE,
                "evidence_ref": f"m{original.id}",
            },
        ),
        options=PlannerToolOptions(session_notes=True),
        operations=PlannerOperations(retrieve=AsyncMock(), session_note=change),
    )
    assert f"action=add, evidence_ref=m{original.id}" in summary
    assert summary.endswith(
        {
            "added": "成功：已变更注意事项 #17。",
            "locked": "已拒绝：便笺已锁定",
            "unverified": "已调用：结果未知",
        }[case]
    )


@pytest.mark.parametrize(
    "name,arguments,status,expected",
    [
        (_PRIVATE, {}, "failed", "unknown_tool -> 失败：详情未知"),
        (
            "subagent",
            {"task": _PRIVATE, "context_hint": _PRIVATE},
            "completed",
            "subagent -> 已调用：结果未知",
        ),
        (
            "subagent_status",
            {"task_id": "sa-27"},
            "completed",
            "subagent_status -> 已调用：结果未知",
        ),
        (
            "subagent_cancel",
            {"task_id": "sa-1" + _PRIVATE},
            "failed",
            "subagent_cancel -> 失败：详情未知",
        ),
        (
            "query_memory",
            {"keywords": [_PRIVATE], "limit": 3},
            "completed",
            "query_memory -> 已调用：结果未知",
        ),
        (
            "reply",
            {"intent": _PRIVATE, "expression_intent": {"avoid": [_PRIVATE]}, "target_record_id": 9},
            "cancelled",
            "reply -> 已取消：详情未知",
        ),
        (
            "qq_list_conversations",
            {"kind": "group", "only_unread": True},
            "completed",
            "qq_list_conversations -> 已调用：结果未知",
        ),
        (
            "scroll_page",
            {"direction": [_PRIVATE], _PRIVATE: 5, "limit": True, "only_unread": 4},
            "rejected",
            "scroll_page -> 已拒绝：详情未知",
        ),
    ],
)
async def test_tool_audit_and_projection(
    env: MemoryEnv, name: str, arguments: dict[str, Any], status: str, expected: str
) -> None:
    heart = env.build()
    recorder = make_record_tool(
        partial(heart._conversation.planning._record_tool_activity, "scope"), name, arguments
    )
    await recorder(status, _PRIVATE)
    await recorder("completed", "duplicate")
    [event] = env.records(EVENT_TOOL_CALLED)
    assert event.visibility is VisibilityScope.PRIVATE
    assert _PRIVATE in event.content and event.metadata["status"] == status
    for key in arguments:
        assert f"{key}=" in event.content
    [activity] = heart.focus_memory_store.activities()
    assert activity["kind"] == "tool" and activity["summary"] == expected
    assert _PRIVATE not in str(await heart._focus_memory.tiered_context())


async def test_reopen_legacy_rows_and_compact_twice(env: MemoryEnv) -> None:
    timeline, now = env.timeline, env.clock.now()
    store = FocusMemoryStore(env.database)
    store.open()
    original = timeline.append("message", _ORIGINAL, ActorType.USER)
    audit = timeline.append(
        EVENT_TOOL_CALLED, _PRIVATE, ActorType.ME, visibility=VisibilityScope.PRIVATE
    )
    legacy = timeline.append(
        "working_memory_summary",
        _PRIVATE,
        ActorType.ME,
        metadata={"source": "focus", "revision": None},
    )
    store.archive_items([original.id, audit.id], legacy.id)
    store.add_activity("monologue", "ordinary thought", scope_label="other", now=now)
    with write_transaction(env.database, operation="test.legacy_activity") as conn:
        conn.executemany(
            "INSERT INTO working_memory_activity_log(timestamp, kind, summary) VALUES (?, ?, ?)",
            [(now.isoformat(), kind, _PRIVATE) for kind in ("tool", "tool_v0", "state")],
        )

    def reopen() -> FocusMemory:
        timeline.close()
        timeline.open()
        return FocusMemory(FocusMemoryStore(env.database), timeline)

    memory = reopen()
    summary, combined = await memory.context(1)
    assert summary == "" and _PRIVATE not in combined
    assert "ordinary thought" in combined and "请勿将私聊" in combined
    assert _PRIVATE not in str(await memory.tiered_context())
    prompts: list[dict[str, Any]] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        assert _PRIVATE not in request.prompt
        prompts.append(json.loads(request.prompt))
        return OrganResponse(request.organ_id, f"verified-{len(prompts)}")

    # No inbox exists. Its None revision still needs a first archive check on startup.
    assert await memory.compact(3, 1, now, summarize, ModelPreference.PREFERRED) == ()
    assert [row["content"] for row in prompts[0]["经历"]] == [_ORIGINAL]
    assert prompts[0]["旧摘要"] == "" and await memory.summary() == "verified-1"
    current = [timeline.append("message", f"later {i}", ActorType.USER) for i in range(3)]
    await memory.record_rule_items(current, reason="current", scope_label="local", now=now)
    memory = reopen()
    assert await memory.compact(3, 1, now, summarize, ModelPreference.PREFERRED) == tuple(
        current[:2]
    )
    assert len(prompts) == 2 and prompts[1]["旧摘要"] == "verified-1"
    assert "ordinary thought" in prompts[1]["自我轨迹"]
    assert await reopen().summary() == "verified-2"
    assert timeline.get(audit.id) == audit and timeline.get(legacy.id) == legacy
    with closing(open_connection(env.database)) as conn:
        assert (
            conn.execute(
                "SELECT summary FROM working_memory_activity_log WHERE kind='tool'"
            ).fetchone()[0]
            == _PRIVATE
        )


async def test_query_arguments_do_not_return_in_next_exchange(env: MemoryEnv) -> None:
    heart = env.build()
    env.organs.keywords = [_PRIVATE]
    env.organs.limit = 3
    await env.exchange(heart)
    assert any(_PRIVATE in words for words, _, _ in env.index.searches)
    assert any(_PRIVATE in row.content for row in env.records(EVENT_TOOL_CALLED))
    env.organs.keywords = None
    env.organs.requests.clear()
    await env.exchange(heart, content="unrelated")
    for request in env.organs.requests:
        assert _PRIVATE not in dialogue_text(request)
        assert "query_memory(limit=3) -> 已查询：详情未知" in dialogue_text(request)
