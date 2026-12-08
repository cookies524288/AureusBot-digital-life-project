"""D345 精选工作记忆的筛选、压缩与模型路由。"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import ManualClock
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.organs.topology import BUILTIN_ORGANS, resolve_task_organ
from aureus.timeline import ActorType, TimelineDatabase
from aureus.timeline.focus_memory import FocusMemoryStore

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
        focus.record_rule_items((sent, sent), reason="送达", scope_label="旧会话", now=NOW)
        assert [item["record_id"] for item in store.items()] == [sent.id]

        async def select(request: OrganRequest) -> OrganResponse:
            calls.append([row["id"] for row in json.loads(request.prompt)["messages"]])
            suggestion = (
                "无效 JSON"
                if len(calls) == 1
                else json.dumps(
                    {
                        "items": [
                            {"id": important.id, "why": "约定"},
                            {"id": 9999, "why": "虚构"},
                        ]
                    }
                )
            )
            return OrganResponse(request.organ_id, suggestion)

        for _ in range(3):
            await focus.select_page(
                (sent, important),
                scope_label="新会话",
                user_name="阿明",
                timezone=UTC,
                preference=ModelPreference.PREFERRED,
                now=NOW,
                call=select,
            )
        assert calls == [[important.id], [important.id]]
        assert "无效" in caplog.text
        assert [(item["record_id"], item["source"]) for item in store.items()] == [
            (sent.id, "rule"),
            (important.id, "focus"),
        ]
        focus.record_activity("tool", "查询资料", scope_label="新会话", now=NOW)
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
        focus.record_rule_items(records, reason="回复目标", scope_label="会话", now=NOW)

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert request.context["task"] == "working_memory_summary"
            assert [item["content"] for item in json.loads(request.prompt)["经历"]] == [
                "原文 0",
                "原文 1",
            ]
            return OrganResponse(request.organ_id, "已记住两段经历")

        await focus.compact(3, 1, NOW, summarize, ModelPreference.PREFERRED)
        summary, context = await focus.context()
        assert summary == "已记住两段经历"
        assert store.summaries()[-1]["content"] == summary
        assert "原文 0" not in context and "原文 1" not in context
        assert "原文 2" in context
        assert [timeline.get(record.id) for record in records] == records
        later_records = [
            timeline.append("message", f"后续原文 {index}", ActorType.USER) for index in range(3)
        ]
        focus.record_rule_items(later_records, reason="后来补充", scope_label="会话", now=NOW)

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
        assert '"record_id": 5' not in context
        assert '"record_id": 6' in context and '"record_id": 7' in context
        assert all(timeline.get(record.id) == record for record in (*records, *later_records))
    finally:
        timeline.close()
