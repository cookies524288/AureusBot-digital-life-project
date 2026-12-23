"""D499 shared synthetic journey, using only a temporary home and a scripted QQ account."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.attention.focus_memory import FocusMemory
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.events import EVENT_QZONE_ACTION, EVENT_QZONE_FEED_READ
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.perception import MessageRoute, Perception, TrustLevel
from aureus.heartbeat.recall import memory_entry
from aureus.memory import MemoryIndex
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineQuery, VisibilityScope
from tests.heartbeat.test_qzone_threads import Row, Zone, comment


class Rover(Zone):
    async def call(self, action: str, params: Row) -> Row:
        if action in ("like_qzone", "unlike_qzone"):
            self.calls.append((action, params))
            return {}
        return await super().call(action, params)

    async def visit(self) -> None:
        self.clock.advance(timedelta(hours=1))
        self.pages[1] = [
            {
                "tid": "rover",
                "uin": 2000,
                "nickname": "Lin",
                "content": "小车已经装好",
                "comments": [comment(1, 3000, "试试新轮胎", name="Rui")],
            }
        ]
        [post] = await self.view()
        self.clock.advance(timedelta(minutes=1))
        assert "确认点赞" in await self.platform.like("rover", False)
        self.clock.advance(timedelta(minutes=1))
        self.receipt = {"parent_comment_id": 99, "parent_comment_uin": 3000}
        assert "未确认定向回复" in await self.reply("rover", post["messages"][0]["message_id"])
        assert len(self.comments) == 1

    def statement(self, inbox: InboxStore, message: str, text: str) -> int:
        entry = inbox.add(
            Perception(
                "qq",
                "2000",
                text,
                VisibilityScope.GROUP,
                TrustLevel.VERIFIED_CONTACT,
                route=MessageRoute("1000", "group", "4000", message),
            ),
            sender_name="Lin",
            conversation_name="小车组",
        )
        assert entry
        return entry.id

    async def conversation(self, inbox: InboxStore) -> tuple[int, int]:
        self.clock.advance(timedelta(minutes=3))
        first = self.statement(inbox, "first", "小车周六测试")
        await self.memory.record_rule_items(
            [inbox.get_focus_records([first])[first]],
            reason="约定",
            scope_label="小车组",
            now=self.clock.now(),
        )
        self.clock.advance(timedelta(minutes=1))
        return first, self.statement(inbox, "correction", "小车改到周日测试")

    async def neutral(self, count: int) -> None:
        for _ in range(count):
            self.clock.advance(timedelta(minutes=1))
            current = self.timeline.append("message", "今日晴", ActorType.USER)
            await self.memory.record_rule_items(
                [current], reason="观察", scope_label="web", now=self.clock.now()
            )


@pytest.mark.asyncio
async def test_rover_journey_and_upgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "journey.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    zone = Rover(path)
    inbox = InboxStore(path, zone.clock)
    zone.memory = FocusMemory(zone.focus, zone.timeline, inbox, capacity=5, retain=2)
    zone.platform.focus_memory = zone.memory
    index = MemoryIndex(path, zone.timeline, zone.clock)
    index.open()
    try:
        await zone.visit()
        first, second = await zone.conversation(inbox)
        originals = zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_FEED_READ))
        actions = [
            record
            for record in zone.timeline.query(TimelineQuery(event_type=EVENT_QZONE_ACTION))
            if record.metadata["action"] != "browse"
        ]
        assert len(originals) + len(actions) + len(inbox.get_focus_records([first, second])) == 6
        assert [x.metadata["author"] for x in originals] == ["Lin", "Rui"]
        assert [x.metadata["outcome"] for x in actions] == ["success", "failed"]
        assert [("timeline", entry.id) for entry in originals + actions] + [("inbox", first)] == [
            (row["source_kind"], row["record_id"]) for row in zone.focus.items()
        ]
        snapshot = await zone.memory.snapshot()
        assert [len(group.members) for group in snapshot.groups] == [2, 1, 1, 1]
        assert [group.protected for group in snapshot.groups] == [False, False, True, True]
        assert not snapshot.activities
        _, context = await zone.memory.context()
        assert "小车周六测试" in context and "小车改到周日测试" not in context
        assert "Rui" in context and "点赞" in context and "平台未确认" in context
        assert [row["sender_id"] for row in context.rows[:2]] == ["2000", "3000"]
        requests: list[OrganRequest] = []

        async def roll(request: OrganRequest) -> OrganResponse:
            requests.append(request)
            return OrganResponse("utils", "小车互动" if len(requests) == 1 else "今日晴")

        for n in (1, 3):
            await zone.neutral(n)
            await zone.memory.compact(5, 2, zone.clock.now(), roll, ModelPreference.PREFERRED)
        assert len(requests) == 2 and "小车已经装好" in requests[0].prompt
        assert (
            "Rui" in requests[0].prompt
            and "点赞" in requests[0].prompt
            and "平台未确认" in requests[0].prompt
        )
        assert [len(zone.focus.archived_keys(row["id"])) for row in zone.focus.summaries()] == [
            4,
            3,
        ]
        assert [json.loads(row["metadata"])["group_sizes"] for row in zone.focus.summaries()] == [
            [2, 1, 1],
            [1, 1, 1],
        ]
        assert json.loads(requests[1].prompt)["旧摘要"] == "小车互动"
        assert "小车" not in str(await zone.memory.context())
        zone.clock.advance(timedelta(days=1))
        index.index_more(100, lambda entry: memory_entry(entry, people=zone.people, findings=None))
        [hit] = index.search(["点赞"], [], 8)
        assert hit.record_id == actions[0].id
    finally:
        index.close()
        zone.close()
