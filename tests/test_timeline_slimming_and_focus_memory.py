"""D360 精选工作记忆按来源回查消息原件。"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aureus.attention.focus_memory import FocusMemory
from aureus.common import ManualClock
from aureus.heartbeat import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.inbox_projection import inbox_message_to_record
from aureus.heartbeat.inbox_store import InboxStore
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.timeline.focus_memory import FocusMemoryStore, focus_item_key


@pytest.mark.asyncio
async def test_focus_reads_and_archives_both_sources_with_the_same_id(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, tzinfo=UTC)
    path = tmp_path / "focus.db"
    clock = ManualClock(now)
    timeline = TimelineDatabase(path, clock)
    timeline.open()
    inbox = InboxStore(path, clock)
    store = FocusMemoryStore(path)
    store.open()
    focus = FocusMemory(store, timeline, inbox_store=inbox)
    try:
        local = timeline.append("message", "终端约定", ActorType.USER)
        message = inbox.add(
            Perception(
                "qq",
                "sender",
                "群聊约定",
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("bot", "group", "room", "p1"),
            ),
            sender_name="联系人",
        )
        assert message is not None and message.id == local.id == 1
        projected = inbox_message_to_record(message)
        await focus.record_rule_items(
            (local, projected), reason="约定", scope_label="会话", now=now
        )
        assert {focus_item_key(item) for item in store.items()} == {("inbox", 1), ("timeline", 1)}
        _, context = await focus.context()
        items = json.loads(context)["精选消息"]
        assert {item["source_kind"]: item["content"] for item in items} == {
            "inbox": "群聊约定",
            "timeline": "终端约定",
        }

        latest = timeline.append("message", "留下这条", ActorType.USER)
        await focus.record_rule_items(
            (latest,), reason="新约定", scope_label="会话", now=now + timedelta(seconds=1)
        )

        async def summarize(request: OrganRequest) -> OrganResponse:
            assert {item["content"] for item in json.loads(request.prompt)["经历"]} == {
                "群聊约定",
                "终端约定",
            }
            return OrganResponse(request.organ_id, "已记下两个约定")

        packed = await focus.compact(3, 1, now, summarize, ModelPreference.PREFERRED)
        assert {record.content for record in packed} == {"终端约定", "群聊约定"}
        assert [focus_item_key(item) for item in store.items()] == [("timeline", latest.id)]
        assert inbox.get_message_by_id(message.id) == message
        assert timeline.get(local.id) == local
    finally:
        timeline.close()
