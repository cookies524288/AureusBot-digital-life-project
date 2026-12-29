"""Bounded write evidence for synthetic Web benchmark windows (D512)."""

import random
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Lock

from aureus.common.sqlite import QUEUED_WRITE_HOLD_LIMIT_SECONDS, WriteTiming
from aureus.common.statistics import linear_percentile

BACKGROUND_WRITERS = (
    "inbox.add",
    "memory.language.observe_samples",
    "memory.expression_index_commit",
    "timeline.write",
)
SAMPLE_CAPACITY = 4096


def _ms(seconds: float | None) -> float | None:
    return seconds * 1000 if seconds is not None else None


def _scope(timing: WriteTiming) -> str:
    return "begin_to_transaction_exit" if timing.queued else "gate_acquired_to_release"


def _interval(start: float | None, end: float | None, origin: float) -> list[float] | None:
    if start is None or end is None:
        return None
    return [(start - origin) * 1000, (end - origin) * 1000]


def _write_sample(timing: WriteTiming, origin: float) -> dict[str, object]:
    """Keep each peak tied to one operation. Never serialize its database path."""
    sample: dict[str, object] = {
        "result": timing.result,
        "queued": timing.queued,
        "timing_scope": _scope(timing),
        "gate_wait_ms": timing.waited_seconds * 1000,
        "queue_wait_ms": timing.queue_waited_seconds * 1000,
        "writer_cpu_ms": _ms(timing.writer_cpu_seconds),
        "phases_ms": None
        if timing.phases is None
        else {
            key.removesuffix("_seconds"): _ms(value) for key, value in asdict(timing.phases).items()
        },
    }
    if timing.sample_id is not None:
        submitted = timing.monotonic_submitted
        acquired = timing.monotonic_gate_acquired
        pickup = (
            submitted + timing.queue_waited_seconds
            if submitted is not None and timing.queued and timing.result != "cancelled"
            else None
        )
        sample.update(
            sample_id=timing.sample_id,
            priority=timing.priority,
            writer_thread_id=timing.writer_thread_id,
            connection_mode=timing.connection_mode,
            caller_result=timing.caller_result,
            held_ms=timing.held_seconds * 1000,
            gate_held_ms=_ms(timing.gate_held_seconds),
            setup_ms=_ms(timing.setup_seconds),
            caller_ms=_ms(timing.caller_seconds),
            interval_ms=_interval(timing.monotonic_started, timing.monotonic_ended, origin),
            gate_interval_ms=_interval(
                timing.monotonic_gate_acquired, timing.monotonic_gate_released, origin
            ),
            caller_interval_ms=_interval(
                timing.monotonic_submitted, timing.monotonic_completed, origin
            ),
            queue_wait_interval_ms=_interval(submitted, pickup, origin),
            setup_interval_ms=_interval(
                pickup,
                pickup + timing.setup_seconds
                if pickup is not None and timing.setup_seconds is not None
                else None,
                origin,
            ),
            gate_wait_interval_ms=_interval(
                acquired - timing.waited_seconds if acquired is not None else None,
                acquired,
                origin,
            ),
        )
    elif timing.monotonic_started is not None and timing.monotonic_ended is not None:
        # Legacy windows convert historical timestamps at serialization.
        sample.update(
            monotonic_started=timing.monotonic_started, monotonic_ended=timing.monotonic_ended
        )
    return sample


@dataclass
class _Distribution:
    count: int = 0
    failed: int = 0
    over_limit: int = 0
    maximum: float = 0.0
    peak: WriteTiming | None = None
    values: list[float] = field(default_factory=list)

    def add(self, seconds: float, timing: WriteTiming, rng: random.Random) -> None:
        self.count += 1
        self.failed += (timing.caller_result or timing.result) != "committed"
        self.over_limit += seconds > QUEUED_WRITE_HOLD_LIMIT_SECONDS
        if self.peak is None or seconds > self.maximum:
            self.peak = timing
            self.maximum = seconds
        # Reservoir sampling (Algorithm R) bounds storage after 4,096 observations.
        if len(self.values) < SAMPLE_CAPACITY:
            self.values.append(seconds * 1000)
        elif (slot := rng.randrange(self.count)) < SAMPLE_CAPACITY:
            self.values[slot] = seconds * 1000

    def report(self, origin: float) -> dict[str, object]:
        assert self.peak is not None
        return {
            "count": self.count,
            "failed_count": self.failed,
            "over_limit_count": self.over_limit,
            "retained_count": len(self.values),
            "p50_ms": linear_percentile(self.values, 0.50),
            "p95_ms": linear_percentile(self.values, 0.95),
            "p99_ms": linear_percentile(self.values, 0.99),
            "max_ms": self.maximum * 1000,
            "max_sample": _write_sample(self.peak, origin),
        }


@dataclass
class _Operation:
    paths: Counter[str] = field(default_factory=Counter)
    scopes: Counter[str] = field(default_factory=Counter)
    priorities: Counter[str] = field(default_factory=Counter)
    connections: Counter[str] = field(default_factory=Counter)
    outcomes: Counter[str] = field(default_factory=Counter)
    committed: int = 0
    distributions: dict[str, _Distribution] = field(
        default_factory=lambda: defaultdict(_Distribution)
    )

    def record(self, timing: WriteTiming, rng: random.Random) -> None:
        self.paths["queued" if timing.queued else "direct"] += 1
        self.scopes[_scope(timing)] += 1
        if timing.priority is not None or not timing.queued:
            self.priorities[str(timing.priority) if timing.queued else "direct"] += 1
        if timing.connection_mode is not None:
            self.connections[timing.connection_mode] += 1
        if timing.caller_result is not None:
            self.outcomes[timing.caller_result] += 1
        self.committed += timing.result == "committed"
        reached_gate = timing.result not in {"cancelled", "setup_error"}
        for name, seconds in (
            (
                "held",
                timing.held_seconds
                if timing.monotonic_started is not None or timing.result == "committed"
                else None,
            ),
            ("gate_held", timing.gate_held_seconds),
            ("gate_wait", timing.waited_seconds if reached_gate else None),
            ("caller", timing.caller_seconds),
            (
                "queue_wait",
                timing.queue_waited_seconds
                if timing.queued and timing.result != "cancelled"
                else None,
            ),
            ("setup", timing.setup_seconds),
        ):
            if seconds is not None:
                self.distributions[name].add(seconds, timing, rng)

    def report(self, origin: float) -> dict[str, object]:
        return {
            "path_counts": dict(self.paths),
            "scope_counts": dict(self.scopes),
            "connection_counts": dict(self.connections),
            "priority_counts": dict(self.priorities),
            "outcome_counts": dict(self.outcomes),
            "committed_count": self.committed,
            "distributions": {
                name: stats.report(origin) for name, stats in self.distributions.items()
            },
        }


@dataclass
class WriteStats:
    """Count observed attempts exactly, with a bounded reservoir for each latency."""

    database: Path | None = None
    origin: float = 0.0
    counts: Counter[str] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)
    max_waited: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_queue_waited: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_held: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    max_held_sample: dict[str, dict[str, object]] = field(default_factory=dict)
    _operations: dict[str, _Operation] = field(default_factory=lambda: defaultdict(_Operation))
    _rng: random.Random = field(default_factory=lambda: random.Random(0))
    _lock: Lock = field(default_factory=Lock)

    def record(self, timing: WriteTiming) -> None:
        """Take each worker's result once in its completion window."""
        if self.database is not None and timing.database != self.database:
            return
        operation = timing.operation
        with self._lock:
            self.counts[operation] += 1
            if (timing.caller_result or timing.result) != "committed":
                self.failures[operation] += 1
            self.max_waited[operation] = max(self.max_waited[operation], timing.waited_seconds)
            self.max_queue_waited[operation] = max(
                self.max_queue_waited[operation], timing.queue_waited_seconds
            )
            previous = self.max_held.get(operation)
            if previous is None or timing.held_seconds > previous:
                self.max_held[operation] = timing.held_seconds
                self.max_held_sample[operation] = _write_sample(timing, self.origin)
            if timing.sample_id is not None:
                self._operations[operation].record(timing, self._rng)

    def report(self, *, reset: bool = False) -> dict[str, dict[str, object]]:
        """Snapshot all fields under one lock, then rotate just the completed window."""
        with self._lock:
            report = {
                operation: {
                    "count": count,
                    "failed_count": self.failures[operation],
                    "max_wait_ms": self.max_waited[operation] * 1000,
                    "max_queue_wait_ms": self.max_queue_waited[operation] * 1000,
                    "max_held_ms": self.max_held[operation] * 1000,
                    "max_held_sample": dict(self.max_held_sample[operation]),
                    **(
                        self._operations[operation].report(self.origin)
                        if operation in self._operations
                        else {}
                    ),
                }
                for operation, count in sorted(self.counts.items())
            }
            if reset:
                self.counts.clear()
                self.failures.clear()
                self.max_waited.clear()
                self.max_queue_waited.clear()
                self.max_held.clear()
                self.max_held_sample.clear()
                self._operations.clear()
            return report
