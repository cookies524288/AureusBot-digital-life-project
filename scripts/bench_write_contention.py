"""Bounded R153 diagnostics on disposable benchmark data. Run explicitly with python -m."""

import argparse
import asyncio
import json
import sqlite3
import threading
import time
import zlib
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx

from aureus.common import AureusPaths, ManualClock
from aureus.common import sqlite as storage
from aureus.common.statistics import linear_percentile
from aureus.common.write_queue import DatabaseWriteQueue, WritePriority
from aureus.heartbeat import inbox_store
from aureus.heartbeat.perception import (
    ForwardLayer,
    MediaReference,
    MessageComponent,
    MessageRoute,
    Perception,
    TrustLevel,
    VisibilityScope,
)
from scripts import bench_web_load as bench
from scripts.bench_metrics import _write_sample
from scripts.bench_write_trace import Sampler

MILLION = bench.Scale(5000, 1000, 2000, 1_000_000, 5000, 20261129)
DISK = bench.Scale(600, 200, 120, 5000, 200, 20261129)
FROZEN = datetime(2026, 12, 25, 12, tzinfo=UTC)
ARMS = ("idle", "python_1", "python_2", "native_2", "idle")
REPLAY_ROUNDS = 16
COMPARISON_ROUNDS = 40


def _message(number: int, kind: str = "simple") -> Perception:
    attachments: tuple[MediaReference, ...] = ()
    components: tuple[MessageComponent, ...] = ()
    if kind != "simple":
        attachments = (MediaReference("image", "synthetic"),)
        components = (
            MessageComponent("text", 0, text="synthetic"),
            MessageComponent("image", 1, attachment_index=0),
            MessageComponent(
                "forward", 2, text="preview", forward_children=(ForwardLayer("synthetic"),)
            ),
        )
        if kind == "reply":
            components += (MessageComponent("reply", 3, target_message_id="probe-0"),)
    return Perception(
        "qq",
        "synthetic",
        "synthetic",
        VisibilityScope.PUBLIC,
        TrustLevel.VERIFIED_CONTACT,
        route=MessageRoute("probe", "group", "group", f"probe-{number}"),
        attachments=attachments,
        components=components,
    )


def _summary(values: list[float]) -> dict[str, float | int]:
    return {
        "count": len(values),
        "total_ms": sum(values),
        "max_ms": max(values),
        "p50_ms": linear_percentile(values, 0.5),
        "p95_ms": linear_percentile(values, 0.95),
    }


def _source(home: Path) -> Path:
    bench._read_bench_state(home / bench.STATE_FILE_NAME, MILLION)
    database = AureusPaths(home.resolve()).database_file
    if not database.is_file() or not database.resolve().is_relative_to(home.resolve()):
        raise ValueError("Use a completed, local million-message benchmark home.")
    if bench._sidecar_size(database, "-wal"):
        raise ValueError("The source must be closed and have no pending WAL.")
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as source:
        for identifier in (1, MILLION.inbox_messages):
            seeded = source.execute(
                "SELECT 1 FROM inbox_messages WHERE id = ? AND message_id = ?",
                (identifier, f"bench-message-{identifier - 1}"),
            ).fetchone()
            if seeded is None:
                raise ValueError("Missing generated benchmark boundary.")
    return database


@contextmanager
def _observe(database: Path) -> Iterator[list[storage.WriteTiming]]:
    writes: list[storage.WriteTiming] = []

    def append(sample: storage.WriteTiming) -> None:
        if sample.database == database and sample.operation == "inbox.add":
            writes.append(sample)

    storage.add_write_timing_observer(append)
    try:
        yield writes
    finally:
        storage.remove_write_timing_observer(append)


def _write_report(samples: list[storage.WriteTiming], origin: float) -> dict[str, object]:
    if not samples or any(not t.queued or t.caller_result != "committed" for t in samples):
        raise ValueError("Expected committed queue samples.")
    return {
        "holds": _summary([s.held_seconds * 1000 for s in samples]),
        "caller": _summary(
            [s.caller_seconds * 1000 for s in samples if s.caller_seconds is not None]
        ),
        "samples": [_write_sample(sample, origin) for sample in samples],
    }


@dataclass
class _Phases:
    """Time real operations without expanding the bound SQL or retaining the parameters."""

    planning: bool = True
    values: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    plans: dict[str, list[str]] = field(default_factory=dict)

    def timed(self, name: str, action: Callable[..., Any]) -> Callable[..., Any]:
        def measure(*args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            try:
                return action(*args, **kwargs)
            finally:
                role = (
                    "worker" if threading.current_thread().name == "aureus-db-writes" else "caller"
                )
                self.values[f"{role}.{name}"].append((time.monotonic() - started) * 1000)

        return measure

    @contextmanager
    def capture(self) -> Iterator[None]:
        with ExitStack() as stack:
            for name in ("asdict", "_message", "_attachment_data", "_resolve_components"):
                action = getattr(inbox_store, name, None)
                if action is not None:
                    stack.enter_context(patch.object(inbox_store, name, self.timed(name, action)))
            stack.enter_context(
                patch.object(
                    inbox_store, "json", SimpleNamespace(dumps=self.timed("json", json.dumps))
                )
            )
            yield


def _sql_phase(statement: str) -> str | None:
    normalized = " ".join(statement.lower().split())
    if normalized.startswith("select 1 from inbox_history_exclusions"):
        return "exclusion"
    if normalized.startswith("insert into inbox_conversations"):
        return "conversation_upsert"
    if normalized.startswith("select sender_id from inbox_messages"):
        return "reply_lookup"
    if normalized.startswith("insert into inbox_messages"):
        return "insert"
    if "where m.id = ?" in normalized:
        return "readback"
    return None


class _Cursor(sqlite3.Cursor):
    phase: str
    probe: _Phases

    def fetchone(self) -> Any:
        """Include fetch and statement completion as a separate sample."""
        return self.probe.timed(self.phase + ".fetch", super().fetchone)()


class _Connection(sqlite3.Connection):
    probe: _Phases | None = None

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        """Plan the same parameterized statements once, before collecting phase statistics."""
        probe = self.probe
        if probe is None or (name := _sql_phase(sql)) is None:
            return super().execute(sql, parameters)
        if probe.planning and name not in probe.plans:
            rows = super().execute("EXPLAIN QUERY PLAN " + sql, parameters)
            probe.plans[name] = [row[3] for row in rows]
        cursor = _Cursor(self)
        cursor.row_factory = self.row_factory
        cursor.probe, cursor.phase = probe, name
        probe.timed(name + ".execute", cursor.execute)(sql, parameters)
        return cursor


@contextmanager
def _memory_queue(scratch: Path, probe: _Phases | None = None) -> Iterator[DatabaseWriteQueue]:
    """Install a one-shot connection factory for the real queue's cold open only."""
    with closing(DatabaseWriteQueue(scratch)) as queue:
        connect = storage.open_connection

        def in_memory(_database: Path) -> sqlite3.Connection:
            with ExitStack() as stack:
                if probe is not None:
                    factory = partial(sqlite3.connect, factory=_Connection)
                    stack.enter_context(patch.object(sqlite3, "connect", factory))
                target = connect(Path(":memory:"))
            if isinstance(target, _Connection):
                target.probe = probe
            return target

        with patch.object(storage, "open_connection", in_memory):
            mode = queue.submit(
                "probe.warm",
                WritePriority.USER,
                lambda db: db.execute("PRAGMA journal_mode").fetchone()[0],
            ).result()
        if mode != "memory":
            raise RuntimeError("Memory probe requires the in-memory journal.")
        yield queue


def _warm_store(source: Path, queue: DatabaseWriteQueue) -> inbox_store.InboxStore:
    """Reset the same worker's memory image outside every measured interval."""
    store = inbox_store.InboxStore(queue.database, ManualClock(FROZEN), write_queue=queue)

    def restore(target: sqlite3.Connection) -> None:
        # SQLite backup needs the destination out of its transaction. The queue
        # invokes this callback on the owner thread immediately after commit.
        with closing(
            sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)
        ) as original:
            original.backup(target)
        if target.execute("PRAGMA journal_mode").fetchone()[0] != "memory":
            raise RuntimeError("Unexpected journal mode after backup.")

    queue.submit("probe.copy", WritePriority.USER, lambda db: db, after_commit=restore).result()
    if store.add(_message(0)) is None:
        raise RuntimeError("Duplicate warm-up message.")
    return store


def _phases(database: Path, workdir: Path) -> dict[str, Any]:
    probe = _Phases()
    results: dict[str, object] = {}
    scratch = workdir / "shell.sqlite3"
    with _memory_queue(scratch, probe) as queue, probe.capture():
        store = _warm_store(database, queue)
        if store.add(_message(1, "reply")) is None:
            raise RuntimeError("Missing plan sample.")
        probe.planning = False
        for index, kind in enumerate(("simple", "components", "reply")):
            probe.values.clear()
            messages = [_message(10 + index * 20 + i, kind) for i in range(12)]
            with _observe(scratch) as samples:
                origin = time.monotonic()
                for message in messages:
                    started = time.monotonic()
                    saved = store.add(message)
                    complete = time.monotonic()
                    if saved is None or saved.perception.attachments != message.attachments:
                        raise ValueError("Invalid receipt.")
                    if (
                        kind == "reply"
                        and saved.perception.components[-1].target_account_id != "synthetic"
                    ):
                        raise ValueError("Incorrect reply resolution.")
                    sample = samples[-1]
                    assert sample.monotonic_submitted is not None
                    probe.values["caller.before_submit"].append(
                        (sample.monotonic_submitted - started) * 1000
                    )
                    probe.values["caller.total"].append((complete - started) * 1000)
            results[kind] = {
                "durations": {key: _summary(values) for key, values in probe.values.items()},
                **_write_report(samples, origin),
            }
    return {
        "plans": probe.plans,
        "cases": results,
        "note": "Nested phase timings are inclusive. Do not add them.",
    }


def _compete(name: str, barrier: threading.Barrier, stop: threading.Event) -> int:
    payload = bytes(range(256)) * 1024
    native = name == "native_2"
    work = 0
    barrier.wait()
    while not stop.is_set():
        if native:
            zlib.compress(payload)
        else:
            value = 0
            for number in range(5000):
                value += number
        work += 1
    return work


def _arm(database: Path, queue: DatabaseWriteQueue, name: str) -> dict[str, object]:
    count = 0 if name == "idle" else int(name[-1])
    stop = threading.Event()
    origin = cpu = 0.0

    def start() -> None:
        nonlocal origin, cpu
        origin = time.monotonic()
        cpu = time.process_time()

    barrier = threading.Barrier(count + 1, action=start, timeout=4)
    messages = [_message(i + 1) for i in range(40)]
    store = _warm_store(database, queue)
    with (
        ThreadPoolExecutor(max_workers=max(count, 1)) as pool,
        _observe(queue.database) as samples,
    ):
        try:
            workers = [pool.submit(_compete, name, barrier, stop) for _ in range(count)]
            barrier.wait()
            for message in messages:
                if time.monotonic() >= origin + 4:
                    break
                if store.add(message) is None:
                    raise ValueError("Missing synthetic write.")
        finally:
            finished = time.monotonic()
            process_cpu = time.process_time() - cpu
            stop.set()
        work = [worker.result() for worker in workers]
    return {
        "condition": name,
        "elapsed_s": finished - origin,
        "process_cpu_s": process_cpu,
        "competitor_work": work,
        "drain_s": max(0, finished - origin - 4),
        **_write_report(samples, origin),
    }


def _memory(database: Path, workdir: Path) -> dict[str, object]:
    with _memory_queue(workdir / "shell.sqlite3") as queue:
        return {
            "journal": "memory",
            "arms": [
                _arm(database, queue, name) for order in (ARMS, reversed(ARMS)) for name in order
            ],
        }


@dataclass
class _Replay:
    """One fixed workload with bounded admission and explicit drain."""

    environment: bench.BenchEnvironment
    client: httpx.AsyncClient
    endpoints: list[bench.Endpoint]
    origin: float
    requests: dict[str, list[list[float]]] = field(default_factory=lambda: defaultdict(list))
    delays: list[list[float]] = field(default_factory=list)
    resident: list[int] = field(default_factory=list)
    pending_ages: list[float] = field(default_factory=list)

    def elapsed(self) -> float:
        return (time.monotonic() - self.origin) * 1000

    async def hit(self, endpoint: bench.Endpoint, worker: int) -> None:
        started = self.elapsed()
        if started < 10_000:
            status = await endpoint.request(self.client, worker)
            if not 200 <= status < 300:
                raise RuntimeError(f"Unexpected HTTP status {status}.")
            self.requests[endpoint.name].append([started, self.elapsed()])

    def insert(self, perception: Perception) -> None:
        if self.elapsed() < 10_000 and self.environment.inbox.add(perception) is None:
            raise ValueError("Missing synthetic message.")

    async def monitor(self, stop: asyncio.Event) -> None:
        queue = self.environment.write_queue
        assert queue is not None
        while not stop.is_set() and self.elapsed() < 10_000:
            due = self.elapsed() + 20
            await asyncio.sleep(0.020)
            self.delays.append([due, max(0, self.elapsed() - due)])
            resident = bench._resident_bytes()
            if resident is not None:
                self.resident.append(resident)
            _, age = queue.pending_snapshot()
            if age is not None:
                self.pending_ages.append(age * 1000)

    async def drive(self, rounds: int, overlap: bool) -> None:
        for number in range(rounds):
            if self.elapsed() >= 10_000:
                break
            perception = _message(number + 1)
            async with asyncio.TaskGroup() as tasks:
                if overlap:
                    tasks.create_task(asyncio.to_thread(self.insert, perception))
                for endpoint in self.endpoints:
                    for worker in range(endpoint.concurrency):
                        tasks.create_task(self.hit(endpoint, worker))
            if not overlap:
                await asyncio.to_thread(self.insert, perception)

    def result(
        self, rounds: int, writes: list[storage.WriteTiming], elapsed: float
    ) -> dict[str, object]:
        overlaps = Counter[str]()
        overlap_count = 0
        for sample in writes:
            assert sample.monotonic_started is not None and sample.monotonic_ended is not None
            start = (sample.monotonic_started - self.origin) * 1000
            end = (sample.monotonic_ended - self.origin) * 1000
            matching = [
                key
                for key, intervals in self.requests.items()
                if any(start < right and left < end for left, right in intervals)
            ]
            overlaps.update(matching)
            overlap_count += bool(matching)
        return {
            "complete": len(writes) == rounds
            and all(len(self.requests[e.name]) == e.concurrency * rounds for e in self.endpoints),
            "writes_overlapping_request": overlap_count,
            "writes_overlapping_by_endpoint": overlaps,
            "requests_ms": self.requests,
            "latency": {
                key: _summary([b - a for a, b in values])
                for key, values in self.requests.items()
                if values
            },
            "peak_resident_bytes": max(self.resident, default=None),
            "peak_observed_pending_age_ms": max(self.pending_ages, default=None),
            "loop_due_delay_ms": self.delays,
            "elapsed_ms": elapsed,
            "drain_ms": max(0, elapsed - 10_000),
            **_write_report(writes, self.origin),
        }


async def _drive(
    environment: bench.BenchEnvironment,
    client: httpx.AsyncClient,
    endpoints: list[bench.Endpoint],
    rounds: int,
    overlap: bool,
    trace: bool,
) -> dict[str, object]:
    stop, end = asyncio.Event(), threading.Event()
    origin = time.monotonic()
    cpu = time.process_time()
    replay = _Replay(environment, client, endpoints, origin)
    sampler = Sampler(environment, origin)
    with _observe(environment.paths.database_file) as writes:
        async with asyncio.TaskGroup() as group:
            group.create_task(replay.monitor(stop))
            if trace:
                group.create_task(asyncio.to_thread(sampler.run, end))
            try:
                await replay.drive(rounds, overlap)
                elapsed = replay.elapsed()
                process_cpu = time.process_time() - cpu
            finally:
                stop.set()
                end.set()
    return {
        "trace": sampler.report() if trace else None,
        "concurrent": overlap,
        "process_cpu_ms": process_cpu * 1000,
        **replay.result(rounds, writes, elapsed),
    }


async def _disk_arm(
    workdir: Path, endpoint: str | None, *, trace: bool, overlap: bool
) -> dict[str, object]:
    started = time.monotonic()
    with (
        patch.object(bench, "SystemClock", return_value=ManualClock(FROZEN)),
        bench.open_environment(workdir, DISK, wiring="runtime") as environment,
    ):
        transport = httpx.ASGITransport(app=environment.app)
        async with httpx.AsyncClient(
            transport=transport, base_url=bench.BENCH_ORIGIN, headers={"Origin": bench.BENCH_ORIGIN}
        ) as client:
            response = await client.post("/api/login", json={"password": bench.BENCH_PASSWORD})
            response.raise_for_status()
            targets = await bench.resolve_emoji_targets(client, bench.TARGET_EMOJI_COUNT)
            await asyncio.to_thread(bench.prewarm_hit_thumbnails, environment.emojis, targets)
            endpoints = bench._endpoints(environment, targets)
            rounds = REPLAY_ROUNDS
            if endpoint is not None:
                endpoints = [
                    e for e in endpoints if e.name == endpoint and e.name != "emoji_review"
                ]
                if not endpoints:
                    raise ValueError("Select one read endpoint present in the synthetic trace.")
                rounds = COMPARISON_ROUNDS
            await asyncio.to_thread(environment.inbox.add, _message(0))
            checksums: Counter[str] = Counter()

            async def fingerprint(result: httpx.Response) -> None:
                checksums[sha256(await result.aread()).hexdigest()] += 1

            if endpoint is not None:
                client.event_hooks["response"].append(fingerprint)
            startup = time.monotonic() - started
            report = await _drive(environment, client, endpoints, rounds, overlap, trace)
            report["startup_seconds"] = startup
            report["output_counts"] = checksums
            return report


def _disk(workdir: Path, endpoint: str | None) -> dict[str, Any]:
    arms = [
        asyncio.run(_disk_arm(workdir / str(i), endpoint, trace=trace, overlap=overlap))
        for i, (trace, overlap) in enumerate(
            [(False, True), (True, True)] if endpoint is None else [(False, True), (False, False)]
        )
    ]
    return {
        "arms": arms,
        "endpoint": endpoint,
        "scale": asdict(DISK),
        "equal_output": arms[0]["output_counts"] == arms[1]["output_counts"] if endpoint else None,
    }


def main(arguments: list[str] | None = None) -> int:
    """Write a single report into a new directory. No endurance or duration options."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("memory", "phases", "trace", "compare"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--endpoint")
    args = parser.parse_args(arguments)
    memory = args.mode in ("memory", "phases")
    if memory != (args.source is not None):
        parser.error("--source is required only for memory and phases")
    if (args.mode == "compare") != (args.endpoint is not None):
        parser.error("--endpoint is required only for compare")
    workdir: Path = args.workdir.resolve()
    if memory and workdir.is_relative_to(args.source.resolve()):
        parser.error("Choose a separate output directory outside the source home.")
    workdir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any]
    if memory:
        source = _source(args.source)
        result = (_memory if args.mode == "memory" else _phases)(source, workdir)
        result["scale"] = asdict(MILLION)
    else:
        result = _disk(workdir, args.endpoint)
    result.update(mode=args.mode, revision=bench._revision(), sqlite=sqlite3.sqlite_version)
    with (workdir / "report.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, allow_nan=False)
    if not memory and (
        not all(arm["complete"] for arm in result["arms"]) or result["equal_output"] is False
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
