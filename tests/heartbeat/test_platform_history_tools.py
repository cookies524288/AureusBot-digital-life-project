"""用合成平台消息验证规划器实际只查本轮已读历史。"""

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from aureus.common import HeartbeatConfig, InitiativeConfig, ManualClock, MemoryConfig
from aureus.heartbeat import Heartbeat, MessageRoute, OutgoingMessage, Perception, TrustLevel
from aureus.heartbeat.conversation_round import _RoundTrace
from aureus.heartbeat.events import (
    EVENT_INNER_MONOLOGUE,
    EVENT_MESSAGE,
    EVENT_PLANNING_INTERRUPTED,
    EVENT_REPLY_REFERENCE,
    EVENT_TOOL_CALLED,
)
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.meme_lookup import MEME_GUIDANCE, MEME_HEADING
from aureus.heartbeat.memory_summary_source import PlatformSummarySource
from aureus.heartbeat.perception import MessageComponent
from aureus.heartbeat.planner_navigation import EnterPlatformConversation
from aureus.heartbeat.planner_tools import (
    PlannerOperations,
    PlannerToolOptions,
    dispatch_planner_tools,
    planner_tools,
)
from aureus.heartbeat.planning_permissions import resolve_planning_permissions
from aureus.heartbeat.platform_directory import PlatformConversationEntry
from aureus.heartbeat.platform_history import (
    ForwardRead,
    HistoryBoundary,
    HistoryQuery,
    PlatformHistory,
)
from aureus.heartbeat.qq_native_actions import QQNativePlatform
from aureus.heartbeat.recall import MAX_RECALL_CHARS
from aureus.identity import Identity
from aureus.memory import HistoricalMemory, MemoryHit, MemoryIndex, MemorySource, parse_delta
from aureus.organs import OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.organs.llm_tools import encode_tool_history
from aureus.safety import EmergencyStop, PermissionChecker
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_image_prefetch import _job
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_recall_flow import env as env
from tests.planner_fixtures import is_reply_review, plan_response
from tests.prompt_assertions import dialogue_text

NOW = datetime(2026, 11, 24, tzinfo=UTC)
KEY = ConversationKey("qq", "bot", "group", "target")
VISIBILITY = VisibilityScope.GROUP


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "explicit",
        "explicit_revoked",
        "automatic",
        "automatic_default",
        "other_query_revoked",
        "expression_revoked",
        "before_first_call",
        "paragraph_revoked_before_first_call",
    ],
)
async def test_private_fact_reaches_group_planner_and_replyer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    path = tmp_path / "summary.db"
    clock = ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    automatic = mode not in {"explicit", "explicit_revoked"}
    config = MemoryConfig(
        consolidation_enabled=True,
        consolidation_extract_enabled=True,
        heuristic_recall_enabled=automatic,
    )
    paragraph_only = mode == "paragraph_revoked_before_first_call"
    if automatic and mode != "automatic_default":
        config = config.model_copy(update={"heuristic_max_results": 2})
    index = MemoryIndex(path, timeline, clock, config=config)
    index.open()
    private = ConversationKey("qq", "bot", "private", "sender")
    allowed = {private, KEY}
    original = "每回拍照时我最爱用的是远晴镜头。"
    fact = "阿禾的常用摄影器材是远晴镜头。"
    topic = "木卫二" if paragraph_only else "远晴镜头"
    paragraph = "阿禾谈起木卫二。" if paragraph_only else "阿禾分享了最近的拍摄心得。"
    ordinary = "远晴镜头与竹质三脚架的保养记录"
    planner_reference = "规划器产出的合成回复参考"
    private_message = Perception(
        "qq",
        "sender",
        original,
        VisibilityScope.USER_ONLY,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("bot", "private", "sender", "private-origin"),
    )
    requests: list[OrganRequest] = []

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if request.organ_id == "replyer":
                return OrganResponse("replyer", "合成回复")
            if request.tool_history and mode == "explicit_revoked":
                allowed.remove(private)
            return plan_response(
                request,
                {
                    "reply": True,
                    "recall": ["竹质三脚架" if automatic else "远晴镜头"],
                    "intent": planner_reference,
                },
            )

    stop = EmergencyStop(tmp_path / "halt.json", clock)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试", "birthday": "2026-11-24"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_message_steering=False,
            planner_subagent_enabled=False,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        memory=index,
        memory_config=config,
    )
    heart.attach_channel("qq", lambda outgoing: None)
    heart.set_inbox_route_filter(lambda key: key in allowed)
    search = index.search
    recalled: list[str] = []

    def search_and_revoke(words: Sequence[str], *args: Any, **kwargs: Any) -> list[MemoryHit]:
        if mode == "other_query_revoked" and tuple(words) == ("竹质三脚架",):
            allowed.remove(private)
        hits = search(words, *args, **kwargs)
        recalled.extend(hit.text for hit in hits if hit.requires_summary_recheck)
        return hits

    async def jargon_reference(_job: object, selected_keys: list[str] | None = None) -> str:
        if mode == "before_first_call" or paragraph_only:
            allowed.discard(private)
        return "合成黑话参考"

    async def expression_reference(
        _job: object, _plan: object, _recall: object, selected_keys: list[str]
    ) -> str:
        if mode == "expression_revoked":
            allowed.remove(private)
        return "合成表达参考"

    monkeypatch.setattr(index, "search", search_and_revoke)
    monkeypatch.setattr(heart._conversation.recall, "_jargon_reference", jargon_reference)
    monkeypatch.setattr(heart._conversation.recall, "_expression_reference", expression_reference)
    try:
        old = store.add(private_message, sender_name="阿禾")
        assert old is not None
        store.mark_read([old.id])
        source = PlatformSummarySource(store, index, timeline, clock=clock)
        source.allows = lambda key: key in allowed
        window = source.next_window(1)
        assert window is not None
        proposal = {
            "summary": paragraph,
            "entities": [],
            "relations": [],
            "facts": [
                {
                    "fact_id": "lens",
                    "text": fact,
                    "predicate": "器材",
                    "value": "远晴镜头",
                    "source": {
                        "message_id": "private-origin",
                        "sender_id": "sender",
                        "excerpt": "远晴镜头",
                    },
                    "image_evidence": [],
                }
            ],
        }
        delta = parse_delta(json.dumps(proposal), window)
        assert index.commit_summary(window, delta, source.check_window)
        ordinary_source = MemorySource("fixture", "main", "episodes", (1,))
        assert index.publish([HistoricalMemory(ordinary_source, ordinary)]) == 1
        heart.wake_up()
        heart.submit(
            Perception(
                "qq",
                "group-member",
                f"还记得{topic}？" if automatic else "聊聊摄影器材。",
                VISIBILITY,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "target", "current"),
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        names = [request.organ_id for request in requests]
        if paragraph_only:
            assert set(recalled) == {paragraph}
            assert private not in allowed
            assert names == []
        elif mode == "other_query_revoked":
            assert names == ["planner"]
        else:
            expected = ["planner", "planner"]
            if mode not in {"explicit_revoked", "expression_revoked"}:
                expected.append("replyer")
            assert names == expected
            assert requests[1].tool_history
        for request in requests:
            system, *dialogue = assemble_messages(request)
            assert "不要向对方透露" in system["content"] and "qq:group-member" in system["content"]
            assert all("不要向对方透露" not in message["content"] for message in dialogue)
            assert all(original not in message["content"] for message in dialogue)
            assert dialogue[0]["role"] == "user"
            material = dialogue[0]["content"]
            if request.organ_id == "replyer":
                assert material == request.preceding_messages[0][1]
                assert (fact in material) == (not automatic)
                assert ordinary in material
                assert all(fact not in message["content"] for message in dialogue[1:])
                continue
            assert material == request.prompt
            assert (fact in material) == (automatic and mode != "before_first_call")
            if automatic and not request.tool_history:
                assert ordinary in material
            if request.tool_history:
                assistant, tool = encode_tool_history(request.tool_history)
                assert assistant["role"] == "assistant" and tool["role"] == "tool"
                [query] = assistant["tool_calls"]
                assert query["function"]["name"] == "query_memory"
                assert query["id"] == tool["tool_call_id"]
                result = tool["content"]
                assert (fact in result) == (not automatic)
                assert ordinary in result and original not in result
                assert "private-origin" not in result
                # D499 keeps one complete body when explicit and automatic recall agree.
                if automatic:
                    assert ordinary not in material
                    assert "见查询结果 [来源 episodes/" in material
        if mode in {"other_query_revoked", "expression_revoked", "explicit_revoked"}:
            assert not timeline.query(TimelineQuery(event_type=EVENT_REPLY_REFERENCE))
            [record] = timeline.query(TimelineQuery(event_type=EVENT_PLANNING_INTERRUPTED))
            assert record.content == "已选记忆来源已变化或不可用"
            assert planner_reference not in record.content
            assert planner_reference not in json.dumps(record.metadata, ensure_ascii=False)
    finally:
        await heart.shut_down()
        index.close()
        timeline.close()


def perception(key: ConversationKey, identifier: str, content: str) -> Perception:
    return Perception(
        "qq",
        "owner",
        content,
        VISIBILITY,
        TrustLevel.VERIFIED_USER,
        route=MessageRoute(
            key.account_id, key.kind, key.recipient_id, identifier, key.temporary_group_id
        ),
    )


def record_legacy(
    timeline: TimelineDatabase,
    key: ConversationKey,
    identifier: str,
    text: str,
    *,
    source_timestamp: int | None = None,
) -> None:
    timeline.append(
        "message",
        text,
        ActorType.PERSON,
        "member",
        visibility=VISIBILITY,
        metadata={
            "channel": key.platform,
            "account_id": key.account_id,
            "message_type": key.kind,
            "recipient_id": key.recipient_id,
            "temporary_group_id": key.temporary_group_id,
            "message_id": identifier,
            "source_timestamp": source_timestamp,
        },
    )


def test_history_uses_scoped_read_watermark_and_separate_legacy_cursor(tmp_path: Path) -> None:
    path = tmp_path / "test.db"
    clock = ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    try:
        for key in (
            ConversationKey("qq", "other", "group", "target"),
            ConversationKey("qq", "bot", "group", "other"),
            ConversationKey("qq", "bot", "private", "target", "other"),
            KEY,
        ):
            stored = store.add(
                replace(
                    perception(
                        key, "same", f"keyword:{key.account_id}:{key.kind}:{key.recipient_id}"
                    ),
                    sender_nickname="主名",
                ),
                sender_name="群名片",
            )
            assert stored is not None
            store.mark_read([stored.id])
            record_legacy(timeline, key, "same", "keyword:duplicate")
        record_legacy(timeline, KEY, "legacy", "legacy keyword")
        record_legacy(
            timeline, ConversationKey("qq", "bot", "private", "target"), "legacy", "other private"
        )
        record_legacy(
            timeline, ConversationKey("qq", "", "group", "target"), "legacy", "unclassified keyword"
        )
        unread = store.add(perception(KEY, "unread", "unread keyword"))
        assert unread is not None
        history = PlatformHistory(store, timeline.platform_history, clock)
        first = json.loads(history.read(KEY, VISIBILITY, HistoryQuery(1, "keyword", None)))
        assert [item["content"] for item in first["messages"]] == ["keyword:bot:group:target"]
        assert first["messages"][0]["sender_name"] == "主名（群名片：群名片）"
        assert first["messages"][0]["sender_id"] == "owner"
        second = json.loads(
            history.read(
                KEY,
                VISIBILITY,
                HistoryQuery(
                    1,
                    "keyword",
                    HistoryBoundary(**first["next_before"]),
                ),
            )
        )
        assert second["messages"][0]["content"] == "legacy keyword"
        assert second["messages"][0]["platform_message_id"] == "legacy"
        assert second["next_before"] is None
        assert (
            json.loads(history.read(KEY, VISIBILITY, HistoryQuery(20, "duplicate", None)))["status"]
            == "no_results"
        )
        assert store.list_unread(KEY) == [unread]
        store.add_delivered(perception(KEY, "outgoing", '"' * 6000), sender_name="bot")
        encoded = history.read(KEY, VISIBILITY, HistoryQuery(20, None, None))
        assert len(encoded) <= MAX_RECALL_CHARS
        assert json.loads(encoded)["messages"][0]["direction"] == "outgoing"
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_cl02_history_gate_before_read_and_after_resolution(tmp_path: Path) -> None:
    for delegated in (True, False):
        choices = planner_tools(PlannerToolOptions(platform_history=True, subagent=delegated))
        assert any(tool.name == "read_merged_forward" and not tool.deferred for tool in choices)
    path, clock = tmp_path / "gate.db", ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    try:
        history = PlatformHistory(store, timeline.platform_history, clock)
        source = Perception(
            "qq",
            "sender",
            "[合并转发] …",
            VISIBILITY,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("bot", "group", "target", "9"),
            components=(MessageComponent("forward", 0, text="[合并转发] …", forward_id="id"),),
        )
        original = store.add(source)
        assert original is not None
        evidence: set[int] = set()
        read = ForwardRead(original.id, 1, 0)

        async def load(key: ConversationKey = KEY) -> str:
            return await history.read_forward(key, VISIBILITY, read, evidence, frozenset(), 300)

        history.allows = lambda _: True
        assert "无法读取" in await load()
        store.mark_read([original.id])
        assert "无法读取" in await load(replace(KEY, recipient_id="elsewhere"))
        calls = []

        async def revoke(row: Any, position: int, *path: tuple[int, ...]) -> None:
            assert not path
            calls.append(position)
            store.mark_recalled(KEY, "9")

        history.resolve_forward = revoke
        history.allows = lambda _: False
        assert "无法读取" in await load() and not calls
        history.allows = lambda _: True
        assert "无法读取" in await load() and calls == [0] and not evidence
        assert "无法读取" in await load() and calls == [0]
    finally:
        timeline.close()


def test_history_ids_match_the_bounded_page(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    database = tmp_path / "history.db"
    store, timeline = InboxStore(database, clock), TimelineDatabase(database, clock)
    timeline.open()
    try:
        history = PlatformHistory(store, timeline.platform_history, clock)
        record_legacy(timeline, KEY, "legacy", "legacy result")
        rows = []
        for label, text in (("old", "old"), ("long", "x" * MAX_RECALL_CHARS), ("new", "new")):
            row = store.add(perception(KEY, label, text))
            assert row is not None
            rows.append(row.id)
        store.mark_read(rows)
        old, long, new = rows
        for query, expected in (
            (HistoryQuery(1, None, None), {new}),
            (HistoryQuery(20, None, None), {new}),
            (HistoryQuery(20, None, HistoryBoundary("inbox", new)), {long}),
            (HistoryQuery(20, None, HistoryBoundary("inbox", long)), {old}),
            (HistoryQuery(20, "legacy", None), set()),
            (HistoryQuery(20, "absent", None), set()),
        ):
            ids: set[int] = set()
            page = history.read(KEY, VISIBILITY, query, inbox_ids=ids)
            assert page == history.read(KEY, VISIBILITY, query)
            shown = json.loads(page)["messages"]
            assert ids == {row["id"] for row in shown if row["source"] == "inbox"} == expected
    finally:
        timeline.close()


def test_history_days_filters_both_sources_before_paging(tmp_path: Path) -> None:
    clock = ManualClock(NOW)
    database = tmp_path / "history.db"
    store, timeline = InboxStore(database, clock), TimelineDatabase(database, clock)
    timeline.open()
    try:
        history = PlatformHistory(store, timeline.platform_history, clock)
        for label, age in (("边界", 86400), ("过期", 86401)):
            stamp = int(NOW.timestamp()) - age
            row = store.add(replace(perception(KEY, label, label), source_timestamp=stamp))
            assert row is not None
            store.mark_read([row.id])
            record_legacy(timeline, KEY, "旧" + label, "旧" + label, source_timestamp=stamp)
        first = json.loads(history.read(KEY, VISIBILITY, HistoryQuery(1, None, None, days=1)))
        assert [row["content"] for row in first["messages"]] == ["边界"]
        cursor = HistoryBoundary(**first["next_before"])
        second = json.loads(history.read(KEY, VISIBILITY, HistoryQuery(1, None, cursor, days=1)))
        assert [row["content"] for row in second["messages"]] == ["旧边界"]
        assert second["next_before"] is None
        for days, expected in ((1, []), (0, ["过期", "旧过期"])):
            result = json.loads(history.read(KEY, VISIBILITY, HistoryQuery(5, "过期", None, days)))
            assert [row["content"] for row in result["messages"]] == expected
    finally:
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["success", "revoked", "repeat", "failure", "foreign_route"])
async def test_planner_dispatch_reads_at_most_one_tool_and_does_not_fall_back(mode: str) -> None:
    tools = planner_tools(PlannerToolOptions(platform_history=True, recall=True))
    requests: list[OrganRequest] = []
    authorized = True

    async def call(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        if not request.tool_history:
            arguments = {"account_id": "other"} if mode == "foreign_route" else {"limit": 8}
            return OrganResponse(
                "planner", "", tool_calls=(ToolCall("read_platform_history", "first", arguments),)
            )
        assert request.tool_history[0].results[0].content == '{"status":"no_results"}'
        followup = (
            ToolCall("query_memory", "second", {"keywords": ["消息"]})
            if mode == "repeat"
            else ToolCall("stop", "second", {})
        )
        return OrganResponse("planner", "", tool_calls=(followup,))

    async def history(query: HistoryQuery) -> str:
        nonlocal authorized
        assert query.limit == 8
        if mode == "failure":
            raise OSError("synthetic")
        authorized = mode != "revoked"
        return '{"status":"no_results"}'

    async def recall(_words: tuple[str, ...], _limit: int | None) -> None:
        pytest.fail("不准绕过共享查询上限")

    work = dispatch_planner_tools(
        OrganRequest("planner", ""),
        tools,
        call,
        PlannerOperations(retrieve=recall, read_history=history),
        still_authorized=lambda: authorized,
    )
    if mode == "failure":
        with pytest.raises(OSError, match="synthetic"):
            await work
    else:
        plan, _ = await work
        assert (plan is not None) == (mode == "success")
    assert len(requests) == (2 if mode in {"success", "repeat"} else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action",
    [
        "read",
        "read_then_reply",
        "read_via_subagent",
        "cleanup",
        "revoked_cleanup",
        "async_cleanup",
    ],
)
async def test_actual_heartbeat_declares_scope_and_uses_tool_message(
    tmp_path: Path, action: str
) -> None:
    path = tmp_path / "test.db"
    clock = ManualClock(NOW - timedelta(days=1))
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    authorized = True
    reading = action.startswith("read")
    async_cleanup = action == "async_cleanup"
    delegated = action == "read_via_subagent" or async_cleanup
    replying = action in {"read_then_reply", "read_via_subagent"}
    tool_name = "read_platform_history" if reading else "propose_platform_history_cleanup"
    child_tools: set[str] | None = None

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            nonlocal authorized, child_tools
            assert "旧文只给工具" not in dialogue_text(request)
            assert "旧文只给工具" not in request.system_context
            assert "旧文只给工具" not in str(request.context)
            if request.organ_id == "replyer":
                assert replying
                assert not request.tool_history
                return OrganResponse("replyer", "收到。")
            assert request.organ_id == "planner"
            tool_names = {tool.name for tool in request.tools}
            if delegated:
                if request.context.get("task") == "subagent":
                    if async_cleanup:
                        child_tools = tool_names
                        return OrganResponse("planner", "请在前台申请清理预览。")
                    assert tool_name in tool_names and "reply" not in tool_names
                    if not request.tool_history:
                        call = ToolCall(tool_name, "read", {"keyword": "旧文"})
                        return OrganResponse("planner", "", tool_calls=(call,))
                    assert "旧文只给工具" in request.tool_history[-1].results[0].content
                    return OrganResponse("planner", "已查到对应记录。")
                assert tool_name not in tool_names and "subagent" in tool_names
                if async_cleanup:
                    if not request.tool_history:
                        guidance = "后台子代理不提供平台历史清理预览"
                        assert guidance in assemble_messages(request)[0]["content"]
                        assert guidance not in dialogue_text(request)
                        call = ToolCall("subagent", "delegate", {"task": "预览清理"})
                    else:
                        result = json.loads(request.tool_history[-1].results[0].content)
                        assert result["status"] == "running"
                        call = ToolCall("stop", "stop", {})
                    return OrganResponse("planner", "", tool_calls=(call,))
                if not request.tool_history:
                    call = ToolCall("subagent", "delegate", {"task": "核对历史记录"})
                    return OrganResponse("planner", "", tool_calls=(call,))
                assert [call.name for call in request.tool_history[-1].calls] == ["subagent"]
                summary = request.tool_history[-1].results[0].content
                assert "已查到对应记录" in summary and "旧文只给工具" not in summary
                arguments = {"monologue": "我来告诉你已核对"}
                call = ToolCall("reply", "reply", arguments)
                return OrganResponse("planner", "", tool_calls=(call,))
            if not request.tool_history:
                assert tool_name not in tool_names
                assert tool_name in request.system_context
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(
                        ToolCall(
                            "tool_search",
                            "find",
                            {"query": "QQ 聊天记录" if reading else tool_name},
                        ),
                    ),
                )
            assert tool_name in tool_names
            if len(request.tool_history) > 1:
                exchange = request.tool_history[-1]
                [call] = exchange.calls
                [tool_result] = exchange.results
                assert call.name == tool_name and call.call_id == tool_result.call_id
                result = tool_result.content
                if reading:
                    assert "旧文只给工具" in result
                else:
                    assert json.loads(result)["originals"] == 1
                if action == "revoked_cleanup":
                    authorized = False
                if action == "read_then_reply":
                    return OrganResponse(
                        "planner",
                        "",
                        tool_calls=(
                            ToolCall(
                                "reply",
                                "reply",
                                {
                                    "monologue": "我想根据查询结果回应",
                                    "intent": "简短回应",
                                    "reason": "用户请求查看历史",
                                },
                            ),
                        ),
                    )
                return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "stop", {}),))
            arguments = {"keyword": "旧文", "days": 1} if reading else {"before_date": "2026-11-24"}
            return OrganResponse(
                "planner",
                "",
                tool_calls=(
                    ToolCall(
                        tool_name,
                        action,
                        arguments,
                    ),
                ),
            )

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试", "birthday": "2026-11-24"},
                "user": {"name": "维护员", "accounts": [{"platform": "qq", "id": "owner"}]},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_message_steering=False,
            planner_subagent_enabled=delegated,
            planner_subagent_async_enabled=async_cleanup,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    delivered = []
    heart.attach_channel("qq", delivered.append)
    heart.set_inbox_route_filter(lambda key: authorized and key == KEY)
    try:
        old = store.add(perception(KEY, "prior", "旧文只给工具"))
        clock.advance(timedelta(days=1))
        assert old is not None
        store.mark_read([old.id])
        # 旧文在当前聊天窗口之外，只有历史工具能查到；这些新发言也不在清理范围内。
        for number in range(50):
            row = store.add(perception(KEY, f"recent-{number}", f"当前聊天 {number}"))
            assert row is not None
            store.mark_read([row.id])
        heart.wake_up()
        heart.submit(perception(KEY, "now", "请查历史"))
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        if async_cleanup:
            manager = heart._subagent_manager
            assert manager is not None
            async with asyncio.timeout(2):
                while manager.snapshot()["active_count"]:
                    await asyncio.sleep(0)
            assert child_tools is not None and tool_name not in child_tools
            assert "read_platform_history" in child_tools
        logs = timeline.query(TimelineQuery(limit=50))
        action_name = "subagent" if delegated else tool_name
        assert any(action_name in str(record.metadata) for record in logs)
        diagnostics = [record for record in logs if record.event_type != EVENT_MESSAGE]
        assert all(
            "旧文只给工具" not in str(record.metadata) + record.content for record in diagnostics
        )
        if action == "read_via_subagent":
            [activity] = [
                record
                for record in diagnostics
                if record.event_type == EVENT_TOOL_CALLED and record.metadata["tool"] == "subagent"
            ]
            assert activity.metadata["status"] == "completed"
            assert "核对历史记录" in activity.content and "已查到对应记录" not in activity.content
        assert bool(delivered) == replying
        assert heart.history_retention is not None
        assert (heart.history_retention.pending(KEY) is not None) == (action == "cleanup")
        assert store.get_visible_message(KEY, old.id) is not None
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["stop", "reply", "failure", "self_mention", "disabled", "recent"])
async def test_entered_qq_history_can_be_reacted_to(tmp_path: Path, mode: str) -> None:
    reply = mode == "reply"
    self_mention = mode == "self_mention"
    failure = "QQ 拒绝 set_msg_emoji_like（retcode=1200）"
    monologue = "我想给这条历史消息贴个表情"
    path = tmp_path / "test.db"
    clock = ManualClock(NOW)
    key = ConversationKey("qq", "9000", "group", KEY.recipient_id)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    original = store.add(
        replace(perception(key, "history-platform-id", "历史消息"), sender_nickname="昵称甲"),
        sender_name="局部称呼",
    )
    assert original is not None
    store.mark_read([original.id])
    if mode != "recent":
        clock.advance(timedelta(minutes=90))
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    sent: list[str] = []
    planner_calls: list[OrganRequest] = []

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.organ_id != "planner":
                assert request.organ_id == "replyer" and reply
                assert sent == ["react"]
                return OrganResponse("replyer", "收到")
            tools = {tool.name: tool for tool in request.tools}
            assert {"qq_react", "qq_open_private_chat", "qq_poke"} <= tools.keys()
            assert "inbox_attention" not in tools
            reply_properties = tools["reply"].parameters["properties"]
            assert "mention_user_id" in reply_properties
            assert not {"read_inbox", "stay_in_conversation", "qq_action"} & reply_properties.keys()
            assert f"[来信编号 m{original.id}]" in request.prompt
            assert (
                f"{original.id}　昵称甲（群名片：局部称呼）（账号 owner）：历史消息"
                in request.prompt
            )
            action = ToolCall(
                "qq_react",
                "react",
                {
                    "target_record_id": original.id,
                    "emoji_id": "14",
                    "monologue": monologue,
                },
            )
            planner_calls.append(request)
            if is_reply_review(request):
                assert len(planner_calls) == 2 and reply and "wait" in tools
                pause = ToolCall("wait", "wait", {"seconds": 3, "monologue": "我等一下"})
                return OrganResponse("planner", "", tool_calls=(pause,))
            if len(planner_calls) > 1:
                assert "wait" not in tools
                assert "【定时回看，并非新来信】" in request.prompt
                done = ToolCall("stop", "done", {"monologue": "我先停下"})
                return OrganResponse("planner", "", tool_calls=(done,))
            assert "wait" in tools
            if reply or self_mention:
                calls = (
                    ToolCall(
                        "reply",
                        "reply",
                        {
                            "monologue": "我想回复",
                            "mention_user_id": "9000" if self_mention else "2100",
                        },
                    ),
                    action,
                )
            else:
                calls = (ToolCall("stop", "stop", {"monologue": "我先停下"}), action)
            return OrganResponse("planner", "", tool_calls=calls)

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试", "birthday": "2026-11-24"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            },
        ),
        config=HeartbeatConfig(
            message_debounce_mode="off",
            planner_message_steering=False,
            inner_monologue_enabled=True,
            planner_max_calls_per_round=3,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
        initiative=InitiativeConfig(enabled=mode != "disabled"),
    )

    async def send(message: OutgoingMessage) -> str:
        assert message.can_deliver and message.can_deliver()
        assert message.qq_action and message.qq_action.target_id == "history-platform-id"
        sent.append(message.qq_action.kind)
        if mode == "failure":
            raise ValueError(failure)
        return ""

    def reply_sink(message: OutgoingMessage) -> None:
        assert message.qq_action and message.qq_action.target_id == "2100"
        sent.append(message.qq_action.kind)
        assert message.confirm_delivery is not None
        message.confirm_delivery()

    async def verify(_key: ConversationKey, _user_id: str) -> str:
        pytest.fail("react 不直接查询群成员")

    async def friend(_user_id: str) -> bool:
        pytest.fail("react 不查询好友名单")

    heart.attach_channel("qq", reply_sink, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda candidate: candidate == key)
    heart.enable_qq_actions(True)
    heart._navigation.qq_native = QQNativePlatform(
        send,
        verify,
        friend,
        heart._navigation.open_private,
        (ValueError,),
    )
    try:
        heart.wake_up()
        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(key, "测试群"),
            12,
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        blocked = mode in {"disabled", "recent"}
        assert sent == ([] if blocked else ["react", "at"] if reply else ["react"])
        await heart.flush_channel_records()
        assert heart._initiative.state.contacts_today == int(not blocked and mode != "failure")
        decisions = timeline.query(TimelineQuery(event_type="initiative_considered"))
        assert len(decisions) == int(not blocked)
        if decisions:
            assert decisions[0].metadata["sent"] == (mode != "failure")
        refs = timeline.query(TimelineQuery(event_type=EVENT_REPLY_REFERENCE))
        [action] = [
            action
            for record in refs
            for action in record.metadata["actions"]
            if action["action"] == "qq_react" and action["status"] != "requested"
        ]
        assert action["status"] == (
            "rejected" if blocked else "failed" if mode == "failure" else "completed"
        )
        if mode == "failure":
            assert action["reason"] == failure
        if self_mention:
            assert any(
                action["action"] == "reply" and action["status"] == "rejected"
                for record in refs
                for action in record.metadata["actions"]
            )
        [entry] = timeline.query(
            TimelineQuery(
                event_type=EVENT_INNER_MONOLOGUE,
                metadata={"action_kind": "tool"},
            )
        )
        assert entry.visibility == VisibilityScope.PRIVATE and entry.content == monologue
        if reply:
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            assert await heart.seconds_until_next_beat() == 3
            clock.advance(timedelta(seconds=3))
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            assert len(planner_calls) == 3
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("friend", [True, False])
async def test_open_member_plans_in_private_window(tmp_path: Path, friend: bool) -> None:
    path = tmp_path / "test.db"
    clock = ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    recipient = ConversationKey(
        "qq",
        KEY.account_id,
        "private",
        "2100",
        None if friend else KEY.recipient_id,
    )
    stages: list[str] = []

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.organ_id == "planner"
            tools = {tool.name: tool for tool in request.tools}
            assert "qq_poke" in tools
            if not stages:
                assert "qq_open_private_chat" in tools
                stages.append("group")
                action = ToolCall("qq_open_private_chat", "open", {"user_id": "2100"})
            else:
                assert "qq_open_private_chat" not in tools and "qq_react" not in tools
                assert "mention_user_id" not in tools["reply"].parameters["properties"]
                assert "群成员" in request.prompt
                stages.append("private")
                action = ToolCall("stop", "stop", {})
            return OrganResponse("planner", "", tool_calls=(action,))

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=Identity.model_validate(
            {
                "facts": {"name": "测试", "birthday": "2026-11-24"},
                "user": {"name": "维护员"},
                "persona": {"immutable": "温和。"},
            }
        ),
        config=HeartbeatConfig(inner_monologue_enabled=False),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )

    async def verify(key: ConversationKey, user_id: str) -> str:
        assert (key, user_id) == (KEY, "2100")
        return "群成员"

    async def is_friend(user_id: str) -> bool:
        assert user_id == "2100"
        return friend

    async def send(_message: OutgoingMessage) -> str:
        pytest.fail("切换会话不需要发送")

    heart.attach_channel("qq", lambda _message: pytest.fail("切换会话不需要回复"))
    heart.set_inbox_route_filter(lambda key: key in {KEY, recipient})
    heart.enable_qq_actions(True)
    heart._navigation.qq_native = QQNativePlatform(
        send,
        verify,
        is_friend,
        heart._navigation.open_private,
        (),
    )
    try:
        heart.wake_up()
        heart._navigation.pending_entry = EnterPlatformConversation(
            PlatformConversationEntry(KEY, "测试群"),
            12,
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert heart._navigation.current and heart._navigation.current.key == recipient
        await heart.wait_for_thought()
        await heart.beat()
        assert stages == ["group", "private"]
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "stale",
        "disabled",
        "temporary",
        "unknown",
        "web",
        "revoked",
        "roleplay",
        "callback",
        "idle",
        "shared",
        "review",
    ],
)
async def test_direct_meme_admission_requires_current_source(env: MemoryEnv, case: str) -> None:
    store = InboxStore(env.database, env.clock)
    heart = env.build(
        heartbeat=HeartbeatConfig(
            roleplay_mode=case == "roleplay", chat_meme_lookup_enabled=case != "disabled"
        ),
        inbox_store=store,
    )
    key = KEY if case != "temporary" else ConversationKey("qq", "bot", "private", "person", "42")
    heart.attach_channel("qq", env.sent.append)
    heart.set_inbox_route_filter(lambda route: route == key and case != "revoked")
    source = replace(
        perception(key, "id", "合成词"),
        trust=TrustLevel.UNVERIFIED if case == "unknown" else TrustLevel.VERIFIED_CONTACT,
        channel="web" if case == "web" else "qq",
        components=(MessageComponent("card", 0, "示例"),) if case == "shared" else (),
    )
    row = store.add(source)
    assert row
    job = replace(
        _job(row),
        history_route=row.conversation,
        history_visibility=source.visibility,
        round_trace=_RoundTrace(1),
    )
    if case in {"idle", "callback"}:
        job = replace(
            job, target_candidates=(), subagent_callback_text="完成" if case == "callback" else ""
        )
    elif case == "missing":
        target = job.target_candidates[0]
        assert source.route
        missing = replace(source, route=replace(source.route, message_id="absent"))
        job = replace(job, target_candidates=(replace(target, perception=missing),))
    elif case == "stale":
        target = job.target_candidates[0]
        record = target.record.model_copy(
            update={"metadata": {**target.record.metadata, "inbox_message_id": 9999}}
        )
        job = replace(job, target_candidates=(replace(target, record=record),))
    grants = await resolve_planning_permissions(
        heart._conversation.planning, job, "再审" if case == "review" else ""
    )
    expected = case in {"shared", "review"}
    assert grants.options.query_meme == expected
    assert ("meme" in grants.options.chat_operations) == expected
    assert ("query_meme" in {tool.name for tool in grants.tools}) == expected
    if expected:
        assert "create_reminder" not in grants.options.chat_operations
        return
    if case in {"stale", "disabled"}:
        assert "groups" in grants.options.chat_operations
    read = AsyncMock()
    for forged in (
        ToolCall("query_meme", "forged", {"keyword": "83"}),
        ToolCall("chat_lookup", "legacy", {"operation": " meme ", "text": "83"}),
    ):
        await dispatch_planner_tools(
            OrganRequest("planner", "当前输入"),
            grants.tools,
            AsyncMock(return_value=OrganResponse("planner", "", tool_calls=(forged,))),
            PlannerOperations(retrieve=AsyncMock(), query_meme=read, chat_lookup=read),
        )
    read.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("delegation", ["off", "sync", "async"])
@pytest.mark.parametrize("deferred", [True, False])
@pytest.mark.parametrize("private", [True, False])
@pytest.mark.parametrize("enabled,mirror", [(True, False), (True, True), (False, True)])
async def test_direct_meme_scope_with_delegation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    delegation: str,
    deferred: bool,
    private: bool,
    enabled: bool,
    mirror: bool,
) -> None:
    from tests.heartbeat.test_main_loop import make_identity

    clock = ManualClock(NOW)
    path = tmp_path / "chat.db"
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "halt.json", clock)
    captured: list[OrganRequest] = []

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            captured.append(request)
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))

    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=make_identity(),
        config=HeartbeatConfig(
            planner_subagent_enabled=delegation != "off",
            planner_subagent_async_enabled=delegation == "async",
            planner_deferred_tools_enabled=deferred,
            message_debounce_mode="off",
            chat_meme_lookup_enabled=enabled,
        ),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    key = ConversationKey("qq", "42", "private" if private else "group", "30")
    heart.attach_channel("qq", lambda _: pytest.fail("unexpected send"))
    heart.set_inbox_route_filter(lambda route: route == key)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    chat = heart._conversation.chat_plugins
    assert chat
    chat._meme_catalog.configure(mirror, False)
    reader = AsyncMock()
    monkeypatch.setattr(chat, "lookup_meme_entry", reader)
    try:
        heart.wake_up()
        direct = {tool.name: tool for tool in heart.planner_tool_definitions()}
        assert ("query_meme" in direct) == enabled
        for mode in ("subagent", "lobby", "qq_group", "qq_private"):
            assert all(t.name != "query_meme" for t in heart.planner_tool_definitions(mode))
        row = store.add(
            replace(
                perception(key, "123", "83 元"),
                sender_id="30",
                trust=TrustLevel.VERIFIED_CONTACT,
                visibility=VisibilityScope.PRIVATE if private else VisibilityScope.GROUP,
            )
        )
        assert row
        heart._submit_inbox([row])
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        [request] = captured
        tools = {tool.name: tool for tool in request.tools}
        assert ("subagent" in tools) == (delegation != "off")
        assert ("subagent_status" in tools) == (delegation == "async")
        assert ("chat_lookup" in tools) == (delegation == "off" and not deferred)
        assert ("query_meme" in tools) == enabled
        assert request.system_context.count(MEME_GUIDANCE) == int(enabled)
        if enabled:
            assert tools["query_meme"] == direct["query_meme"]
        elif "chat_lookup" in tools:
            assert "meme" not in tools["chat_lookup"].parameters["properties"]["operation"]["enum"]
        reader.assert_not_awaited()
    finally:
        await heart.shut_down()
        timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("notes", [False, True])
@pytest.mark.parametrize("delegated", [False, True])
async def test_inspection_matches_authorized_direct_or_child_tools(
    tmp_path: Path, delegated: bool, notes: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alembic import command

    from aureus.common.write_queue import DatabaseWriteQueue
    from aureus.core.migrations import _alembic_config
    from aureus.heartbeat.session_notes import SessionSettingsStore
    from tests.heartbeat.test_main_loop import make_identity

    path = tmp_path / "test.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    clock = ManualClock(NOW)
    store, timeline = InboxStore(path, clock), TimelineDatabase(path, clock)
    timeline.open()
    stop = EmergencyStop(tmp_path / "halt.json", clock)

    class Organs:
        async def call(self, request: OrganRequest) -> OrganResponse:
            task = request.context["task"]
            seen.append(task)
            if task == "reply":
                assert MEME_HEADING not in dialogue_text(request)
                assert "仅子代理取得" not in dialogue_text(request)
                return OrganResponse("replyer", "收到。")
            names = {tool.name: tool for tool in request.tools}
            assert ("query_meme" in names) == (task == "plan")
            if delegated and task == "plan":
                assert "chat_lookup" not in names
                if not request.tool_history:
                    return OrganResponse(
                        "planner",
                        "",
                        tool_calls=(ToolCall("subagent", "task", {"task": "核对工具"}),),
                    )
                return OrganResponse(
                    "planner",
                    "",
                    tool_calls=(ToolCall("reply", "reply", {"monologue": "简单回应"}),),
                )
            else:
                assert ("manage_session_notes" in names) == notes
                assert "read_merged_forward" in names
                forward = names["read_merged_forward"].parameters["properties"]["path"]
                assert forward == directory["read_merged_forward"].parameters["properties"]["path"]
                assert forward["maxItems"] == 5 and forward["items"]["minimum"] == 1
                actions = names["chat_lookup"].parameters["properties"]["operation"]["enum"]
                advertised = directory["chat_lookup"].parameters["properties"]["operation"]["enum"]
                assert "meme" in actions and set(actions) <= set(advertised)
                if task == "subagent":
                    if not request.tool_history:
                        lookup = ToolCall(
                            "chat_lookup", "child-read", {"operation": "meme", "text": "合成词"}
                        )
                        return OrganResponse("planner", "", tool_calls=(lookup,))
                    assert "仅子代理取得" in request.tool_history[-1].results[0].content
                    return OrganResponse("planner", "已核对")
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "done", {}),))

    config = HeartbeatConfig(
        planner_subagent_enabled=delegated,
        session_notes_enabled=notes,
        planner_subagent_async_enabled=False,
        planner_deferred_tools_enabled=False,
        message_debounce_mode="off",
        chat_meme_lookup_enabled=True,
        chat_meme_glossary={"合成词": "仅子代理取得"},
    )
    writer = DatabaseWriteQueue(path)
    heart = Heartbeat(
        clock=clock,
        timeline=timeline,
        organs=Organs(),
        identity=make_identity(),
        config=config,
        session_settings=SessionSettingsStore(path, clock, config, writer, timeline),
        permissions=PermissionChecker(stop),
        emergency_stop=stop,
        inbox_store=store,
    )
    delivered: list[OutgoingMessage] = []
    heart.attach_channel("qq", delivered.append)
    key = ConversationKey("qq", "42", "group", "30")
    heart.set_inbox_route_filter(lambda route: route == key)
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    heart.wake_up()
    chat = heart._conversation.chat_plugins
    assert chat
    original = store.add(
        replace(perception(key, "1", "synthetic"), trust=TrustLevel.VERIFIED_CONTACT)
    )
    assert original
    seen: list[str] = []
    try:
        with monkeypatch.context() as patch:
            patch.setattr(chat, "permitted", lambda _: pytest.fail("inspection read a chat"))
            direct = {tool.name: tool for tool in heart.planner_tool_definitions()}
            child = {tool.name: tool for tool in heart.planner_tool_definitions("subagent")}
        directory = child if delegated else direct
        assert ("manage_session_notes" in directory) == notes
        assert "chat_lookup" in directory and "read_merged_forward" in direct
        assert ("chat_lookup" in direct) != delegated
        assert bool(child) == delegated

        heart._submit_inbox([original])
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        assert seen == (
            ["plan", "subagent", "subagent", "plan", "reply"] if delegated else ["plan"]
        )
        assert len(delivered) == int(delegated)
        heart.set_inbox_route_filter(lambda _: False)
        assert not chat.operations(original.perception, writable=True)
    finally:
        await heart.shut_down()
        timeline.close()
        writer.close()
