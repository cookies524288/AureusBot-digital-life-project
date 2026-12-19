"""D57 applies to wake notices and working material after a restart."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, timedelta
from pathlib import Path

import pytest

from aureus.body import Body
from aureus.common import BodyConfig, BudgetCalendar, HeartbeatConfig, ManualClock
from aureus.heartbeat import EVENT_WOKE_UP, Heartbeat, Perception, TrustLevel
from aureus.organs import ModelPreference, assemble_messages
from aureus.safety import Ledger
from aureus.timeline import ActorType, TimelineDatabase, TimelineQuery, VisibilityScope
from tests.heartbeat.test_working_memory import NOW, _append, _heartbeat, _Organs

GAP = timedelta(hours=3, minutes=47)
DURATION = "3 小时 47 分钟"


@asynccontextmanager
async def _restart(
    tmp_path: Path, config: HeartbeatConfig, sleep_enabled: bool
) -> AsyncIterator[tuple[Heartbeat, _Organs, TimelineDatabase]]:
    clock = ManualClock(NOW)
    path = tmp_path / "aureus.db"
    timeline = TimelineDatabase(path, clock)
    calendar = BudgetCalendar(UTC)
    ledger = Ledger(path, clock, calendar=calendar)
    ledger.open()
    timeline.open()
    try:
        previous = _heartbeat(tmp_path, clock, timeline, config, _Organs())
        previous.wake_up()
        await previous.shut_down()
        timeline.close()
        clock.advance(GAP)
        timeline.open()
        organs = _Organs()
        body = Body(
            BodyConfig(sleep_enabled=sleep_enabled),
            None,
            ledger,
            clock,
            calendar,
            timeline=timeline,
        )
        heart = _heartbeat(tmp_path, clock, timeline, config, organs, body=body)
        heart.update_available_organs(frozenset({"planner", "replyer"}))
        downtime = heart.wake_up()
        try:
            assert downtime.shutdown_recorded and downtime.duration == GAP
            yield heart, organs, timeline
        finally:
            await heart.shut_down()
    finally:
        timeline.close()
        ledger.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("curated", [False, True], ids=["legacy", "curated"])
@pytest.mark.parametrize("sleep_enabled", [False, True], ids=["off", "on"])
async def test_restart_downtime_in_planner_and_replyer(
    tmp_path: Path, curated: bool, sleep_enabled: bool
) -> None:
    config = HeartbeatConfig(focus_working_memory_enabled=curated)
    async with _restart(tmp_path, config, sleep_enabled) as (heart, organs, timeline):
        [wake] = timeline.query(TimelineQuery(event_type=EVENT_WOKE_UP, latest=True, limit=1))
        assert DURATION in wake.content
        assert wake.metadata["downtime_seconds"] == GAP.total_seconds()
        other = timeline.append(
            "message",
            "来自终端的约定",
            ActorType.USER,
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "terminal"},
        )
        if curated:
            await heart._focus_memory.record_rule_items(
                [other], reason="约定", scope_label="terminal", now=other.timestamp
            )
        assert heart.submit(
            Perception("web", "user", "在吗", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER)
        )
        await heart.beat()
        await heart.wait_for_thought()
        requests = [req for req in organs.requests if req.organ_id in {"planner", "replyer"}]
        assert {req.organ_id for req in requests} == {"planner", "replyer"}
        for request in requests:
            text = "\n".join(row["content"] for row in assemble_messages(request))
            assert other.content in text
            assert (DURATION in text) is sleep_enabled
            assert ("停机期间" in text) is sleep_enabled
        assert timeline.get(wake.id) == wake
        assert timeline.get(other.id) == other


@pytest.mark.asyncio
@pytest.mark.parametrize("sleep_enabled", [False, True], ids=["off", "on"])
async def test_restart_downtime_in_rolling_summary(tmp_path: Path, sleep_enabled: bool) -> None:
    config = HeartbeatConfig(
        focus_working_memory_enabled=False, working_memory_capacity=7, working_memory_retain=2
    )
    async with _restart(tmp_path, config, sleep_enabled) as (heart, _, timeline):
        memory = heart._working_memory
        assert memory is not None
        [wake] = timeline.query(TimelineQuery(event_type=EVENT_WOKE_UP, latest=True, limit=1))
        other = timeline.append("agenda_due", "别忘记取件", ActorType.ME)
        for i in range(config.working_memory_capacity):
            _append(timeline, f"新消息{i}")
        batch = await memory.prepare(other.timestamp, ModelPreference.PREFERRED)
        assert batch is not None
        [(_, request)] = batch.requests
        entries = json.loads(request.prompt)["经历"]
        assert other.content in [item["content"] for item in entries]
        assert (DURATION in request.prompt) is sleep_enabled
        assert (wake in batch.trimmed) is sleep_enabled
        assert await heart._conversation.chat_history.project(wake) == (
            wake if sleep_enabled else None
        )
        assert timeline.get(wake.id) == wake
