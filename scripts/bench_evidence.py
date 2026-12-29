"""Validate comparable Web benchmark records for both D382 windows and D244 reports."""

import re
import sys
from dataclasses import fields
from typing import Any, TypeGuard

from aureus.common.sqlite import WritePhases
from aureus.common.write_queue import WritePriority
from aureus.web.session import TOUCH_WRITE_INTERVAL
from scripts import bench_web_load as bench
from scripts.bench_metrics import BACKGROUND_WRITERS, SAMPLE_CAPACITY

_LISTS = {
    f"{kind}_list_{suffix}{size}"
    for kind, suffix in (("emoji", ""), ("emoji", "format_"), ("expression", ""), ("jargon", ""))
    for size in (24, 48, 96)
}
_CONCURRENT = _LISTS | {
    "emoji_stats",
    "emoji_review",
    "thumbnail_hit",
    "thumbnail_cold",
    "inbox_conversations",
    "inbox_messages",
}
_PHASES = {item.name.removesuffix("_seconds") for item in fields(WritePhases)}
_RUNTIME_PRIORITIES = {
    "memory.emoji.review_catalog": WritePriority.USER,
    "inbox.add": WritePriority.FOREGROUND,
    "timeline.write": WritePriority.FOREGROUND,
    "memory.language.observe_samples": WritePriority.BACKGROUND,
}
_LABELS = {"wiring", "revision", "reader_pool_size", "enabled_writers", "completed"}
_RESULTS = {"committed", "error", "gate_timeout", "setup_error", "cancelled", "callback_error"}


def valid_duration(value: object) -> TypeGuard[int | float]:
    """Durations must be finite nonnegative numbers. Reject strings and booleans."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= sys.float_info.max
    )


def valid_counts(count: object, failed: object) -> bool:
    """Require integer counters for successes and failures."""
    return type(count) is int and type(failed) is int and count > 0 and 0 <= failed <= count


def validate_scale(scale: object) -> None:
    """Require all scale parameters, including the seed, without accepting bool as int."""
    keys = {item.name for item in fields(bench.Scale)}
    if (
        not isinstance(scale, dict)
        or scale.keys() != keys
        or any(type(value) is not int for value in scale.values())
        or any(scale[key] <= 0 for key in keys - {"seed"})
        or scale["emojis"] < 2
        or scale["vectors"] > scale["expressions"]
    ):
        raise ValueError("scale 无效")


def _latencies(stats: object) -> None:
    if not isinstance(stats, dict):
        raise ValueError("缺少耗时样本")
    previous: int | float = 0
    for field in ("p50_ms", "p95_ms", "p99_ms", "max_ms"):
        value = stats.get(field)
        if not valid_duration(value) or value < previous:
            raise ValueError(f"{field} 耗时无效或顺序错误")
        previous = value


def _check_counter(stats: dict[str, Any], key: str, allowed: set[str], count: int) -> None:
    counter = stats.get(key)
    if (
        not isinstance(counter, dict)
        or not counter.keys() <= allowed
        or any(type(v) is not int or v <= 0 for v in counter.values())
        or sum(counter.values()) != count
    ):
        raise ValueError(f"写入路径统计 {key} 不完整或不符")


def _validate_sample(
    sample: object, priority: WritePriority | None, connections: dict[str, int]
) -> None:
    queued = priority is not None
    scope = "begin_to_transaction_exit" if queued else "gate_acquired_to_release"
    if (
        not isinstance(sample, dict)
        or type(sample.get("sample_id")) is not int
        or sample["sample_id"] < 1
        or sample.get("queued") is not queued
        or sample.get("timing_scope") != scope
        or sample.get("priority") != priority
        or (queued and type(sample["priority"]) is not int)
        or not isinstance(sample.get("connection_mode"), str)
        or sample["connection_mode"] not in connections
        or sample.get("result") not in ("committed", "error", "gate_timeout")
        or sample.get("caller_result")
        not in ("committed", "error", "gate_timeout", "callback_error")
    ):
        raise ValueError("峰值写入来源、优先级或结果无效")
    for key in ("held_ms", "gate_held_ms", "gate_wait_ms", "queue_wait_ms", "caller_ms"):
        if not valid_duration(sample.get(key)):
            raise ValueError(f"写入峰值样本 {key} 无效")
    if (
        not sample["held_ms"] <= sample["gate_held_ms"] <= sample["caller_ms"]
        or (queued and not valid_duration(sample.get("setup_ms")))
        or (not queued and (sample["queue_wait_ms"] or sample.get("setup_ms") is not None))
        or (sample.get("writer_cpu_ms") is not None and not valid_duration(sample["writer_cpu_ms"]))
    ):
        raise ValueError("峰值样本的等待、占锁或调用时间无效")
    phases = sample.get("phases_ms")
    if phases is not None and (
        not isinstance(phases, dict)
        or phases.keys() != _PHASES
        or any(v is not None and not valid_duration(v) for v in phases.values())
    ):
        raise ValueError("峰值样本阶段耗时无效")


def _validate_write(operation: str, stats: object, wiring: str, limit: float) -> None:
    if not isinstance(stats, dict) or not valid_counts(
        stats.get("count"), stats.get("failed_count")
    ):
        raise ValueError("写入次数或失败次数无效")
    count, failures = stats["count"], stats["failed_count"]
    priority = _RUNTIME_PRIORITIES.get(operation) if wiring == "runtime" else None
    # D424 coalescing is retained across the session migration. Both revisions are comparable.
    if (
        wiring == "runtime"
        and operation == "session.touch"
        and stats.get("path_counts") != {"direct": count}
    ):
        priority = WritePriority.BACKGROUND
    queued = priority is not None
    scope = "begin_to_transaction_exit" if queued else "gate_acquired_to_release"
    _check_counter(stats, "path_counts", {"queued" if queued else "direct"}, count)
    _check_counter(stats, "scope_counts", {scope}, count)
    _check_counter(stats, "priority_counts", {str(priority) if queued else "direct"}, count)
    _check_counter(stats, "outcome_counts", _RESULTS, count)
    outcomes = stats["outcome_counts"]
    committed = outcomes.get("committed", 0)
    if (
        committed + failures != count
        or type(stats.get("committed_count")) is not int
        or stats["committed_count"] != committed + outcomes.get("callback_error", 0)
    ):
        raise ValueError("写入提交与失败计数不符")
    connections = {"cold", "reuse", "reopen"} if queued else {"direct"}
    _check_counter(stats, "connection_counts", connections, count)
    metrics = {"held", "gate_held", "caller", "gate_wait"}
    if queued:
        metrics.update(("queue_wait", "setup"))
    distributions = stats.get("distributions")
    if not isinstance(distributions, dict) or distributions.keys() != metrics:
        raise ValueError("写入耗时分布不全或与装配不符")
    for field, value in distributions.items():
        _latencies(value)
        if (
            not valid_counts(value.get("count"), value.get("failed_count"))
            or value["count"] != count
            or value["failed_count"] != failures
            or type(value.get("retained_count")) is not int
            or value["retained_count"] != min(SAMPLE_CAPACITY, count)
            or not valid_counts(count, value.get("over_limit_count"))
            or bool(value["over_limit_count"]) != (value["max_ms"] > limit)
        ):
            raise ValueError("写入耗时分布的样本、失败或超限计数无效")
        sample = value.get("max_sample")
        _validate_sample(sample, priority, stats["connection_counts"])
        if sample[f"{field}_ms"] != value["max_ms"] or (
            not failures
            and (sample["result"] != "committed" or sample["caller_result"] != "committed")
        ):
            raise ValueError("分布最大值或提交结果与对应样本不一致")
    for field, name in (
        ("held", "max_held_ms"),
        ("gate_wait", "max_wait_ms"),
        ("queue_wait", "max_queue_wait_ms"),
    ):
        expected = distributions[field]["max_ms"] if field in distributions else 0
        if not valid_duration(stats.get(name)) or stats[name] != expected:
            raise ValueError(f"{name} 与耗时分布不符")
    sample = stats.get("max_held_sample")
    _validate_sample(sample, priority, stats["connection_counts"])
    assert isinstance(sample, dict)
    held = distributions["held"]["max_sample"]
    if any(
        sample.get(key) != held.get(key)
        for key in (
            "sample_id",
            "held_ms",
            "gate_wait_ms",
            "queue_wait_ms",
            "writer_cpu_ms",
            "result",
            "gate_held_ms",
            "caller_ms",
            "caller_result",
            "phases_ms",
            "connection_mode",
            "setup_ms",
        )
    ):
        raise ValueError("最长持锁时间引用了不同的样本")


def require_writers(observed: set[str], duration: float, no_writers: bool) -> None:
    """Check periodic jobs across the full run, including jobs spanning short windows."""
    if "memory.emoji.review_catalog" not in observed:
        raise ValueError("缺少审批写入")
    if duration > TOUCH_WRITE_INTERVAL.total_seconds() and "session.touch" not in observed:
        raise ValueError("缺少会话活动写入")
    if no_writers:
        if observed.intersection(BACKGROUND_WRITERS) or any(
            name.startswith("memory.expression_index_") for name in observed
        ):
            raise ValueError("禁用的后台写入仍有样本")
        return
    intervals = (
        bench.INBOX_WRITE_INTERVAL,
        bench.LANGUAGE_OBSERVE_INTERVAL,
        bench.EXPRESSION_PUBLISH_INTERVAL,
        bench.TIMELINE_WRITE_INTERVAL,
    )
    for operation, seconds in zip(BACKGROUND_WRITERS, intervals, strict=True):
        if duration > seconds and operation not in observed:
            raise ValueError(f"缺少后台写入 {operation}")
    if duration > bench.EXPRESSION_PUBLISH_INTERVAL and not {
        "memory.expression_index_begin",
        "memory.expression_index_stage",
    }.issubset(observed):
        raise ValueError("缺少表达索引写入")


def _check_activity(row: dict[str, Any], wiring: str, previous_inbox_adds: int) -> None:
    final = row.get("window") == row.get("expected_windows")
    if wiring == "runtime":
        # Seeds rotate from group zero, background inserts from group one. Only a page
        # missing its lookahead row needs the pooled legacy timeline lookup.
        groups = bench.INBOX_CONVERSATION_COUNT
        seeded = (row["scale"]["inbox_messages"] + groups - 1) // groups
        added = previous_inbox_adds + row["writes"].get("inbox.add", {}).get("count", 0)
        full_page = seeded + added // groups > bench.MESSAGE_PAGE_LIMIT
        minimum_borrows = 0 if row.get("serial") or full_page else 1
        count, age = row.get("pending_count"), row.get("oldest_pending_ms")
        if (
            type(row.get("reader_borrows")) is not int
            or row["reader_borrows"] < minimum_borrows
            or type(count) is not int
            or count < 0
            or (final and count)
            or (count and not valid_duration(age))
            or (not count and age is not None)
        ):
            raise ValueError("运行模式读连接借用、队列深度或剩余任务不符")
    elif any(
        row.get(key) is not None
        for key in (
            "reader_borrows",
            "pending_count",
            "oldest_pending_ms",
        )
    ):
        raise ValueError("独立模式出现共享连接或写入队列")
    activity = row.get("session_activity")
    if (
        not isinstance(activity, dict)
        or any(
            type(activity.get(key)) is not int or activity[key] < 0
            for key in ("pending", "failed", "triggered", "persisted", "coalesced", "responses")
        )
        or activity["failed"]
        or (final and activity["pending"])
    ):
        raise ValueError("会话写入缺失、失败或未排空")
    if "window" not in row and (
        activity["triggered"] != activity["persisted"] + activity["coalesced"]
        or activity["triggered"] != activity["responses"]
        or activity["persisted"] != row["writes"].get("session.touch", {}).get("count", 0)
    ):
        raise ValueError("会话持久化次数与写入样本不符")


def validate_benchmark(
    row: dict[str, Any],
    *,
    serial: bool,
    expected_wiring: str | None,
    limit: float,
    previous_inbox_adds: int = 0,
) -> tuple[str, str] | None:
    """Read historical records but require complete labels for a new comparison."""
    if expected_wiring is None and not _LABELS.intersection(row):
        return None
    wiring = row.get("wiring")
    revision = row.get("revision")
    pool_size = row.get("reader_pool_size")
    disabled = row.get("no_writers")
    writers = row.get("enabled_writers")
    if (
        wiring not in ("runtime", "standalone")
        or (expected_wiring is not None and wiring != expected_wiring)
        or not isinstance(revision, str)
        or not re.fullmatch("[0-9a-f]{40}", revision)
        or type(pool_size) is not int
        or pool_size != (bench.RUNTIME_READER_COUNT if wiring == "runtime" else 0)
        or not isinstance(disabled, bool)
        or not isinstance(writers, list)
        or not all(isinstance(item, str) for item in writers)
        or sorted(writers) != ([] if disabled else sorted(BACKGROUND_WRITERS))
    ):
        raise ValueError("装配、版本、连接池或启用的写入器不符")
    validate_scale(row.get("scale"))
    duration = row.get("duration_seconds")
    if (
        row.get("completed") is not True
        or row.get("serial", False) is not serial
        or not valid_duration(duration)
        or duration <= 0
        or (
            serial
            and (
                not disabled
                or duration > 120
                or type(row.get("requests_per_endpoint")) is not int
                or (expected_wiring is not None and row["requests_per_endpoint"] != 100)
            )
        )
    ):
        raise ValueError("采样模式、完成标记或时长无效")
    endpoints = row.get("endpoints")
    if not isinstance(endpoints, dict) or endpoints.keys() != (_LISTS if serial else _CONCURRENT):
        raise ValueError("端点集合不完整")
    for stats in endpoints.values():
        _latencies(stats)
        if serial and stats.get("count") != row["requests_per_endpoint"]:
            raise ValueError("串行端点的请求数不符")
    writes = row.get("writes")
    if not isinstance(writes, dict):
        raise ValueError("缺少写入样本")
    for operation, write in writes.items():
        _validate_write(operation, write, wiring, limit)
    _check_activity(row, wiring, previous_inbox_adds)
    return wiring, revision
