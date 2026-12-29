"""focus 审阅在关闭和急停时遵守后台任务生命周期。"""

import asyncio
import json
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest

from aureus.common import AureusPaths, ManualClock
from aureus.heartbeat import Heartbeat, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_NIGHTLY_REFLECTION
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxMessage, InboxStore
from aureus.heartbeat.memory_clear import clear_working_memory
from aureus.heartbeat.planner_tool_activity import make_record_tool
from aureus.heartbeat.pseudo_cli import ViewportPage
from aureus.heartbeat.qq_native_actions import QQNativeResult
from aureus.organs import OrganRequest, OrganResponse, ToolCall
from aureus.timeline import ActorType, VisibilityScope
from aureus.timeline.focus_memory import TOOL_PROJECTION
from tests.database_fixtures import prepare_test_database
from tests.heartbeat.test_interaction_journey import _lin, _open, _Space
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig
from tests.heartbeat.test_memory_journey_upgrade import _START
from tests.heartbeat.test_recall_flow import MemoryEnv
from tests.prompt_assertions import dialogue_text, selected_memory


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["shutdown", "halt", "external_halt"])
async def test_focus_review_is_deduplicated_and_cancelled(tmp_path: Path, stop: str) -> None:
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    calls: list[OrganRequest] = []

    class SlowFocus(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "working_memory_focus"
            calls.append(request)
            entered.set()
            try:
                await asyncio.Future[None]()
            finally:
                cancelled.set()
            raise AssertionError("审阅器官应随心跳停止")

    rig = make_rig([], tmp_path, None, organs=SlowFocus(None))
    heart = rig.heartbeat
    heart.update_available_organs(frozenset({"focus"}))
    record = await rig.timeline.async_append(
        "message", "一条待审消息", ActorType.PERSON, visibility=VisibilityScope.PRIVATE
    )
    page = ViewportPage("测试会话", 0, 1, False, False, 0, None, (record,))
    try:
        heart._navigation.pages.review_page(page)
        await asyncio.wait_for(entered.wait(), timeout=1)
        heart._navigation.pages.review_page(page)
        assert len(heart._focus_tasks) == 1
        if stop == "shutdown":
            await heart.shut_down()
        else:
            if stop == "halt":
                heart.halt("测试急停")
            else:
                heart._emergency_stop.engage("测试外部急停")
            await heart.beat()
        assert cancelled.is_set()
        assert len(calls) == 1
        assert not heart._focus_tasks
        assert not heart._navigation.pages._focus_review_ids
        assert heart.focus_memory_store.unseen([record.id]) == [record.id]
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_review_pages_with_same_id_and_different_sources(tmp_path: Path) -> None:
    seen: list[str] = []
    release = asyncio.Event()

    class SlowFocus(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            [item] = json.loads(request.prompt)["messages"]
            seen.append(item["source_kind"])
            await release.wait()
            return OrganResponse(request.organ_id, '{"items": []}')

    rig = make_rig([], tmp_path, None, organs=SlowFocus(None))
    heart = rig.heartbeat
    heart.update_available_organs(frozenset({"focus"}))
    record = await rig.timeline.async_append("message", "本地消息", ActorType.PERSON)
    page = ViewportPage("本地", 0, 1, False, False, 0, None, (record,))
    inbox_record = record.model_copy(
        update={"metadata": {"source_kind": "inbox"}, "content": "群消息"}
    )
    inbox_page = replace(page, scope_label="群", messages=(inbox_record,))
    try:
        for view in (page, inbox_page, inbox_page):
            heart._navigation.pages.review_page(view)
        assert len(heart._focus_tasks) == 2
        release.set()
        await asyncio.gather(*heart._focus_tasks)
        assert sorted(seen) == ["inbox", "timeline"]
        assert not heart._navigation.pages._focus_review_ids
    finally:
        release.set()
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


_PRIVATE = "私聊约定周五试车"
_WITHDRAWN = "已选后撤回的路线说明"
_UNSEEN = "撤回前尚未入选的路线说明"
_ROLLING = "上周把踏板修好了"
_NOTE = "我该先问问周五是否方便"
_RESULT = "已确认给好友点赞三次"
_AUDIT = "审计副本声称送达"


def _private(inbox: InboxStore, sender: str, text: str, *, owner: bool = False) -> InboxMessage:
    row = inbox.add(
        Perception(
            "qq",
            sender,
            text,
            VisibilityScope.USER_ONLY if owner else VisibilityScope.PRIVATE,
            TrustLevel.VERIFIED_USER if owner else TrustLevel.VERIFIED_CONTACT,
            route=MessageRoute("1000", "private", sender, f"dm-{sender}"),
        ),
        sender_name="Lin" if sender == "2000" else "Rui",
    )
    assert row
    return row


async def _admit_memory(
    env: MemoryEnv, heart: Heartbeat, inbox: InboxStore, state: str
) -> tuple[int, int]:
    heart.set_inbox_route_filter(lambda _: True)
    env.people.ensure_user("Rui", [("terminal", "local"), ("qq", "3000")])
    private = _private(inbox, "2000", _PRIVATE)
    recalled = _lin(inbox, "4000", "recalled", _WITHDRAWN)
    unseen = _lin(inbox, "4000", "unseen", _UNSEEN)
    inbox.mark_read([private.id, recalled.id, unseen.id])
    focus = heart._focus_memory
    for original in (private, recalled):
        await focus.record_rule_items(
            [inbox_message_to_record(original)], reason="试车", scope_label="试车", now=_START
        )
    revision = inbox.global_history_revision()
    env.timeline.append(
        "working_memory_summary",
        _ROLLING,
        ActorType.ME,
        metadata={
            "source": "focus",
            "activity_projection": TOOL_PROJECTION,
            "revision": inbox.working_memory_revision(),
            "public_revision": revision,
        },
    )
    for key in ("recalled", "unseen"):
        inbox.mark_recalled(recalled.conversation, key)
    assert revision < inbox.global_history_revision()
    await focus.record_rule_items(
        [inbox_message_to_record(unseen)], reason="过期候选", scope_label="试车", now=_START
    )
    source = env.timeline.append("diary_written", "今天修好了车灯", ActorType.ME)
    evidence = next(
        item
        for item in heart._reflection._material().select(_START, 24)
        if item.key == f"timeline:{source.id}"
    )
    env.timeline.append(
        EVENT_NIGHTLY_REFLECTION,
        _NOTE,
        ActorType.ME,
        metadata={"evidence": {evidence.key: evidence.version if state != "stale" else "old"}},
    )
    heart._reflection.restore()
    record = partial(heart._conversation.planning._record_tool_activity, "试车")
    await make_record_tool(record, "qq_send_like", {})(
        "completed", _AUDIT, evidence=QQNativeResult("completed", _RESULT, user_id="2000")
    )
    await make_record_tool(record, "query_memory", {})("completed", _AUDIT)
    if state == "clear":
        cleared = await clear_working_memory(
            heart, private.perception, before_id=private.id + 1, hard=True
        )
        assert private.id in cleared
    return private.id, recalled.id


@pytest.mark.asyncio
@pytest.mark.parametrize("scene", ["private", "group", "lobby", "space"])
@pytest.mark.parametrize("state", ["current", "stale", "clear"])
async def test_acquired_memory_is_shared_across_destinations(
    tmp_path: Path, scene: str, state: str
) -> None:
    paths = AureusPaths(tmp_path)
    prepare_test_database(paths, ManualClock(_START))
    async with _open(paths.data_dir, _START) as (env, heart, inbox):
        original_ids = await _admit_memory(env, heart, inbox, state)
        requests: list[OrganRequest] = []

        async def dispatch(request: OrganRequest) -> OrganResponse:
            requests.append(request)
            if request.organ_id == "replyer":
                return OrganResponse("replyer", "请检查车灯")
            if scene == "space" and not request.tool_history:
                call = ToolCall("qzone_browse_feeds", "browse", {"limit": 1})
            elif scene == "space" and len(request.tool_history) == 1:
                call = ToolCall("qzone_comment", "post", {"feed_id": "rover", "intent": "分享建议"})
            elif scene in {"group", "private"}:
                [target] = request.context["in_reply_to_inbox_ids"]
                call = ToolCall(
                    "reply", "reply", {"target_record_id": target, "monologue": "建议检查车灯"}
                )
            else:
                call = ToolCall("stop", "rest", {})
            return OrganResponse("planner", "", tool_calls=(call,))

        env.organs.call = dispatch
        space = _Space(env, heart) if scene == "space" else None
        if space:
            await heart._maybe_visit_qzone()
            expected = ["qzone_visit", "qzone_visit", "reply", "qzone_visit"]
        else:
            if scene == "lobby":
                heart._navigation.open_lobby("回顾建议")
                expected = ["lobby"]
            else:
                question = "试车前需要检查什么？"
                row = (
                    _private(inbox, "3000", question, owner=True)
                    if scene == "private"
                    else _lin(inbox, "5000", "ask", question)
                )
                heart.on_inbox_message(row)
                expected = ["plan", "reply"]
            await heart.beat()
        await heart.wait_for_thought()
        assert [r.context["task"] for r in requests] == expected
        if space:
            assert [name for name, _ in space.calls] == ["get_qzone_feeds", "comment_qzone"]
        for request in requests:
            text = dialogue_text(request)
            assert _UNSEEN not in text and _AUDIT not in text
            assert (_NOTE in text) == (state != "stale")
            # D433 preserves unrelated self-activity and separately supported reflections.
            assert text.count(_RESULT) == 1 and "user_id=2000" in text
            assert "query_memory -> 已调用：结果未知" in text
            for marker in (_PRIVATE, _WITHDRAWN, _ROLLING):
                assert text.count(marker) == int(state != "clear")
            if state != "clear":
                focus = selected_memory(request)
                assert [(row["source_kind"], row["record_id"]) for row in focus.rows[:2]] == [
                    ("inbox", key) for key in original_ids
                ]
        assert not env.sent
