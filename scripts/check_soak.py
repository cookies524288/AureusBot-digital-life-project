"""Review benchmark windows for sampling completeness and write performance."""

import argparse
import json
import math
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from aureus.common.sqlite import WritePhases
from scripts import bench_evidence, release_gate
from scripts.bench_web_load import Scale

_PHASE_KEYS = {item.name.removesuffix("_seconds") for item in fields(WritePhases)}
_LATENCIES = ("p50_ms", "p95_ms", "p99_ms", "max_ms")
_SIDECAR_SIZES = ("wal_bytes", "shm_bytes")


def _read_row(line: bytes) -> dict[str, Any]:
    if not line.endswith(b"\n"):
        raise ValueError("分窗记录未完整写入")
    return release_gate._read_json_object(line)


def _identity(row: dict[str, Any]) -> tuple[str, Scale, bool]:
    source = row.get("aureus_package")
    if (
        not isinstance(source, str)
        or "\0" in source
        or not (PurePosixPath(source).is_absolute() or PureWindowsPath(source).is_absolute())
        or PureWindowsPath(source).parts[-2:] != ("aureus", "__init__.py")
    ):
        raise ValueError("aureus_package 不是绝对包入口路径")
    bench_evidence.validate_scale(row.get("scale"))
    mode = row.get("no_writers")
    if not isinstance(mode, bool):
        raise ValueError("no_writers 必须为布尔值")
    return source, Scale(**row["scale"]), mode


def _stats(value: object, field_name: str) -> dict[str, dict[str, Any]]:
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{field_name} 缺少样本")
    for name, stats in value.items():
        if not name.strip() or "/" in name or "\\" in name or not isinstance(stats, dict):
            raise ValueError(f"{field_name} 名称或样本无效")
    return value


def _requests(stats: object, count_key: str) -> int:
    if (
        not isinstance(stats, dict)
        or not release_gate._valid_counts(stats.get(count_key), stats.get("non_2xx"))
        or stats["non_2xx"] != 0
    ):
        raise ValueError("请求样本数无效或存在非 2xx 请求")
    return stats[count_key]


def _peak_sample(stats: dict[str, Any]) -> dict[str, Any] | None:
    if "max_held_sample" not in stats:
        return None
    sample = stats["max_held_sample"]
    if not isinstance(sample, dict) or not isinstance(sample.get("queued"), bool):
        raise ValueError("max_held_sample 无效")
    scope = "begin_to_transaction_exit" if sample["queued"] else "gate_acquired_to_release"
    if (
        sample.get("timing_scope") != scope
        or sample.get("result")
        not in ("committed", "error", "gate_timeout", "setup_error", "cancelled")
        or not release_gate._valid_duration(sample.get("queue_wait_ms"))
        or not release_gate._valid_duration(sample.get("gate_wait_ms"))
        or sample["gate_wait_ms"] > stats["max_wait_ms"]
        or ("max_queue_wait_ms" in stats and sample["queue_wait_ms"] > stats["max_queue_wait_ms"])
        or (not sample["queued"] and sample["queue_wait_ms"] != 0)
    ):
        raise ValueError("最长持有样本的计时口径、结果或等待时间无效")
    phases = sample.get("phases_ms")
    if "phases_ms" not in sample or (
        phases is not None
        and (
            not isinstance(phases, dict)
            or phases.keys() != _PHASE_KEYS
            or any(
                value is not None and not release_gate._valid_duration(value)
                for value in phases.values()
            )
        )
    ):
        raise ValueError("phases_ms 阶段数据无效")
    keys = ("result", "queued", "timing_scope", "gate_wait_ms", "queue_wait_ms", "phases_ms")
    if "writer_cpu_ms" in sample:
        cpu = sample["writer_cpu_ms"]
        if cpu is not None and not release_gate._valid_duration(cpu):
            raise ValueError("writer_cpu_ms 无效")
        keys = (*keys, "writer_cpu_ms")
    return {
        key: sample[key]
        for key in (
            *keys,
            "sample_id",
            "held_ms",
            "gate_held_ms",
            "caller_ms",
            "setup_ms",
            "priority",
            "connection_mode",
            "caller_result",
        )
        if key in sample
    }


def _record_failures(
    peak: dict[str, Any], stats: dict[str, Any], sample: dict[str, Any] | None, window: int
) -> bool:
    """Count failed windows even when a legacy report preserved only the slowest result."""
    sample_failed = sample is not None and (
        sample["result"] != "committed" or sample.get("caller_result", "committed") != "committed"
    )
    if "failed_count" in stats:
        failed = stats["failed_count"]
        if not release_gate._valid_counts(stats["count"], failed):
            raise ValueError("写入失败次数无效")
        if (sample_failed and failed == 0) or (
            sample is not None and not sample_failed and failed == stats["count"]
        ):
            raise ValueError("写入失败次数与最长持有样本结果矛盾")
        if peak["failed_count"] is not None:
            peak["failed_count"] += failed
        observed = failed > 0
    else:
        peak["failed_count"] = None
        observed = sample_failed
    if observed:
        peak["failed_windows"] += 1
        peak.setdefault("first_failure_window", window)
    return observed


@dataclass
class _Summary:
    """Keep bounded resource trends and per-operation peaks without retaining raw rows."""

    requests: int = 0
    over_limit_windows: int = 0
    failed_write_windows: int = 0
    resources: dict[str, dict[str, int]] = field(default_factory=dict)
    endpoints: dict[str, dict[str, int | float]] = field(default_factory=dict)
    writes: dict[str, dict[str, Any]] = field(default_factory=dict)

    def add_resources(self, row: dict[str, Any], window: int) -> None:
        """Record only observed values, including the first window of each peak."""
        for key in (
            "active_tasks",
            "python_heap_bytes",
            "database_bytes",
            "resident_bytes",
            *_SIDECAR_SIZES,
        ):
            value = row.get(key)
            if key == "resident_bytes" and value is None:
                continue
            if key in _SIDECAR_SIZES and key not in row:
                continue
            minimum = 0 if key in _SIDECAR_SIZES else 1
            if type(value) is not int or value < minimum:
                raise ValueError(f"{key} 必须为不小于 {minimum} 的整数")
            trend = self.resources.setdefault(
                key, {"first": value, "first_window": window, "samples": 0}
            )
            trend["samples"] += 1
            trend.update(last=value, last_window=window)
            if "max" not in trend or value > trend["max"]:
                trend.update(max=value, max_window=window)

    def add_requests(self, row: dict[str, Any], window: int) -> None:
        """逐窗核对请求样本，保留各指标最差窗口及首次峰值窗口。"""
        endpoints = _stats(row.get("endpoints"), "endpoints")
        if self.endpoints and endpoints.keys() != self.endpoints.keys():
            raise ValueError("端点集合发生变化")
        count = 0
        for name, stats in endpoints.items():
            count += _requests(stats, "count")
            previous: int | float = 0
            for key in _LATENCIES:
                value = stats.get(key)
                if not release_gate._valid_duration(value) or value < previous:
                    raise ValueError(f"端点 {key} 耗时无效或顺序错误")
                previous = value
            peak = self.endpoints.setdefault(name, {})
            for metric in ("p95", "p99"):
                key = f"{metric}_ms"
                if key not in peak or stats[key] > peak[key]:
                    peak[key] = stats[key]
                    peak[f"{metric}_window"] = window
            if "max_ms" not in peak or stats["max_ms"] > peak["max_ms"]:
                peak["max_ms"] = stats["max_ms"]
                peak["max_window"] = window
        if _requests(row.get("totals"), "requests") != count:
            raise ValueError("totals 与端点合计不一致")
        self.requests += count

    def add_writes(self, row: dict[str, Any], window: int) -> None:
        """最长持有只取同次样本；同一窗内多个操作超限也只计一窗。"""
        exceeded = False
        failed = False
        for name, stats in _stats(row.get("writes"), "writes").items():
            count, held = stats.get("count"), stats.get("max_held_ms")
            if (
                type(count) is not int
                or count <= 0
                or not release_gate._valid_duration(held)
                or not release_gate._valid_duration(stats.get("max_wait_ms"))
                or (
                    "max_queue_wait_ms" in stats
                    and not release_gate._valid_duration(stats["max_queue_wait_ms"])
                )
            ):
                raise ValueError("写入次数、等待或持有耗时无效")
            sample = _peak_sample(stats)
            peak = self.writes.setdefault(
                name, {"count": 0, "over_limit_windows": 0, "failed_count": 0, "failed_windows": 0}
            )
            peak["count"] += count
            if _record_failures(peak, stats, sample, window):
                failed = True
            for metric in ("max_wait", "max_queue_wait"):
                key = f"{metric}_ms"
                if key in stats and (key not in peak or stats[key] > peak[key]):
                    peak[key] = stats[key]
                    peak[f"{metric}_window"] = window
            if "max_held_ms" not in peak or held > peak["max_held_ms"]:
                peak.update(max_held_ms=held, max_held_window=window, max_held_sample=sample)
            if held > release_gate.BACKEND_WRITE_HELD_MS:
                peak["over_limit_windows"] += 1
                exceeded = True
        self.over_limit_windows += int(exceeded)
        self.failed_write_windows += int(failed)


def check_report(
    report: Path, *, duration: int, window_seconds: int, expected_wiring: str | None = None
) -> dict[str, object]:
    """复核完整分窗报告；任何一窗不合格都不给出部分结论。"""
    expected = duration // window_seconds
    summary = _Summary()
    identity = None
    candidate = release_gate._git_output("rev-parse", "HEAD") if expected_wiring else None
    labels = None
    elapsed = 0.0
    number = 0
    with report.open("rb") as stream:
        for number, line in enumerate(stream, start=1):
            try:
                row = _read_row(line)
                if number > expected:
                    raise ValueError("存在多余窗口")
                for key, target in (
                    ("window", number),
                    ("expected_windows", expected),
                    ("window_seconds", window_seconds),
                ):
                    if type(row.get(key)) is not int or row[key] != target:
                        raise ValueError(f"{key} 必须为 {target}")
                if row.get("ok") is not True or row.get("missing_endpoints") != []:
                    raise ValueError("窗口未成功或存在端点缺样")
                summary.add_resources(row, number)
                actual = row.get("duration_seconds")
                if not release_gate._valid_duration(actual) or actual <= 0:
                    raise ValueError("duration_seconds 必须为有限正数")
                elapsed += actual
                source, scale, disabled = _identity(row)
                labels = bench_evidence.validate_benchmark(
                    row,
                    serial=False,
                    expected_wiring=expected_wiring,
                    limit=release_gate.BACKEND_WRITE_HELD_MS,
                    previous_inbox_adds=summary.writes.get("inbox.add", {}).get("count", 0),
                )
                if labels is not None:
                    if not release_gate._is_candidate_package(source):
                        raise ValueError("报告使用了其他工作树的包")
                    if expected_wiring and (labels[1] != candidate or disabled):
                        raise ValueError("报告版本或标准后台写入模式不符")
                    bench_evidence.require_writers(set(row["writes"]), window_seconds, disabled)
                current = source, scale, disabled, labels
                if identity is not None and current != identity:
                    raise ValueError("包来源、规模或写入模式发生变化")
                identity = current
                summary.add_requests(row, number)
                summary.add_writes(row, number)
            except ValueError as error:
                raise ValueError(f"第 {number} 行：{error}") from error
    if number != expected:
        raise ValueError(f"文件只有 {number} 窗，预期 {expected} 窗")
    if not math.isfinite(elapsed) or elapsed < duration:
        raise ValueError("文件实际总时长不足或无效")
    if labels is not None and identity:
        bench_evidence.require_writers(set(summary.writes), duration, identity[2])
    slow = [
        name
        for name, stats in summary.endpoints.items()
        if not release_gate._is_list_endpoint(name)
        and stats["p95_ms"] > release_gate.BACKEND_P95_MS
    ]
    complete = all(write["failed_count"] is not None for write in summary.writes.values())
    passed = None
    if summary.over_limit_windows or summary.failed_write_windows:
        passed = False
    elif complete:
        passed = True
    return {
        "wiring": labels[0] if labels else None,
        "revision": labels[1] if labels else None,
        "slow_non_list_endpoints": slow,
        "sampling_complete": True,
        "write_performance_passed": passed,
        "write_failures_complete": complete,
        "failed_write_windows": summary.failed_write_windows,
        "resources": summary.resources,
        "windows": number,
        "duration_seconds": elapsed,
        "requests": summary.requests,
        "endpoints": summary.endpoints,
        "writes": summary.writes,
        "write_limit_ms": release_gate.BACKEND_WRITE_HELD_MS,
        "over_limit_windows": summary.over_limit_windows,
        "note": (
            "P95/P99 是各自最差窗口值。缺少写入失败计数时，仅统计已知失败窗口，"
            "不能判定写入通过。"
            "不能替代原压测退出码、证明候选版本或判定发布通过。"
        ),
    }


def main(arguments: list[str] | None = None) -> int:
    """读取已有报告，成功时向标准输出写一份 JSON 汇总。"""
    parser = argparse.ArgumentParser(
        description="只读复核分窗报告，默认检查采样完整性，可加验写入表现。", allow_abbrev=False
    )
    parser.add_argument("report", type=Path, metavar="REPORT")
    parser.add_argument("--duration", required=True, type=int)
    parser.add_argument("--window-seconds", required=True, type=int)
    parser.add_argument(
        "--expect-wiring",
        choices=("standalone", "runtime"),
        help="核对当前候选的标准写入负载与装配，拒绝未标记的历史记录",
    )
    parser.add_argument(
        "--strict", action="store_true", help="写入超限、写入失败或缺少失败计数时也返回失败"
    )
    options = parser.parse_args(arguments)
    if (
        options.duration <= 0
        or options.window_seconds <= 0
        or options.duration % options.window_seconds
    ):
        parser.error("--duration 和 --window-seconds 必须为正整数，且窗长须整除总时长")
    try:
        summary = check_report(
            options.report,
            duration=options.duration,
            window_seconds=options.window_seconds,
            expected_wiring=options.expect_wiring,
        )
    except OSError as error:
        print(f"无法读取报告文件（{type(error).__name__}）", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"报告复核失败：{error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    if options.strict and (
        summary["write_performance_passed"] is not True
        or (summary["wiring"] is not None and summary["slow_non_list_endpoints"])
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
