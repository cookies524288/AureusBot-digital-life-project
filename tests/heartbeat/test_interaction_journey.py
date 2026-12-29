"""D500 joint journey with real inbox, timeline, transport boundary and memory reopen."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from aureus.common import AureusPaths, BudgetCalendar, ManualClock, QQConfig
from aureus.common.config import QzoneConfig
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.events import (
    EVENT_NIGHTLY_REFLECTION,
    EVENT_QZONE_ACTION,
    EVENT_QZONE_FEED_READ,
)
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.qzone_operations import QzoneOperations
from aureus.heartbeat.qzone_platform import QzonePlatform
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from tests.database_fixtures import prepare_test_database
from tests.heartbeat.test_memory_journey_upgrade import _GROUP, _NEXT_GROUP, _START, _extract
from tests.heartbeat.test_qzone_threads import comment
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.heartbeat.test_residence import finish_round, immediate_config
from tests.prompt_assertions import dialogue_text, selected_memory

_FAULT = "小车转向卡住了，小车周六测试"
_POST = "小车转向机构修好了"
_COMMENT = "试试新轮胎"
_QUESTION = "谁发的动态，谁评论了？你做过什么，有哪些还不确定？测试改到哪天？"
_SUMMARY = (
    "Lin 的小车转向卡住，原定周六测试。Lin 发帖说转向已修好，Rui 评论试试新轮胎。"
    "我点赞成功，平台未确认定向回复。"
)


def _page(request: OrganRequest) -> str:
    text = dialogue_text(request)
    assert text.count("【当前页面信息】") == 1
    return text.split("【当前页面信息】")[1].split("【本轮触发原因】")[0]


def _lin(inbox: InboxStore, group: str, message: str, text: str) -> InboxMessage:
    incoming = inbox.add(
        Perception(
            "qq",
            "2000",
            text,
            VisibilityScope.GROUP,
            TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("1000", "group", group, message),
            mentioned=True,
        ),
        sender_name="Lin",
        conversation_name="小车组" if group == "4000" else "维修组",
    )
    assert incoming is not None
    return incoming


@asynccontextmanager
async def _open(
    path: Path, now: datetime
) -> AsyncIterator[tuple[MemoryEnv, Heartbeat, InboxStore]]:
    env = MemoryEnv(path)
    env.calendar = BudgetCalendar(UTC)
    env.clock.advance(now - env.clock.now())
    inbox = InboxStore(env.database, env.clock)
    heart = env.build(
        heartbeat=immediate_config(
            viewport_page_size=10,
            working_memory_capacity=5,
            working_memory_retain=2,
            impulse_arbiter_enabled=False,
            planner_deferred_tools_enabled=False,
        ),
        inbox_store=inbox,
    )
    heart.attach_channel("qq", env.sent.append, confirms_delivery=True)
    heart.set_inbox_route_filter(lambda key: key in (_GROUP, _NEXT_GROUP))
    heart.update_available_organs(frozenset({"planner", "replyer"}))
    try:
        yield env, heart, inbox
    finally:
        await heart.shut_down()
        for store in (env.index, env.findings, env.people, env.timeline):
            store.close()


class _Space:
    def __init__(self, env: MemoryEnv, heart: Heartbeat) -> None:
        self.observed = env.clock.now()
        self.published = self.observed - timedelta(minutes=45)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.delayed = False
        self.platform = QzonePlatform(
            env.database,
            QzoneConfig(post_enabled=False),
            QQConfig(account_id="1000"),
            env.timeline,
            env.clock,
            env.calendar,
            heart._permissions,
            env.people,
            QzoneOperations(lambda: True, self.call, self.profile, ()),
        )
        heart.attach_qzone(self.platform)

    async def profile(self, account: str, times: int) -> None:
        pytest.fail("Unexpected profile like")

    async def call(self, operation: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((operation, params))
        if operation == "get_qzone_feeds":
            if self.delayed:
                self.entered.set()
                await self.release.wait()
                return {"feeds": [{"tid": "late", "uin": 3000, "content": "已失效的动态"}]}
            return {
                "feeds": [
                    {
                        "tid": "rover",
                        "uin": 2000,
                        "nickname": "Lin",
                        "content": _POST,
                        "time": int(self.published.timestamp()),
                        "comments": [comment(7, 3000, _COMMENT, name="Rui")],
                    }
                ],
                "has_more": False,
            }
        if operation == "like_qzone":
            return {}
        assert operation == "comment_qzone"
        return {"parent_comment_id": "wrong", "parent_comment_uin": 3000}


async def _visit(env: MemoryEnv, heart: Heartbeat, inbox: InboxStore) -> None:
    entry = _lin(inbox, "4000", "first", _FAULT)
    await heart._focus_memory.record_rule_items(
        [inbox_message_to_record(entry)], reason="约定", scope_label="小车组", now=env.clock.now()
    )
    space = _Space(env, heart)
    history: list[str] = []
    target = ""

    async def plan(request: OrganRequest) -> OrganResponse:
        nonlocal target
        task = request.context["task"]
        page = _page(request)
        names = {tool.name for tool in request.tools}
        history.append(task)
        if task == "plan":
            assert "小车组" in page and _FAULT in page
            call = ToolCall("leave_conversation", "exit", {})
        elif task == "lobby":
            assert "大厅" in page and _FAULT not in page
            if history.count("lobby") == 1:
                assert _FAULT in request.prompt
                call = ToolCall("visit_qzone", "visit", {})
            else:
                rows = selected_memory(request).rows
                assert [
                    row["sender_id"] for row in rows if row["content"] in (_POST, _COMMENT)
                ] == ["2000", "3000"]
                assert [row["status"] for row in rows if "status" in row] == [
                    "confirmed",
                    "unconfirmed",
                ]
                assert "平台未确认" in request.prompt and "定向回复" in request.prompt
                call = ToolCall("stop", "rest", {})
        elif task == "reply":
            assert f"[锁定目标] feed_id=rover，message_id={target}" in page
            assert _POST in page and _COMMENT in page
            assert _FAULT in dialogue_text(request) and not names
            return OrganResponse("replyer", "轮胎也查一下吧")
        else:
            assert task == "qzone_visit" and _FAULT in request.prompt
            snap = heart.pseudo_cli_snapshot()
            assert snap and snap.page_kind == "qzone" and snap.body_text in page
            assert "query_memory" not in names and "reply" not in names
            match len(request.tool_history):
                case 0:
                    assert "入口" in page and "feed_id=rover" not in page
                    call = ToolCall("qzone_browse_feeds", "read", {"limit": 1})
                case 1:
                    assert (
                        f"feed_id=rover | Lin（2000） | 我于 {space.observed.isoformat()} 看到"
                        in page
                    )
                    assert f"{space.published.isoformat()} 发布 | {_POST}" in page
                    [target] = re.findall(r"评论 message_id=(\S+) \| Rui（3000） → 2000", page)
                    assert f"定向回复 {target}" in page and "没有更多" in page
                    call = ToolCall("qzone_like", "like", {"feed_id": "rover"})
                case 2:
                    assert (
                        "已点赞" in page
                        and "确认点赞" in request.tool_history[-1].results[0].content
                    )
                    call = ToolCall(
                        "qzone_reply",
                        "answer",
                        {"feed_id": "rover", "message_id": target, "intent": "建议检查轮胎"},
                    )
                case 3:
                    assert "平台未确认定向回复" in page and "已回复" not in page
                    call = ToolCall("stop", "done", {})
                case _:
                    pytest.fail("Unexpected space call")
        assert call.name in names
        return OrganResponse("planner", "", tool_calls=(call,))

    env.organs.call = plan
    heart.on_inbox_message(entry)
    for _ in range(5):
        await heart.beat()
        await heart.wait_for_thought()
    assert history == [
        "plan",
        "lobby",
        "qzone_visit",
        "qzone_visit",
        "qzone_visit",
        "reply",
        "qzone_visit",
        "lobby",
    ]
    assert [action for action, _ in space.calls] == [
        "get_qzone_feeds",
        "like_qzone",
        "comment_qzone",
    ]
    assert space.calls[-1][1] == {
        "tid": "rover",
        "target_uin": 2000,
        "comment_id": "7",
        "comment_uin": 3000,
        "content": "轮胎也查一下吧",
    }
    post, reply = env.records(EVENT_QZONE_FEED_READ)
    assert post.metadata["published_at"] == space.published.isoformat()
    assert post.metadata["observed_at"] == space.observed.isoformat()
    assert reply.metadata["message_id"] == target and reply.metadata["published_at"] is None
    actions = env.records(EVENT_QZONE_ACTION)
    assert [(row.metadata["action"], row.metadata["outcome"]) for row in actions] == [
        ("browse", "success"),
        ("like", "success"),
        ("comment", "failed"),
    ]
    assert not env.sent


async def _ask(
    env: MemoryEnv, heart: Heartbeat, inbox: InboxStore, *, tomorrow: bool
) -> InboxMessage:
    for i in range(10):
        mid = f"old-{tomorrow}-{i}"
        item = _lin(inbox, "5000", mid, f"维修工具 {mid}")
        inbox.mark_read([item.id])
    entry = _lin(inbox, "5000", f"ask-{tomorrow}", _QUESTION)
    requests: list[OrganRequest] = []

    async def plan(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        page = _page(request)
        text = dialogue_text(request)
        assert "维修组" in page and "小车组" not in page
        assert "Lin" in page and _QUESTION in page
        if tomorrow:
            assert f"[滚动摘要] {_SUMMARY}" in text
        else:
            assert all(item in text for item in (_FAULT, _POST, _COMMENT, "Rui", "平台未确认"))
        tools = {tool.name for tool in request.tools}
        assert not {"qzone_reply", "qzone_like"} & tools
        if request.organ_id == "replyer":
            locked = page.split("[本轮锁定回复的目标消息]")[1]
            assert "[页外原文]" in locked and locked.count(_QUESTION) == 1
            # Tomorrow's earlier page contains yesterday's identical question under another ID.
            assert page.count(_QUESTION) == 1 + int(tomorrow)
            assert page.count(f"[来信编号 m{entry.id}]") == 1
            assert f"[来信编号 m{entry.id}]" in locked and f"维修工具 old-{tomorrow}-0" in page
            assert "target_record_id" not in page and not tools
            if tomorrow:
                assert "小车改到周日测试" in text
            [tag] = set(re.findall(r"reply_review_[0-9a-f]{32}", request.prompt))
            return OrganResponse("replyer", f"<{tag}>没话可说</{tag}>")
        assert list(request.context["in_reply_to_inbox_ids"]) == [entry.id]
        assert f"本轮来信记录序号：{entry.id}。" in page
        if len(requests) == 1:
            assert "[本轮未在当前页显示的来信]" not in page
            calls = (ToolCall("scroll_page", "back", {"direction": "older"}),)
        elif len(requests) == 2:
            assert "[本轮未在当前页显示的来信]" in page
            calls = (ToolCall("query_memory", "like", {"kind": "lived", "keywords": ["点赞"]}),)
            if tomorrow:
                calls += (ToolCall("query_memory", "date", {"keywords": ["测试"]}),)
        elif len(requests) == 3:
            assert _page(requests[1]) == page
            assert [step.calls[0].call_id for step in request.tool_history] == ["back", "like"]
            results = request.tool_history[-1].results
            assert _POST in results[0].content and "Lin" in results[0].content
            assert "定向回复" not in results[0].content
            if tomorrow:
                assert "周日" in results[1].content and "周六" not in results[1].content
                assert "summary_facts/" in results[1].content
            calls = (
                ToolCall(
                    "reply",
                    "draft",
                    {"target_record_id": entry.id, "monologue": "说明还有待确认的事"},
                ),
            )
        else:
            calls = (ToolCall("stop", "rest", {}),)
        assert all(call.name in tools for call in calls)
        return OrganResponse("planner", "", tool_calls=calls)

    env.index_more()
    env.organs.call = plan
    heart.on_inbox_message(entry)
    await finish_round(heart)
    assert [r.context["task"] for r in requests[:4]] == ["plan", "plan", "plan", "reply"]
    assert not env.sent
    return entry


async def _summarize(env: MemoryEnv, heart: Heartbeat) -> None:
    for _ in range(2):
        env.clock.advance(timedelta(minutes=1))
        neutral = env.timeline.append("message", "今日晴", ActorType.USER)
        await heart._focus_memory.record_rule_items(
            [neutral], reason="观察", scope_label="web", now=env.clock.now()
        )

    async def roll(request: OrganRequest) -> OrganResponse:
        assert request.context["task"] == "working_memory_summary"
        rows = json.loads(request.prompt)["经历"]
        assert [row["status"] for row in rows if "status" in row] == ["confirmed", "unconfirmed"]
        assert all(
            item in request.prompt for item in (_FAULT, _POST, _COMMENT, "Rui", "平台未确认")
        )
        return OrganResponse(request.organ_id, _SUMMARY)

    env.organs.call = roll
    heart.update_available_organs(frozenset({"planner", "replyer", "utils"}))
    await heart._summarize_focus_memory()
    assert heart._focus_compaction_task
    await heart._focus_compaction_task
    snapshot = await heart._focus_memory.snapshot()
    assert snapshot.rolling_text == _SUMMARY and len(snapshot.groups) == 2
    assert _POST not in str(snapshot.rows)


async def _late_visit(
    env: MemoryEnv, heart: Heartbeat, entry: InboxMessage, *, clear: bool
) -> None:
    space = _Space(env, heart)
    space.delayed = True
    requests: list[OrganRequest] = []

    async def read(request: OrganRequest) -> OrganResponse:
        requests.append(request)
        assert request.context["task"] == "qzone_visit" and "入口" in _page(request)
        return OrganResponse(
            "planner", "", tool_calls=(ToolCall("qzone_browse_feeds", "late", {"limit": 1}),)
        )

    env.organs.call = read
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    await heart._maybe_visit_qzone()
    assert heart._thought and heart._thought.task.get_name() == "aureus-qzone-visit"
    try:
        await asyncio.wait_for(space.entered.wait(), timeout=5)
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot and snapshot.request and snapshot.page_kind == "qzone"
        assert _SUMMARY in snapshot.model_context_text
        if clear:
            cleared = await clear_working_memory(
                heart, entry.perception, before_id=entry.id + 1, hard=True
            )
            assert entry.id in cleared
        else:
            space.platform.config = space.platform.config.model_copy(
                update={"browse_enabled": False}
            )
        retired = heart.pseudo_cli_snapshot()
        if clear:
            assert retired is None
        else:
            assert retired and retired.request is None and not retired.model_context_text
    finally:
        space.release.set()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()
    current = heart.pseudo_cli_snapshot()
    if clear:
        assert current is None
    else:
        assert current and current.request is None and current.page_kind != "qzone"
        assert "已失效的动态" not in current.full_screen_text and not current.model_context_text
    assert len(requests) == 1 and len(space.calls) == 1
    assert [row.content for row in env.records(EVENT_QZONE_FEED_READ)] == [_POST, _COMMENT]
    assert len(env.records(EVENT_QZONE_ACTION)) == 3 and not env.sent
    active = await heart._focus_memory.snapshot()
    assert "已失效的动态" not in str(active.rows)
    if clear:
        assert not active.rows and not active.rolling_text
    else:
        assert active.rolling_text == _SUMMARY


@pytest.mark.asyncio
async def test_chat_space_lobby_other_group_and_restart(tmp_path: Path) -> None:
    paths = AureusPaths(tmp_path)
    prepare_test_database(paths, ManualClock(_START))
    async with _open(paths.data_dir, _START) as (env, heart, inbox):
        await _visit(env, heart, inbox)
        await _ask(env, heart, inbox, tomorrow=False)
        await _summarize(env, heart)
        correction = _lin(inbox, "4000", "correction", "小车改到周日测试")
        inbox.mark_read([correction.id])
        await _extract(env, inbox, env.index)
    async with _open(paths.data_dir, _START + timedelta(days=1)) as (env, heart, inbox):
        question = await _ask(env, heart, inbox, tomorrow=True)
        assert not env.index.search(["回复"], (), 8, kind="lived")
        await _late_visit(env, heart, question, clear=False)
        await _late_visit(env, heart, question, clear=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("scene", ["lobby", "qzone_visit", "reply"])
async def test_expired_reflection_stops_pending_action(tmp_path: Path, scene: str) -> None:
    paths = AureusPaths(tmp_path)
    prepare_test_database(paths, ManualClock(_START))
    async with _open(paths.data_dir, _START) as (env, heart, _):
        space = _Space(env, heart)
        note = env.timeline.append(
            EVENT_NIGHTLY_REFLECTION, "应留意转向器", ActorType.ME, metadata={"source_ids": []}
        )
        heart._reflection.restore()
        requests: list[str] = []

        async def expire(request: OrganRequest) -> OrganResponse:
            task = request.context["task"]
            requests.append(task)
            assert note.content in dialogue_text(request)
            if task == scene:
                env.clock.advance(
                    timedelta(hours=heart._config.reflection_lookback_hours, minutes=1)
                )
                assert not await heart._reflection.snapshot_current(note.id)
            if task == "reply":
                return OrganResponse("replyer", "请检查转向器")
            if task == "lobby":
                action = ToolCall("visit_qzone", "visit", {})
            elif not request.tool_history:
                action = ToolCall("qzone_browse_feeds", "browse", {"limit": 1})
            else:
                action = ToolCall(
                    "qzone_comment", "post", {"feed_id": "rover", "intent": "分享建议"}
                )
            return OrganResponse("planner", "", tool_calls=(action,))

        env.organs.call = expire
        if scene == "lobby":
            heart._navigation.open_lobby("回顾建议")
            await finish_round(heart)
            assert not heart._navigation.pending_lobby_action
            assert not heart._thought or heart._thought.task.get_name() != "aureus-qzone-visit"
        else:
            await heart._maybe_visit_qzone()
            await heart.wait_for_thought()
            await heart._collect_finished_thought()
        assert requests == (
            ["qzone_visit", "qzone_visit", "reply"] if scene == "reply" else [scene]
        )
        assert [action for action, _ in space.calls] == (
            ["get_qzone_feeds"] if scene == "reply" else []
        )
        assert not env.sent
