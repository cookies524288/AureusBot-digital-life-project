"""D499 group boundaries in short-term memory, retention, empathy and idle rollovers."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command

from aureus.attention import WorkingMemory
from aureus.attention.focus_memory import FocusMemory
from aureus.common import HeartbeatConfig, HormonesConfig
from aureus.core.migrations import _alembic_config
from aureus.heartbeat.empathy import EmpathyFocus
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.hormones import HormoneKind, HormoneTrigger
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import TimelineQuery, VisibilityScope
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_qzone_threads import Row, comment

pytestmark = pytest.mark.asyncio


@pytest.fixture
def rover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Rover]:
    path = tmp_path / "groups.db"
    monkeypatch.setenv("AUREUS_DB_PATH", str(path))
    command.upgrade(_alembic_config(), "head")
    zone = Rover(path)
    zone.memory = FocusMemory(
        zone.focus, zone.timeline, InboxStore(path, zone.clock), capacity=5, retain=2
    )
    zone.platform.focus_memory = zone.memory
    try:
        yield zone
    finally:
        zone.close()


async def observe(zone: Rover, count: int, text: str = "车轮") -> list[int]:
    zone.pages[1] = [
        {
            "tid": "rover",
            "uin": 2000,
            "nickname": "Lin",
            "content": text,
            "comments": [comment(n, 3000, f"意见 {n}") for n in range(1, count)],
        }
    ]
    [post] = [row for row in await zone.view(history=True) if row["id"] == "rover"]
    assert len(post["messages"]) == count - 1
    return [row.id for row in zone.timeline.query(TimelineQuery(event_type="qzone_feed_read"))]


async def test_visit_preserves_chunks_across_missing_members_pages_and_archive(
    rover: Rover,
) -> None:
    ids = await observe(rover, 21)
    snapshot = await rover.memory.snapshot()
    assert [len(g.members) for g in snapshot.groups] == [5, 5, 5, 5, 1]
    assert [m.key[1] for g in snapshot.groups for m in g.members] == ids
    assert snapshot.protected_count == 6
    # Drop a member of the oldest chunk without touching the append-only audit.
    rover.focus.discard_missing_items([("timeline", ids[1])])
    _, context = await rover.memory.context()
    assert context.group_sizes == (4, 5, 5, 5, 1)
    assert context.retain == 6
    assert [r["record_id"] for r in context.rows] == [ids[0], *ids[2:]]
    rover.clock.advance(timedelta(minutes=1))
    refreshed = await observe(rover, 23)
    assert refreshed[:21] == ids and len(refreshed) == 23
    snapshot = await rover.memory.snapshot()
    assert [len(g.members) for g in snapshot.groups] == [5, 5, 5, 1, 2]
    assert [r["record_id"] for r in snapshot.rows] == refreshed[5:]
    assert [g.protected for g in snapshot.groups] == [False, False, False, True, True]
    assert snapshot.protected_count == 3
    assert [len(g) for g in await rover.memory.protected_items(2)] == [1, 2]
    assert [len(g) for g in rover.memory.protected_items_sync(2)] == [1, 2]
    prompts: list[Row] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        prompts.append(json.loads(request.prompt))
        return OrganResponse("utils", "已整理意见")

    archived = await rover.memory.compact(
        5, 2, rover.clock.now(), summarize, ModelPreference.PREFERRED
    )
    expected = [ids[0], *ids[2:20]]
    assert [record.id for record in archived] == expected
    assert [r["id"] for page in prompts for r in page["经历"]] == expected
    [summary] = rover.focus.summaries()
    assert json.loads(summary["metadata"])["group_sizes"] == [4, 5, 5, 5]
    assert rover.focus.archived_keys(summary["id"]) == [("timeline", i) for i in expected]
    assert (await rover.memory.context())[1].group_sizes == (1, 2)
    assert [row["record_id"] for row in rover.focus.items()] == refreshed[-3:]


@pytest.mark.parametrize("actions", [False, True])
@pytest.mark.parametrize(
    "count,pressure,expected", [(4, False, 0), (4, True, 2), (5, False, 3), (9, False, 7)]
)
async def test_group_boundaries_and_prompt_pressure(
    rover: Rover, actions: bool, count: int, pressure: bool, expected: int
) -> None:
    if actions:
        rover.platform.focus_memory = None
        await observe(rover, 1)
        rover.platform.focus_memory = rover.memory
        for number in range(count):
            assert "平台确认" in await rover.platform.like("rover", bool(number % 2))
    else:
        await rover.neutral(count)
    keys = [row["record_id"] for row in rover.focus.items()]
    assert len(keys) == count
    before = await rover.memory.snapshot()
    assert [r["record_id"] for r in before.rows] == keys[-5:]
    assert before.protected_count == 2
    rows: list[Row] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        rows.extend(json.loads(request.prompt)["经历"])
        return OrganResponse("utils", "整理结果")

    rolled = await rover.memory.compact(
        5,
        2,
        rover.clock.now(),
        summarize,
        ModelPreference.PREFERRED,
        selected_limit=1 if pressure else 10000,
    )
    assert [record.id for record in rolled] == keys[:expected]
    assert [row["id"] for row in rows] == keys[:expected]
    if actions:
        assert [row["type"] for row in rows] == [
            "unlike" if i % 2 else "like" for i in range(expected)
        ]
        assert all(row["status"] == "confirmed" for row in rows)
    assert len(rover.focus.summaries()) == int(bool(expected))
    assert [r["record_id"] for r in rover.focus.items()] == keys[expected:]


async def test_oversized_protected_thread_never_enters_idle_pages(rover: Rover) -> None:
    await rover.neutral(2)
    large = "轮胎纹路" * 5000
    ids = await observe(rover, 5, large)
    _, context = await rover.memory.context()
    assert context.group_sizes == (1, 1, 5) and context.retain == 6
    assert context.rows[2]["content"] == large
    prompts: list[Row] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        prompts.append(json.loads(request.prompt))
        return OrganResponse("utils", "今日晴")

    for _ in range(2):
        await rover.memory.compact(
            5,
            2,
            rover.clock.now(),
            summarize,
            ModelPreference.PREFERRED,
            input_limit=1024,
            selected_limit=512,
        )
    [page] = prompts
    assert [entry["content"] for entry in page["经历"]] == ["今日晴"]
    kept = (await rover.memory.snapshot()).groups
    assert [len(g.members) for g in kept] == [1, 5] and all(g.protected for g in kept)
    assert [member.key[1] for member in kept[-1].members] == ids


@pytest.mark.parametrize("withdrawn", [False, True])
async def test_empathy_tracks_only_live_inbox_in_protected_groups(
    rover: Rover, withdrawn: bool
) -> None:
    config = HeartbeatConfig(working_memory_capacity=5, working_memory_retain=2)
    working = WorkingMemory(rover.timeline, config)
    working.restore()
    empathy = EmpathyFocus(rover.timeline, working, rover.memory, HormonesConfig())
    inbox = InboxStore(rover.database, rover.clock)
    source, _ = await rover.conversation(inbox)
    await observe(rover, 5)
    await rover.memory.record_activity(
        "navigation", "查看动态", scope_label=None, now=rover.clock.now()
    )
    assert [len(g.members) for g in (await rover.memory.snapshot()).groups] == [1, 5]
    assert set(await empathy.sources()) == {("inbox", source)}
    trigger = HormoneTrigger(
        HormoneKind.HURT,
        0.2,
        rover.clock.now(),
        1,
        "替对方难过",
        source,
        VisibilityScope.GROUP,
        empathy_for="sender",
        empathy_affinity=80,
        source_kind="inbox",
    )
    await empathy.record([trigger, replace(trigger, source_kind="timeline", empathy_for="other")])
    assert await empathy.active() == empathy.active_sync() == (trigger,)
    if withdrawn:
        inbox.mark_recalled(ConversationKey("qq", "1000", "group", "4000"), "first")
    else:
        await observe(rover, 6)
    assert not await empathy.sources()
    assert await empathy.active() == empathy.active_sync() == ()
