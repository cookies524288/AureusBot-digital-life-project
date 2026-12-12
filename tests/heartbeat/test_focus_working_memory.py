"""D345 精选工作记忆的筛选、压缩与模型路由。"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import ManualClock
from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.heartbeat_rounds import is_focus_rule_record
from aureus.heartbeat.perception import MessageComponent, MessageRoute, Perception, TrustLevel
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall
from aureus.organs.topology import BUILTIN_ORGANS, resolve_task_organ
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def test_focus_route_uses_first_configured_organ() -> None:
    assert "focus" in BUILTIN_ORGANS
    task = "working_memory_focus"
    assert resolve_task_organ("focus", task, {"focus", "fast_model", "utils"}) == "focus"
    assert resolve_task_organ("focus", task, {"fast_model", "utils"}) == "fast_model"
    assert resolve_task_organ("focus", task, {"utils"}) == "utils"


@pytest.mark.asyncio
async def test_focus_selects_unseen_ids_without_rewriting_source(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    calls: list[list[int]] = []
    try:
        sent = timeline.append("message", "已送达的回复", ActorType.ME)
        important = timeline.append("message", "周五见面", ActorType.USER)
        await focus.record_rule_items((sent, sent), reason="送达", scope_label="旧会话", now=NOW)
        assert [item["record_id"] for item in store.items()] == [sent.id]

        async def select(request: OrganRequest) -> OrganResponse:
            calls.append([row["id"] for row in json.loads(request.prompt)["messages"]])
            suggestion = (
                "无效 JSON"
                if len(calls) == 1
                else "精选结果如下：\n```json\n"
                + json.dumps(
                    {
                        "items": [
                            {"id": important.id, "why": "约定" * 20},
                            {"id": 9999, "why": "虚构"},
                        ]
                    }
                )
                + "\n```"
            )
            return OrganResponse(request.organ_id, suggestion)

        for now in (NOW, NOW, NOW + timedelta(minutes=5), NOW + timedelta(minutes=5)):
            await focus.select_page(
                (sent, important),
                scope_label="新会话",
                user_name="阿明",
                timezone=UTC,
                preference=ModelPreference.PREFERRED,
                now=now,
                call=select,
            )
        assert calls == [[important.id], [important.id]]
        assert "无效" in caplog.text
        assert store.items()[-1]["why"] == "约定" * 16
        assert [(item["record_id"], item["source"]) for item in store.items()] == [
            (sent.id, "rule"),
            (important.id, "focus"),
        ]
        await focus.record_activity("tool", "查询资料", scope_label="新会话", now=NOW)
        _, context = await focus.context()
        assert all(text in context for text in ("已送达的回复", "周五见面", "查询资料"))
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_focus_compacts_old_items_and_preserves_original_records(tmp_path: Path) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        records = [
            timeline.append("message", f"原文 {index}", ActorType.USER) for index in range(3)
        ]
        await focus.record_rule_items(records, reason="回复目标", scope_label="会话", now=NOW)
        legacy = timeline.append(
            "working_memory_summary", "旧摘要", ActorType.ME, metadata={"source": "focus"}
        )
        assert await focus.summary() == legacy.content

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "working_memory_summary"
            assert json.loads(request.prompt)["旧摘要"] == legacy.content
            assert [item["content"] for item in json.loads(request.prompt)["经历"]] == [
                "原文 0",
                "原文 1",
            ]
            return OrganResponse(request.organ_id, "已记住两段经历")

        for retain in (3, 4):
            assert await focus.compact(3, retain, NOW, summarize, ModelPreference.PREFERRED) == ()
            assert [row["id"] for row in store.summaries()] == [legacy.id]
            assert [item["record_id"] for item in store.items()] == [
                record.id for record in records
            ]
        trimmed = await focus.compact(3, 1, NOW, summarize, ModelPreference.PREFERRED)
        assert trimmed == tuple(records[:2])
        summary, context = await focus.context()
        assert summary == "已记住两段经历"
        assert store.summaries()[-1]["content"] == summary
        assert json.loads(store.summaries()[-1]["metadata"])["revision"] is None
        assert "原文 0" not in context and "原文 1" not in context
        assert "原文 2" in context
        assert [timeline.get(record.id) for record in records] == records
        later_records = [
            timeline.append("message", f"后续原文 {index}", ActorType.USER) for index in range(4)
        ]
        await focus.record_rule_items(later_records, reason="后来补充", scope_label="会话", now=NOW)

        async def summarize_later(request: OrganRequest) -> OrganResponse:
            assert json.loads(request.prompt)["旧摘要"] == "已记住两段经历"
            assert [item["content"] for item in json.loads(request.prompt)["经历"]] == [
                "原文 2",
                "后续原文 0",
            ]
            return OrganResponse(request.organ_id, "滚动摘要二")

        await focus.compact(3, 1, NOW, summarize_later, ModelPreference.PREFERRED)
        summary, context = await focus.context()
        assert summary == "滚动摘要二"
        assert '"record_id": 3' not in context
        assert f'"record_id": {later_records[0].id}' not in context
        assert all(f'"record_id": {record.id}' in context for record in later_records[1:])
        assert all(timeline.get(record.id) == record for record in (*records, *later_records))
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_focus_compaction_cools_down_after_empty_summary_and_serializes_calls(
    tmp_path: Path,
) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        records = [
            timeline.append("message", f"原文 {index}", ActorType.USER) for index in range(4)
        ]
        await focus.record_rule_items(records, reason="规则", scope_label="会话", now=NOW)
        calls = 0
        entered = asyncio.Event()
        release = asyncio.Event()

        async def empty_summary(request: OrganRequest) -> OrganResponse:
            nonlocal calls
            calls += 1
            entered.set()
            await release.wait()
            return OrganResponse(request.organ_id, " ")

        first = asyncio.create_task(
            focus.compact(3, 1, NOW, empty_summary, ModelPreference.PREFERRED)
        )
        second = asyncio.create_task(
            focus.compact(3, 1, NOW, empty_summary, ModelPreference.PREFERRED)
        )
        try:
            await asyncio.wait_for(entered.wait(), timeout=10)
        finally:
            release.set()
            await asyncio.gather(first, second)
        assert calls == 1
        assert len(store.items(10)) == len(records)
        await focus.compact(3, 1, NOW, empty_summary, ModelPreference.PREFERRED)
        assert calls == 1
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_focus_compaction_includes_activity_text_and_retries_after_failure(
    tmp_path: Path,
) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        records = [
            timeline.append("message", f"原文 {index}", ActorType.USER) for index in range(3)
        ]
        await focus.record_rule_items(records, reason="规则", scope_label="会话", now=NOW)
        await focus.record_activity("state", "从停机中醒来", scope_label=None, now=NOW)
        calls = 0

        async def fail_then_summarize(request: OrganRequest) -> OrganResponse:
            nonlocal calls
            calls += 1
            assert "从停机中醒来" in json.loads(request.prompt)["自我轨迹"]
            if calls == 1:
                raise RuntimeError("器官暂不可用")
            return OrganResponse(request.organ_id, "保留的重要信息")

        await focus.compact(3, 1, NOW, fail_then_summarize, ModelPreference.PREFERRED)
        await focus.compact(3, 1, NOW, fail_then_summarize, ModelPreference.PREFERRED)
        assert calls == 1
        await focus.compact(
            3,
            1,
            NOW.replace(minute=5),
            fail_then_summarize,
            ModelPreference.PREFERRED,
        )
        assert calls == 2
        assert store.summaries()[-1]["content"] == "保留的重要信息"
        assert store.items(10)[0]["record_id"] == records[-1].id
    finally:
        timeline.close()


@pytest.mark.asyncio
async def test_hard_focus_rules_only_accept_own_quote_and_own_poke(tmp_path: Path) -> None:
    rig = make_rig([], tmp_path, None)
    heart = rig.heartbeat

    class Inbox:
        def __init__(self, owns_message: bool) -> None:
            self.owns_message = owns_message

        def is_direct_contact(self, perception: Perception) -> bool:
            return self.owns_message and perception.quoted_message_id == "bot-message"

    try:
        heart._platform_inbox = Inbox(True)  # type: ignore[assignment]

        def heard(*, quote: str | None = None, poke_target: str | None = None) -> _Heard:
            perception = Perception(
                channel="qq",
                sender_id="visitor",
                content="互动",
                visibility=VisibilityScope.GROUP,
                trust=TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "incoming"),
                quoted_message_id=quote,
                components=(MessageComponent("poke", 0, target_account_id=poke_target),)
                if poke_target
                else (),
            )
            record = TimelineRecord(
                id=1,
                timestamp=NOW,
                actor_type=ActorType.USER,
                actor_id="visitor",
                event_type="message",
                content="互动",
                visibility=VisibilityScope.GROUP,
                metadata={"channel": "qq"},
            )
            return _Heard(perception=perception, record=record, is_user=True)

        assert await is_focus_rule_record(heart, heard(quote="bot-message"))
        assert not await is_focus_rule_record(heart, heard(quote="friend-message"))
        assert await is_focus_rule_record(heart, heard(poke_target="bot"))
        assert not await is_focus_rule_record(heart, heard(poke_target="friend"))
    finally:
        heart._platform_inbox = None
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["stop", "wait"])
async def test_declined_conversation_leaves_message_out_of_focus_pool(
    tmp_path: Path, action: str
) -> None:
    class Declines(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                assert action in {tool.name for tool in request.tools}
                arguments = {"seconds": 5} if action == "wait" else {}
                call = ToolCall(action, action, arguments)
                return OrganResponse("planner", "", tool_calls=(call,))
            return await super().call(request)

    rig = make_rig([], tmp_path, None, enabled=False, organs=Declines(None))
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    content = "普通来信"
    try:
        assert heart.submit(
            Perception("web", "local", content, VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
        )
        await heart.beat()
        await heart.wait_for_thought()
        await heart.beat()
        [incoming] = [row for row in rig.records("message") if row.content == content]
        assert rig.records("reply_declined")
        assert not rig.sent
        assert all(row["record_id"] != incoming.id for row in heart.focus_memory_store.items())
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()
