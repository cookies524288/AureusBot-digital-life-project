"""D516 preserves D441 hourly behavior at an explicit 3,600-second interval."""

import asyncio
import sqlite3
import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from aureus.body import Body
from aureus.common import BodyConfig, HeartbeatConfig, MemoryConfig
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.heartbeat import Heartbeat, Perception, TrustLevel
from aureus.heartbeat.events import EVENT_DAYTIME_CONSOLIDATION
from aureus.heartbeat.inbox_store import ConversationKey, InboxStore
from aureus.heartbeat.memory_consolidation import TASK, ConsolidationOutcome
from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.heartbeat.perception import MessageRoute
from aureus.memory import HistoricalMemory, MemorySource, SummaryDelta, SummaryScope, SummaryWindow
from aureus.memory.summary_store import WindowCheck
from aureus.organs import ModelPreference, OrganRequest, OrganResponse
from aureus.safety import Ledger
from aureus.timeline import ActorType, VisibilityScope
from tests.heartbeat.test_memory_summary import _EMPTY
from tests.heartbeat.test_recall_flow import MemoryEnv

pytestmark = pytest.mark.asyncio


class DayRig(MemoryEnv):
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.clock.advance(timedelta(hours=14))
        assert self.clock.now().astimezone(self.calendar.timezone).hour == 10
        self.ledger = Ledger(self.database, self.clock, calendar=self.calendar)
        self.ledger.open()

    def wake(
        self, *, sleep: bool = True, night: int = 23, size: int = 1, reflect: bool = False
    ) -> Heartbeat:
        body = Body(
            BodyConfig(sleep_enabled=sleep, night_start_hour=night, night_end_hour=7),
            1000,
            self.ledger,
            self.clock,
            self.calendar,
            timeline=self.timeline,
        )
        heart = self.build(
            MemoryConfig(consolidation_batch=size, consolidation_min_interval_seconds=3600),
            HeartbeatConfig(
                lobby_idle_wakeup_minutes=0,
                associative_thoughts_enabled=False,
                nightly_reflection_enabled=reflect,
            ),
            body=body,
        )
        heart.attach_channel("web", self.sent.append)
        heart.update_available_organs(frozenset({"summarizer"}))
        return heart

    def add(self, text: str) -> int:
        return self.timeline.append(
            "message",
            text,
            ActorType.USER,
            actor_id="local",
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "trust": "verified_user"},
        ).id

    def cursor(self) -> int:
        return self.index.summary_reference(WEB_PRIVATE_SCOPE)[0]


@pytest_asyncio.fixture
async def day(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[DayRig]:
    env = DayRig(tmp_path)

    async def empty(request: OrganRequest) -> OrganResponse:
        env.organs.requests.append(request)
        assert request.context["task"] == "memory_consolidation"
        return OrganResponse(request.organ_id, _EMPTY)

    monkeypatch.setattr(env.organs, "call", empty)
    try:
        yield env
    finally:
        for heart in env.rigs:
            await heart.shut_down()
        for store in (env.index, env.findings, env.people, env.timeline, env.ledger):
            store.close()


async def cycle(heart: Heartbeat) -> None:
    await heart.beat()
    await heart.wait_for_thought()
    await heart._collect_finished_thought()


@pytest.mark.parametrize("sleep", [True, False])
async def test_daytime_zero_facts_share_cooldown_across_restart(day: DayRig, sleep: bool) -> None:
    heart = day.wake(sleep=sleep)
    first, second = day.add("first"), day.add("second")
    await cycle(heart)
    assert day.cursor() == first
    assert "白天" in heart.describe_state() and "60 分钟" in heart.describe_state()
    assert "写入 0 项" in heart.describe_state()
    await heart.shut_down()
    day.clock.advance(timedelta(minutes=15))
    heart = day.wake(sleep=sleep)
    await cycle(heart)
    assert "45 分钟" in await heart.async_describe_state()
    day.clock.advance(timedelta(minutes=44, seconds=59))
    await cycle(heart)
    assert day.cursor() == first and len(day.organs.requests) == 1
    day.clock.advance(timedelta(seconds=1))
    await cycle(heart)
    assert day.cursor() == second and len(day.organs.requests) == 2
    assert not day.records("nightly_reflection")


async def test_night_ignores_daytime_success(day: DayRig) -> None:
    heart = day.wake(night=11)
    day.clock.advance(timedelta(minutes=55))
    first, second = day.add("first"), day.add("second")
    await cycle(heart)
    assert day.cursor() == first
    day.clock.advance(timedelta(minutes=5))
    await cycle(heart)
    assert day.cursor() == second
    assert "白天冷却" not in heart.describe_state()


async def test_non_conversation_requires_full_batch_and_shares_limit(day: DayRig) -> None:
    heart = day.wake(size=2)
    day.timeline.append("diary_written", "first synthetic diary", ActorType.ME)
    day.clock.advance(timedelta(hours=2))
    await cycle(heart)
    assert not day.index.consolidated_candidates(10)
    day.timeline.append("diary_written", "second synthetic diary", ActorType.ME)
    day.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert len(day.index.consolidated_candidates(10)) == 2
    day.add("first")
    second = day.add("second")
    await cycle(heart)
    assert not day.organs.requests
    day.clock.advance(timedelta(hours=1))
    await cycle(heart)
    assert day.cursor() == second and len(day.organs.requests) == 1
    assert day.index.consolidation_batch(1) is None


async def test_idle_scan_does_not_reoccupy_the_slot_or_charge_success(day: DayRig) -> None:
    heart = day.wake(size=2)
    only = day.add("short")
    await cycle(heart)
    assert "静默" in heart.describe_state()
    for _ in range(3):
        await heart.beat()
        assert heart._thought is None or heart._thought.task.get_name() != TASK
        await heart.wait_for_thought()
        await heart._collect_finished_thought()
    assert day.cursor() == 0 and not day.records(EVENT_DAYTIME_CONSOLIDATION)
    day.clock.advance(timedelta(hours=1))
    await cycle(heart)
    assert day.cursor() == only
    assert len(day.records(EVENT_DAYTIME_CONSOLIDATION)) == 1


async def test_daytime_budget_and_withdrawn_permission_preserve_cursor(
    day: DayRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = day.wake()
    first = day.add("eligible")
    await heart._read_body()
    reading = heart._reading
    assert reading is not None
    heart._reading = replace(
        reading, energy=replace(reading.energy, optional_ceiling=10, used_today=10)
    )
    await heart._maybe_consolidate_memory()
    assert not heart.is_thinking and "可选预算" in heart.describe_state()
    source = heart._platform_summary_source
    assert source is not None
    enabled = source.web_enabled

    async def withdraw(request: OrganRequest) -> OrganResponse:
        source.web_enabled = lambda: False
        return OrganResponse(request.organ_id, _EMPTY)

    with monkeypatch.context() as changes:
        changes.setattr(day.organs, "call", withdraw)
        await cycle(heart)
    assert day.cursor() == 0 and not day.records(EVENT_DAYTIME_CONSOLIDATION)
    source.web_enabled = enabled
    day.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert day.cursor() == first


async def test_incoming_preempts_an_optional_call_even_if_organ_returns(
    day: DayRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = day.wake()
    day.add("pending")
    started = asyncio.Event()

    async def interrupted(request: OrganRequest) -> OrganResponse:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return OrganResponse(request.organ_id, _EMPTY)
        raise AssertionError("synthetic call was not cancelled")

    monkeypatch.setattr(day.organs, "call", interrupted)
    async with asyncio.timeout(5):
        await heart.beat()
        await started.wait()
        assert heart.submit(
            Perception(
                "terminal",
                "local",
                "foreground",
                VisibilityScope.USER_ONLY,
                TrustLevel.VERIFIED_USER,
            )
        )
        await heart.wait_for_thought()
        assert heart._thought is not None and heart._thought.task.cancelled()
        await heart._collect_finished_thought()
    assert not heart.is_thinking
    assert day.cursor() == 0 and not day.records(EVENT_DAYTIME_CONSOLIDATION)
    await heart._maybe_consolidate_memory()
    assert not heart.is_thinking and "等待空闲" in heart.describe_state()


@pytest.mark.parametrize("queued", [True, False])
async def test_cancel_during_started_commit_keeps_deadline_and_blocks_next_batch(
    day: DayRig, monkeypatch: pytest.MonkeyPatch, queued: bool
) -> None:
    heart = day.wake()
    first = day.add("first")
    day.add("backlog")
    index = day.index
    original = index.commit_summary_in_transaction
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()

    def hold(
        conn: sqlite3.Connection, window: SummaryWindow, delta: SummaryDelta, check: WindowCheck
    ) -> int | None:
        assert conn.in_transaction
        loop.call_soon_threadsafe(started.set)
        if not release.wait(5):
            raise TimeoutError("test transaction did not resume")
        return original(conn, window, delta, check)

    queue = DatabaseWriteQueue(day.database) if queued else None
    try:
        with monkeypatch.context() as changes:
            changes.setattr(index, "commit_summary_in_transaction", hold)
            changes.setattr(day.timeline, "_write_queue", queue)
            async with asyncio.timeout(5):
                await heart._read_body()
                await heart._maybe_consolidate_memory()
                await started.wait()
                assert heart._thought is not None
                heart._thought.task.cancel()
                await heart.wait_for_thought()
                await heart._collect_finished_thought()
                await heart._maybe_consolidate_memory()
                assert not heart.is_thinking
                assert day.cursor() == 0 and len(day.organs.requests) == 1
                day.clock.advance(timedelta(minutes=17))
                release.set()
                # Flush the same writer after the first transaction has settled.
                await day.timeline.audited_change(lambda _: (None, []))
                assert day.cursor() == first
                assert "60 分钟" in heart.describe_state()
                await cycle(heart)
                assert len(day.organs.requests) == 1
    finally:
        release.set()
        if queue is not None:
            await asyncio.to_thread(queue.close)
    await heart.shut_down()
    day.clock.advance(timedelta(minutes=50))
    reopened = day.wake()
    await cycle(reopened)
    assert "10 分钟" in reopened.describe_state()
    assert day.cursor() == first and len(day.records(EVENT_DAYTIME_CONSOLIDATION)) == 1


async def test_marker_write_failure_rolls_back_the_whole_batch(day: DayRig) -> None:
    heart = day.wake()
    day.add("uncommitted")
    with closing(sqlite3.connect(day.database)) as conn:
        conn.execute("""CREATE TRIGGER reject_daytime_marker BEFORE INSERT ON timeline
                         WHEN NEW.event_type = 'daytime_consolidation'
                         BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END""")
    await cycle(heart)
    assert day.cursor() == 0 and not day.records(EVENT_DAYTIME_CONSOLIDATION)
    assert "存储" in heart.describe_state()


async def test_consolidation_rollback_keeps_cursor_and_audit_together(
    day: DayRig, caplog: pytest.LogCaptureFixture
) -> None:
    runner = day.wake()._memory_consolidator
    assert runner is not None
    # An undated source uses the commit clock, so replaying it could refresh last_seen.
    item = HistoricalMemory(MemorySource("fixture", "memory", "paragraphs", (1,)), "A note")
    day.index.publish([item])
    batch = day.index.consolidation_batch(1)
    assert batch is not None
    prepared = (batch, None)

    async def submit() -> ConsolidationOutcome:
        return await runner.run(
            day.organs.call, ModelPreference.CHEAPEST, prepared=prepared, daytime=True
        )

    def cursor() -> tuple[int, int]:
        with closing(sqlite3.connect(day.database)) as conn:
            return conn.execute(
                "SELECT history_cursor, timeline_cursor FROM memory_consolidation_state"
            ).fetchone()

    with closing(sqlite3.connect(day.database)) as conn:
        conn.execute("""CREATE TRIGGER fail_marker AFTER INSERT ON timeline
                         WHEN NEW.event_type = 'daytime_consolidation'
                         BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END""")
        assert (await submit()).reason == "error"
        assert "synthetic audit failure" in caplog.text
        assert cursor() == batch.start
        assert not day.index.consolidated_candidates(1)
        assert not day.records(EVENT_DAYTIME_CONSOLIDATION)
        conn.execute("DROP TRIGGER fail_marker")

    day.clock.advance(timedelta(minutes=1))
    assert (await submit()).completed
    assert cursor() == batch.end
    [candidate] = day.index.consolidated_candidates(10)
    assert candidate.text == item.text and candidate.last_seen == day.clock.now().timestamp()
    [marker] = day.records(EVENT_DAYTIME_CONSOLIDATION)
    assert marker.metadata["committed_at"] == day.clock.now().isoformat()
    day.clock.advance(timedelta(hours=1))
    replay = await submit()
    assert not replay.completed and not replay.reason
    assert cursor() == batch.end
    [replayed] = day.index.consolidated_candidates(10)
    assert replayed.last_seen == candidate.last_seen
    assert day.records(EVENT_DAYTIME_CONSOLIDATION) == [marker]
    assert not day.organs.requests


async def test_web_and_qq_share_elapsed_hour(day: DayRig) -> None:
    heart = day.wake()
    source = heart._platform_summary_source
    assert source is not None
    source.store = InboxStore(day.database, day.clock)
    key = ConversationKey("qq", "100", "group", "300")
    source.allows = lambda candidate: candidate == key
    web = day.add("web")
    day.clock.advance(timedelta(seconds=1))
    incoming = Perception(
        "qq",
        "200",
        "group",
        VisibilityScope.GROUP,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("100", "group", "300", "m1"),
    )
    assert source.store.add(incoming, sender_name="friend", conversation_name="group")
    scope = key.language_scope_key(), VisibilityScope.GROUP
    await cycle(heart)
    assert day.cursor() == web
    day.clock.advance(timedelta(minutes=59))
    await cycle(heart)
    assert day.index.summary_reference(scope)[0] == 0
    day.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert day.index.summary_reference(scope)[0] == 1
    assert len(day.organs.requests) == 2


async def test_arrival_during_source_scan_keeps_slot_free(
    day: DayRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = day.wake()
    day.add("ready")
    await heart._read_body()
    source = heart._platform_summary_source
    assert source is not None
    original = source.scan_windows
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = threading.Event()

    def paused(
        size: int, retry_after: Mapping[SummaryScope, datetime] | None
    ) -> tuple[SummaryWindow | None, datetime | None]:
        result = original(size, retry_after)
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(5):
            raise TimeoutError("scan did not resume")
        return result

    monkeypatch.setattr(source, "scan_windows", paused)
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        group.create_task(heart._maybe_consolidate_memory())
        await entered.wait()
        try:
            assert not heart.is_thinking
            assert heart.submit(
                Perception(
                    "terminal", "local", "new", VisibilityScope.USER_ONLY, TrustLevel.VERIFIED_USER
                )
            )
        finally:
            release.set()
    assert not heart.is_thinking and not day.organs.requests and day.cursor() == 0


async def test_cancel_while_queued_does_not_charge_or_advance(
    day: DayRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    heart = day.wake()
    day.add("queued")
    await heart._read_body()
    queue = DatabaseWriteQueue(day.database)
    started, release = threading.Event(), threading.Event()

    def block(conn: sqlite3.Connection) -> None:
        started.set()
        if not release.wait(5):
            raise TimeoutError("test queue did not resume")

    try:
        with monkeypatch.context() as changes:
            changes.setattr(day.timeline, "_write_queue", queue)
            blocker = queue.submit("test.block", WritePriority.USER, block)
            assert await asyncio.to_thread(started.wait, 5)
            async with asyncio.timeout(5):
                await heart._maybe_consolidate_memory()
                runner = heart._memory_consolidator
                assert runner is not None
                while runner.due(day.clock.now()):
                    await asyncio.sleep(0)
                assert heart._thought is not None
                heart._thought.task.cancel()
                await heart.wait_for_thought()
                await heart._collect_finished_thought()
                release.set()
                await asyncio.wrap_future(blocker)
                await day.timeline.audited_change(lambda _: (None, []))
    finally:
        release.set()
        await asyncio.to_thread(queue.close)
    assert day.cursor() == 0 and not day.records(EVENT_DAYTIME_CONSOLIDATION)
    await cycle(heart)
    assert day.cursor() > 0 and len(day.records(EVENT_DAYTIME_CONSOLIDATION)) == 1


async def test_daytime_batch_and_reflection_share_one_slot_and_empty_scan_yields(
    day: DayRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def summarize(request: OrganRequest) -> OrganResponse:
        day.organs.requests.append(request)
        if request.context["task"] == "memory_consolidation":
            return OrganResponse(request.organ_id, _EMPTY)
        assert "白天练习" in request.prompt
        return OrganResponse(request.organ_id, "继续练习。")

    monkeypatch.setattr(day.organs, "call", summarize)
    day.people.ensure_user("阿明", [("terminal", "local"), ("web", "local")])
    heart = day.wake(reflect=True)
    day.clock.advance(timedelta(minutes=1))
    first = day.add("白天练习")
    await cycle(heart)
    assert day.cursor() == first and not day.records("reflection_attempt")
    await cycle(heart)
    assert [r.context["task"] for r in day.organs.requests] == [
        "memory_consolidation",
        "nightly_reflection",
    ]
    assert len(day.records("nightly_reflection")) == 1
    day.clock.advance(timedelta(hours=4))
    day.add("白天练习二")
    await heart.shut_down()
    heart = day.wake(size=2, reflect=True)
    day.clock.advance(timedelta(minutes=1))
    await cycle(heart)
    assert day.cursor() == first and len(day.records("nightly_reflection")) == 2
