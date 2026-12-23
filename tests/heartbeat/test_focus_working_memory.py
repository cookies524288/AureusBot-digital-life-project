"""D345 精选工作记忆的筛选、压缩与模型路由。"""

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.attention.focus_memory import FocusContext, FocusMemory
from aureus.common import HeartbeatConfig, ManualClock
from aureus.heartbeat.conversation_round import _Heard
from aureus.heartbeat.heartbeat_navigation import WEB_KEY
from aureus.heartbeat.heartbeat_rounds import is_focus_rule_record
from aureus.heartbeat.navigation_context import lobby_context
from aureus.heartbeat.perception import MessageComponent, MessageRoute, Perception, TrustLevel
from aureus.heartbeat.planner_budget import PlannerBudget
from aureus.organs import ModelPreference, OrganRequest, OrganResponse, ToolCall, assemble_messages
from aureus.organs.topology import BUILTIN_ORGANS, resolve_task_organ
from aureus.timeline import ActorType, TimelineDatabase, TimelineRecord, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig
from tests.prompt_assertions import selected_memory

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def _curated_ids(text: str) -> list[int]:
    if isinstance(text, FocusContext):
        return [int(str(row["record_id"])) for row in text.rows]
    return [int(identifier) for identifier in re.findall(r"^\[timeline:(\d+)\]", text, re.M)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("capacity", "budget"), [(20, 12000), (50, 12000), (250, 12000), (300, 12000), (300, 32000)]
)
@pytest.mark.parametrize("extra", [-1, 1])
async def test_curated_capacity(tmp_path: Path, capacity: int, extra: int, budget: int) -> None:
    # Keep D454 request trimming separate from this store-capacity check.
    config = HeartbeatConfig(
        working_memory_capacity=capacity,
        working_memory_retain=10,
        planner_context_max_tokens=budget,
    )
    rig = make_rig([], tmp_path, None, enabled=False, config=config)
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        records = [
            rig.timeline.append("message", f"item {n}", ActorType.USER)
            for n in range(capacity + extra)
        ]
        hidden = rig.timeline.append("tool_called", "hidden", ActorType.ME)
        await heart._focus_memory.record_rule_items(
            [*records, hidden], reason="test", scope_label="room", now=NOW
        )
        expected = [record.id for record in records[-capacity:]]
        assert _curated_ids((await lobby_context(heart, NOW))[1]) == expected
        assert heart.submit(
            Perception(
                "web", "local", "本轮问题", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        requests = [req for req in rig.organs.requests if req.organ_id in {"planner", "replyer"}]
        assert [req.organ_id for req in requests] == ["planner", "replyer"]
        for req in requests:
            text = "\n".join(
                [req.system_context, *(t for _, t in req.preceding_messages), req.prompt]
            )
            if (
                req.organ_id == "planner"
                and capacity >= 250
                and budget == 12000
                and len(_curated_ids(text)) < len(expected)
            ):
                visible = _curated_ids(text)
                assert 0 < len(visible) < len(expected)
                assert visible == expected[-len(visible) :]
                assert "本轮问题" in text and "略去精选消息数" in text
                assert PlannerBudget(budget, None).estimate(req) <= budget
            else:
                assert _curated_ids(text) == expected
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("lobby", [True, False])
@pytest.mark.parametrize("compact", [False, True])
async def test_dispatched_focus_matches_the_monitor(
    tmp_path: Path, lobby: bool, compact: bool
) -> None:
    class Capture(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            self.requests.append(request)
            return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))

    rig = make_rig(
        [],
        tmp_path,
        None,
        enabled=False,
        organs=Capture(None),
        config=HeartbeatConfig(working_memory_retain=1),
    )
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        older = rig.timeline.append("message", "旧" * (9000 if compact else 1), ActorType.USER)
        recent = rig.timeline.append("message", "约定周五见面", ActorType.USER)
        await heart._focus_memory.record_rule_items(
            [older, recent], reason="test", scope_label="room", now=NOW
        )
        if lobby:
            heart._navigation.open_lobby("test")
        else:
            assert heart.submit(
                Perception(
                    "web", "local", "几点？", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
                )
            )
        await heart.beat()
        await heart.wait_for_thought()
        [request] = [req for req in rig.organs.requests if req.organ_id == "planner"]
        assert request.context["task"] == ("lobby" if lobby else "plan")
        user = assemble_messages(request)[-1]
        snapshot = heart.pseudo_cli_snapshot()
        assert (
            snapshot and user["role"] == "user" and user["content"] in snapshot.model_context_text
        )
        body = user["content"]
        data = selected_memory(request)
        selected = data.rows
        assert [row["record_id"] for row in selected] == (
            [recent.id] if compact else [older.id, recent.id]
        )
        assert selected[-1]["content"] == recent.content
        assert selected[-1]["time"] == recent.timestamp.isoformat() != NOW.isoformat()
        assert "请勿将私聊或其他会话中的隐私内容泄露到当前会话" in request.system_context
        if compact:
            assert data.omitted == 1 and "略去精选消息数 1" in body and "旧" * 20 not in body
        else:
            assert "略去精选消息数" not in data
        if not lobby:
            assert "[11-17 12:00] 阿明：几点？" in body
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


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
        await focus.record_activity("action", "查询资料", scope_label="新会话", now=NOW)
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
        assert await focus.summary() == "" and timeline.get(legacy.id) == legacy

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "working_memory_summary"
            assert json.loads(request.prompt)["旧摘要"] == ""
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
                "后续原文 1",
                "后续原文 2",
            ]
            return OrganResponse(request.organ_id, "滚动摘要二")

        await focus.compact(3, 1, NOW, summarize_later, ModelPreference.PREFERRED)
        summary, context = await focus.context()
        assert summary == "滚动摘要二"
        assert '"record_id": 3' not in context
        assert f'"record_id": {later_records[0].id}' not in context
        assert _curated_ids(context) == [later_records[-1].id]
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
    focus = FocusMemory(store, timeline, capacity=3)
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
            focus.set_nightly_reflection("transient note")
            summary, context = await focus.context()
            assert "transient note" in summary
            assert _curated_ids(context) == [row.id for row in records[-3:]]
            assert len(store.items()) == len(records)
        finally:
            release.set()
            await asyncio.gather(first, second)
        assert calls == 1
        assert len(store.items(10)) == len(records)
        await focus.compact(3, 1, NOW, empty_summary, ModelPreference.PREFERRED)
        assert calls == 1
        focus.set_nightly_reflection("")

        async def success(request: OrganRequest) -> OrganResponse:
            assert "transient note" not in request.prompt
            return OrganResponse(request.organ_id, "recovered")

        await focus.compact(3, 1, NOW + timedelta(minutes=5), success, ModelPreference.PREFERRED)
        summary, context = await focus.context()
        assert summary == "recovered"
        assert _curated_ids(context) == [records[-1].id]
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
        await focus.record_activity(
            "tool_v1",
            "query_memory -> 成功",
            scope_label="会话",
            now=NOW,
        )
        calls = 0

        async def fail_then_summarize(request: OrganRequest) -> OrganResponse:
            nonlocal calls
            calls += 1
            assert "query_memory -> 成功" in json.loads(request.prompt)["自我轨迹"]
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
    plans: list[OrganRequest] = []

    class Declines(ScriptedOrgans):
        async def call(self, request: OrganRequest) -> OrganResponse:
            if request.context.get("task") == "plan":
                chosen = action if not plans else "stop"
                plans.append(request)
                assert chosen in {tool.name for tool in request.tools}
                arguments = {"seconds": 5} if chosen == "wait" else {}
                call = ToolCall(chosen, chosen, arguments)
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
        assert len(plans) == 1
        assert not rig.sent
        assert all(row["record_id"] != incoming.id for row in heart.focus_memory_store.items())
        wait = heart._navigation.conversation_wait
        if action == "stop":
            assert wait is None and len(rig.records("reply_declined")) == 1
        else:
            clock = heart._clock
            assert isinstance(clock, ManualClock)
            assert wait and wait[0] == clock.now() + timedelta(seconds=5)
            assert wait[1].entry.key == WEB_KEY
            assert not rig.records("reply_declined")
            clock.advance(timedelta(seconds=4))
            await heart.beat()
            assert heart._navigation.conversation_wait is wait
            assert len(plans) == 1 and not rig.records("reply_declined")
            clock.advance(timedelta(seconds=1))
            await heart.beat()
            await heart.wait_for_thought()
            await heart.beat()
            assert heart._navigation.conversation_wait is None
            assert len(plans) == 2 and not rig.sent
            assert all(row["record_id"] != incoming.id for row in heart.focus_memory_store.items())
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_focus_compact_honors_max_chars_and_persists_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "focus-persist.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        records = [
            timeline.append("message", f"经历 {index}", ActorType.USER) for index in range(3)
        ]
        await focus.record_rule_items(records, reason="重要", scope_label="会话", now=NOW)
        long_summary = "摘" * 1200

        async def too_long(request: OrganRequest) -> OrganResponse:
            assert "目标约 625 字，最多 1000 字。" in request.system_context
            return OrganResponse(request.organ_id, long_summary)

        async def fits_default(request: OrganRequest) -> OrganResponse:
            assert "目标约 1000 字，最多 1600 字。" in request.system_context
            return OrganResponse(request.organ_id, long_summary)

        assert (
            await focus.compact(3, 1, NOW, too_long, ModelPreference.PREFERRED, max_chars=1000)
            == ()
        )
        assert await focus.summary() == ""
        trimmed = await focus.compact(
            3, 1, NOW + timedelta(minutes=5), fits_default, ModelPreference.PREFERRED
        )
        assert trimmed == tuple(records[:2])
    finally:
        timeline.close()

    reopened_timeline = TimelineDatabase(path, ManualClock(NOW + timedelta(minutes=10)))
    reopened_timeline.open()
    reopened_store = FocusMemoryStore(path)
    reopened_store.open()
    reopened_focus = FocusMemory(reopened_store, reopened_timeline)
    try:
        assert await reopened_focus.summary() == "摘" * 1200
        assert [row["record_id"] for row in reopened_store.items()] == [records[2].id]
    finally:
        reopened_timeline.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("grace_seconds", [5.0, 0.0], ids=["grace-waits", "zero-cancels"])
async def test_shutdown_focus_compaction_grace_and_zero_cancel(
    tmp_path: Path, grace_seconds: float
) -> None:
    rig = make_rig([], tmp_path, None, enabled=False, organs=ScriptedOrgans(None))
    heart = rig.heartbeat
    heart._config = heart._config.model_copy(update={"shutdown_grace_seconds": grace_seconds})
    entered = asyncio.Event()
    finished = asyncio.Event()
    cancelled = False

    async def in_flight_compaction() -> None:
        nonlocal cancelled
        entered.set()
        try:
            await asyncio.sleep(0.05)
            await heart._timeline.async_append(
                "working_memory_summary",
                "关机前完成的滚动摘要",
                ActorType.ME,
                metadata={"source": "focus", "revision": None, "activity_projection": "tool_v1"},
            )
            finished.set()
        except asyncio.CancelledError:
            cancelled = True
            raise

    try:
        task = asyncio.create_task(in_flight_compaction(), name="aureus-focus-memory-compaction")
        heart._focus_tasks.add(task)
        await entered.wait()
        await heart.shut_down()
        if grace_seconds > 0:
            assert finished.is_set()
            assert not cancelled
            assert await heart._focus_memory.summary() == "关机前完成的滚动摘要"
        else:
            assert cancelled
            assert not finished.is_set()
            assert await heart._focus_memory.summary() == ""
    finally:
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.asyncio
async def test_self_behavior_timeline_excludes_state_interleaves_and_never_truncates(
    tmp_path: Path,
) -> None:
    from aureus.common.sqlite import write_transaction

    path = tmp_path / "self_timeline.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        # Insert a legacy 'state' row directly to verify read-side filtering.
        with write_transaction(path, operation="test.legacy_state") as conn:
            conn.execute(
                "INSERT INTO working_memory_activity_log(timestamp, kind, summary, scope_label) "
                "VALUES (?, 'state', '历史状态变化不应出现', NULL)",
                (NOW.isoformat(),),
            )
        long_result = "长结果" * 200
        await focus.record_activity("monologue", "我先查一下资料。", scope_label="群·123", now=NOW)
        await focus.record_activity(
            "action",
            f"已完成一项操作：{long_result}",
            scope_label="群·123",
            now=NOW + timedelta(seconds=1),
        )
        for index in range(10):
            await focus.record_activity(
                "action",
                f"后续动作 {index}",
                scope_label="私聊",
                now=NOW + timedelta(seconds=2 + index),
            )
        rows = store.activities()
        assert len(rows) == 10
        assert all(row["kind"] != "state" for row in rows)
        assert rows[0]["summary"] == "后续动作 0"
        assert rows[-1]["summary"] == "后续动作 9"

        _, context_text = await focus.context()
        payload = json.loads(context_text)
        assert "请勿将私聊或其他会话中的隐私内容泄露到当前会话" in payload["自我时间线说明"]

        full_rows = store.activities(50)
        assert all(row["kind"] != "state" for row in full_rows)
        assert any(long_result in row["summary"] for row in full_rows)
        assert [row["kind"] for row in full_rows[:2]] == ["monologue", "action"]
    finally:
        timeline.close()
