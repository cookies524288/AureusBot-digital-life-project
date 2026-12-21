"""D489 idle compaction, bounded source transfer and atomic recovery."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import HeartbeatConfig, ManualClock
from aureus.common.token_estimate import estimate_tokens
from aureus.heartbeat import Perception, TrustLevel
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.organs import (
    ModelPreference,
    OrganCallError,
    OrganRequest,
    OrganResponse,
    ToolCall,
    assemble_messages,
)
from aureus.organs.context_window import ContextAllowance
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore
from tests.heartbeat.test_judging_flow import ScriptedOrgans, make_rig

pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 12, 21, 8, tzinfo=UTC)
PREFERENCE = ModelPreference.PREFERRED


class Capture(ScriptedOrgans):
    async def call(self, request: OrganRequest) -> OrganResponse:
        self.requests.append(request)
        if request.context["task"] == "working_memory_summary":
            return OrganResponse("utils", f"summary-{len(self.summaries)}")
        if request.context["task"] == "working_memory_focus":
            return OrganResponse("focus", '{"items":[]}')
        assert request.context["task"] == "plan"
        return OrganResponse("planner", "", tool_calls=(ToolCall("stop", "end", {}),))

    @property
    def summaries(self) -> list[OrganRequest]:
        return [r for r in self.requests if r.context["task"] == "working_memory_summary"]


@pytest.mark.parametrize("total", [49, 50, 55])
async def test_default_idle_trigger_rollover_and_recent_originals(
    tmp_path: Path, total: int
) -> None:
    organs = Capture(None)
    rig = make_rig([], tmp_path, None, enabled=False, organs=organs, config=HeartbeatConfig())
    heart = rig.heartbeat
    heart.attach_channel("web", rig.sent.append)
    try:
        records = [
            rig.timeline.append(
                "message",
                f"{n:02}" + ("长" * 598 if total >= 50 and n >= total - 20 else ""),
                ActorType.USER,
            )
            for n in range(total)
        ]
        await heart._focus_memory.record_rule_items(
            records, reason="test", scope_label="web", now=NOW
        )
        heart.update_available_organs(frozenset({"planner", "replyer"}))
        await heart.beat()
        assert not heart._focus_tasks and not organs.summaries
        heart.update_available_organs(frozenset({"utils", "planner", "replyer"}))
        await heart.beat()
        assert heart._focus_compaction_task
        await heart._focus_compaction_task
        if total == 49:
            assert not organs.summaries
            assert len(heart.focus_memory_store.items()) == total
            return
        [request] = organs.summaries
        assert [row["id"] for row in json.loads(request.prompt)["经历"]] == [
            record.id for record in records[:-20]
        ]
        assert [row["record_id"] for row in heart.focus_memory_store.items()] == [
            record.id for record in records[-20:]
        ]
        await heart.beat()
        assert heart._focus_compaction_task
        await heart._focus_compaction_task
        assert len(organs.summaries) == 1
        assert heart.submit(
            Perception(
                "web", "local", "下一轮", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
            )
        )
        await heart.beat()
        await heart.wait_for_thought()
        [plan] = [r for r in organs.requests if r.context["task"] == "plan"]
        text = assemble_messages(plan)[-1]["content"]
        assert "summary-1" in text and "下一轮" in text
        snapshot = heart.pseudo_cli_snapshot()
        assert snapshot and text in snapshot.model_context_text
        data, _ = json.JSONDecoder().raw_decode(text, text.index('{"精选消息":'))
        assert [row["content"] for row in data["精选消息"]] == [r.content for r in records[-20:]]
        assert all(rig.timeline.get(record.id) == record for record in records)
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


async def test_pressure_rechecks_only_changed_inputs_and_honors_reloaded_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    organs = Capture(None)
    config = HeartbeatConfig(working_memory_capacity=50, working_memory_retain=2)
    rig = make_rig([], tmp_path, None, enabled=False, organs=organs, config=config)
    heart = rig.heartbeat
    memory = heart._focus_memory
    try:
        records = [
            rig.timeline.append("message", str(n) + "证" * 700, ActorType.USER) for n in range(4)
        ]
        await memory.record_rule_items(records, reason="test", scope_label="web", now=NOW)
        get_records = AsyncMock(wraps=memory._get_records)
        monkeypatch.setattr(memory, "_get_records", get_records)
        for target in (20000, 20000, 5000):
            heart.update_available_organs(
                frozenset({"planner", "replyer", "utils"}),
                context_allowances={
                    "planner": ContextAllowance(target, target),
                    "utils": ContextAllowance(1600, 1600),
                },
            )
            await heart.beat()
            assert heart._focus_compaction_task
            await heart._focus_compaction_task
            if target == 20000:
                assert not organs.summaries and get_records.await_count == 1
        assert len(organs.summaries) == 2
        assert [json.loads(req.prompt)["旧摘要"] for req in organs.summaries] == ["", "summary-1"]
        assert [json.loads(req.prompt)["经历"][0]["content"] for req in organs.summaries] == [
            row.content for row in records[:2]
        ]
        assert await memory.summary() == "summary-2"
        assert len(heart.focus_memory_store.items()) == 2
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.parametrize("failure", ["empty", "revoked", "paused", "clear"])
async def test_long_continuations_are_atomic_and_recover_the_full_archive(
    tmp_path: Path, failure: str
) -> None:
    path = tmp_path / "focus.db"
    clock = ManualClock(NOW)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    inbox = InboxStore(path, clock)
    focus = FocusMemory(store, timeline, inbox)
    try:
        text = '始"\n' + "证据\\\n" * 400 + "最后的结论"
        originals = [
            timeline.append("message", value, ActorType.USER)
            for value in (text, "第二条", "第三条", "第四条", "保留原文")
        ]
        await focus.record_rule_items(originals, reason="test", scope_label="room", now=NOW)
        pages: list[dict] = []
        allowed = True
        conversation = ConversationKey("qq", "bot", "group", "synthetic")

        async def interrupted(request: OrganRequest) -> OrganResponse:
            nonlocal allowed
            pages.append(json.loads(request.prompt))
            if failure == "clear":
                focus.invalidate_pending()
            elif failure == "revoked":
                inbox.mark_recalled(conversation, "first")
            elif failure == "paused":
                allowed = False
            return OrganResponse("utils", "partial" if len(pages) == 1 else "")

        await focus.compact(
            3, 1, NOW, interrupted, PREFERENCE, input_limit=950, allowed=lambda: allowed
        )
        assert len(pages) == (2 if failure == "empty" else 1)
        assert not store.summaries() and len(store.items()) == len(originals)
        pages.clear()

        async def roll(request: OrganRequest) -> OrganResponse:
            assert estimate_tokens(request.system_context) + estimate_tokens(request.prompt) <= 950
            payload = json.loads(request.prompt)
            assert payload["旧摘要"] == (f"page-{len(pages)}" if pages else "")
            pages.append(payload)
            return OrganResponse("utils", f"page-{len(pages)}")

        clock.advance(timedelta(minutes=5))
        packed = await focus.compact(3, 1, clock.now(), roll, PREFERENCE, input_limit=950)
        assert packed == tuple(originals[:-1]) and len(store.summaries()) == 1
        rows = [entry for payload in pages for entry in payload["经历"]]
        pieces = [entry for entry in rows if entry["id"] == originals[0].id]
        assert len(pieces) > 1
        assembled = ""
        for part in pieces:
            assert part["片段起点"] == len(assembled)
            assembled += part["content"]
            assert part["后续还有正文"] == (len(assembled) < len(text))
        assert assembled == text
        assert [entry["content"] for entry in rows[len(pieces) :]] == [
            r.content for r in originals[1:-1]
        ]
        assert len(store.items()) == 1
        timeline.close()
        timeline.open()
        inbox.mark_recalled(conversation, "next")
        restored = FocusMemory(store, timeline, inbox)
        pages.clear()
        assert await restored.compact(2, 1, clock.now(), roll, PREFERENCE, input_limit=950) == ()
        assert [entry for payload in pages for entry in payload["经历"]] == rows
        assert len(store.summaries()) == 2 and len(store.items()) == 1
        assert [timeline.get(record.id) for record in originals] == originals
    finally:
        timeline.close()


async def test_impossible_summary_window_stops_before_dispatch_and_cools_down(
    tmp_path: Path,
) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline)
    try:
        records = [timeline.append("message", value, ActorType.USER) for value in ("甲", "乙")]
        await focus.record_rule_items(records, reason="test", scope_label="room", now=NOW)
        call = AsyncMock()
        with pytest.raises(OrganCallError, match="输入上限不足"):
            await focus.compact(2, 1, NOW, call, PREFERENCE, input_limit=20)
        assert await focus.compact(2, 1, NOW, call, PREFERENCE) == ()
        call.assert_not_awaited()
        assert not store.summaries() and len(store.items()) == 2
    finally:
        timeline.close()


async def test_summary_and_rows_share_one_snapshot_during_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "focus.db"
    timeline = TimelineDatabase(path, ManualClock(NOW))
    timeline.open()
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, retain=1)
    records = [timeline.append("message", value, ActorType.USER) for value in ("旧", "新")]
    await focus.record_rule_items(records, reason="test", scope_label="room", now=NOW)
    reading, release, answered = asyncio.Event(), asyncio.Event(), asyncio.Event()
    summary = focus.summary

    async def hold_read(*, reflection_text: str | None = None) -> str:
        reading.set()
        await release.wait()
        return await summary(reflection_text=reflection_text)

    async def answer(request: OrganRequest) -> OrganResponse:
        answered.set()
        return OrganResponse(request.organ_id, "reduced")

    monkeypatch.setattr(focus, "summary", hold_read)
    first = asyncio.create_task(focus.tiered_context())
    try:
        await asyncio.wait_for(reading.wait(), timeout=3)
        writing = asyncio.create_task(focus.compact(2, 1, NOW, answer, PREFERENCE))
        await asyncio.wait_for(answered.wait(), timeout=3)
        release.set()
        old, before, _ = await first
        assert old == before.summary == "" and len(before.rows) == 2
        assert await writing == (records[0],)
        new, after = await focus.context()
        assert new == after.summary == "reduced" and len(after.rows) == 1
        assert after.retain == 1 and after.rows[0]["record_id"] == records[1].id
    finally:
        release.set()
        timeline.close()
