"""Run paired synthetic workloads via python -m tests.heartbeat.measure_memory."""

import asyncio
import json
import sqlite3
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any
from unittest.mock import patch

import pytest
from alembic import command

from aureus.attention.focus_memory import FocusMemory
from aureus.common.sqlite import (
    WriteTiming,
    add_write_timing_observer,
    remove_write_timing_observer,
)
from aureus.common.token_estimate import estimate_tokens
from aureus.core.migrations import _alembic_config
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineQuery
from aureus.timeline.database import PrivateEvent
from tests.heartbeat.test_memory_journey import Rover
from tests.heartbeat.test_qzone_threads import comment

_PAGE_LIMIT = 8192


async def seed(zone: Rover, case: str) -> None:
    if case == "burst":
        zone.pages[1] = [
            {
                "tid": "burst",
                "uin": 2000,
                "nickname": "Lin",
                "content": "小车已经装好",
                "comments": [comment(n, 3000, f"试试轮胎 {n}") for n in range(1, 1500)],
            }
        ]
        [post] = await zone.view()
        assert len(post["messages"]) == 1499
    elif case == "actions":
        zone.platform.focus_memory = None
        zone.pages[1] = [{"tid": "test", "uin": 2000, "content": "测试"}]
        assert await zone.view()
        zone.platform.focus_memory = zone.memory
        for number in range(10):
            assert "平台确认" in await zone.platform.like("test", bool(number % 2))
    else:
        length = 1500 if case == "backlog" else 300
        events = [PrivateEvent("message", f"观察 {n}", ActorType.USER, {}) for n in range(length)]
        if case == "backlog":
            events[0] = PrivateEvent("message", "长" * 20000, ActorType.USER, {})
        await zone.timeline.audited_change(lambda _: (None, events))
        messages = zone.timeline.query(TimelineQuery(event_type="message", limit=length))
        await zone.memory.record_rule_items(
            messages, reason="test", scope_label="web", now=zone.clock.now()
        )
        if case == "backlog":
            zone.focus.add_items(
                [(i, "missing") for i in range(2001, 3201)],
                source="rule",
                scope_label="web",
                now=zone.clock.now(),
            )


async def measure(zone: Rover, case: str, counts: Counter[str]) -> dict[str, Any]:
    capacity = 10 if case == "actions" else 300
    retain = 2 if case == "actions" else 20
    zone.memory = FocusMemory(zone.focus, zone.timeline, capacity=capacity, retain=retain)
    zone.platform.focus_memory = zone.memory
    await seed(zone, case)
    pending = len(zone.focus.items(-1))
    timings = []
    visible = groups = protected = 0
    tokens = 0
    for _ in range(7):
        counts.clear()
        started = perf_counter()
        _, context = await zone.memory.context()
        timings.append((perf_counter() - started) * 1000)
        visible = len(context.rows)
        # The paired baseline counts each original as one slot and exposes a retention limit.
        groups = len(context.group_sizes) if hasattr(context, "group_sizes") else visible
        protected = min(context.retain, visible)
        tokens = estimate_tokens(context)
    context_queries = counts.copy()
    prompts: list[int] = []

    async def summarize(request: OrganRequest) -> OrganResponse:
        prompts.append(estimate_tokens(request.prompt) + estimate_tokens(request.system_context))
        return OrganResponse("utils", "合成整理")

    async def compact() -> int:
        return len(
            await zone.memory.compact(
                capacity,
                retain,
                zone.clock.now(),
                summarize,
                ModelPreference.PREFERRED,
                input_limit=_PAGE_LIMIT,
            )
        )

    counts.clear()
    started = perf_counter()
    archived = await compact()
    elapsed = (perf_counter() - started) * 1000
    roll_queries = counts.copy()
    assert not await compact()
    counts.clear()
    before = len(prompts)
    for _ in range(8):
        assert not await compact()
    assert len(prompts) == before and counts["body"] == 0
    assert max(prompts, default=0) <= _PAGE_LIMIT
    return dict(
        case=case,
        pending=pending,
        visible=visible,
        visible_groups=groups,
        protected_keys=protected,
        tokens=tokens,
        context_ms=[round(value, 2) for value in (min(timings), median(timings), max(timings))],
        reads=context_queries,
        archived=archived,
        roll_ms=round(elapsed, 2),
        roll_reads=roll_queries,
        summary_calls=len(prompts),
        summary_tokens=sum(prompts),
        max_page_tokens=max(prompts, default=0),
        unchanged_reads=counts,
    )


async def sample(path: Path, case: str) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    connect = sqlite3.connect

    def trace(sql: str) -> None:
        if sql.lstrip().upper().startswith(("SELECT", "WITH")):
            counts["select"] += 1
            if "SELECT * FROM timeline WHERE id IN" in sql:
                counts["body"] += 1

    def traced(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(trace)
        return connection

    writes: list[WriteTiming] = []
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("AUREUS_DB_PATH", str(path))
        command.upgrade(_alembic_config(), "head")
    with patch("sqlite3.connect", traced):
        zone = Rover(path)
        add_write_timing_observer(writes.append)
        try:
            result = await measure(zone, case, counts)
            result["max_hold_ms"] = round(max(t.held_seconds for t in writes) * 1000, 2)
            return result
        finally:
            remove_write_timing_observer(writes.append)
            zone.close()


async def main() -> None:
    with TemporaryDirectory() as root:
        for case in ("chat", "burst", "actions", "backlog"):
            data = await sample(Path(root) / (case + ".db"), case)
            print(json.dumps(data))


if __name__ == "__main__":
    asyncio.run(main())
