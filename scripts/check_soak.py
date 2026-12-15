"""只读复核 bench_web_load 的分窗 JSONL；仅判断采样完整性，不作发布放行。"""

import argparse
import json
import math
import sys
from dataclasses import dataclass, field, fields
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Never

from aureus.common.sqlite import WritePhases
from scripts import release_gate
from scripts.bench_web_load import Scale

_SCALE_KEYS = {item.name for item in fields(Scale)}
_PHASE_KEYS = {item.name.removesuffix("_seconds") for item in fields(WritePhases)}
_LATENCIES = ("p50_ms", "p95_ms", "p99_ms", "max_ms")


def _reject_constant(_value: str) -> Never:
    raise ValueError("非法 JSON 数值")


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 字段重复")
    return result


def _read_row(line: bytes) -> dict[str, Any]:
    if not line.endswith(b"\n"):
        raise ValueError("分窗记录未完整写入")
    try:
        row = json.loads(
            line.decode("utf-8"), parse_constant=_reject_constant, object_pairs_hook=_object
        )
    except (ValueError, RecursionError) as error:
        raise ValueError("不是有效的 UTF-8 JSON 记录") from error
    if not isinstance(row, dict):
        raise ValueError("每行必须是一个对象")
    return row


def _identity(row: dict[str, Any]) -> tuple[str, Scale, bool]:
    source = row.get("aureus_package")
    if (
        not isinstance(source, str)
        or "\0" in source
        or not (PurePosixPath(source).is_absolute() or PureWindowsPath(source).is_absolute())
        or PureWindowsPath(source).parts[-2:] != ("aureus", "__init__.py")
    ):
        raise ValueError("aureus_package 不是绝对包入口路径")
    scale = row.get("scale")
    if (
        not isinstance(scale, dict)
        or scale.keys() != _SCALE_KEYS
        or any(type(value) is not int for value in scale.values())
        or any(scale[key] <= 0 for key in _SCALE_KEYS - {"seed"})
        or scale["emojis"] < 2
        or scale["vectors"] > scale["expressions"]
    ):
        raise ValueError("scale 无效")
    mode = row.get("no_writers")
    if not isinstance(mode, bool):
        raise ValueError("no_writers 必须为布尔值")
    return source, Scale(**scale), mode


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
        or sample.get("result") not in ("committed", "error", "gate_timeout")
        or not release_gate._valid_duration(sample.get("queue_wait_ms"))
        or not release_gate._valid_duration(sample.get("gate_wait_ms"))
        or sample["gate_wait_ms"] > stats["max_wait_ms"]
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
    return {key: sample[key] for key in keys}


@dataclass
class _Summary:
    """跨窗只保存每个端点和写操作的峰值，不保留原始行。"""

    requests: int = 0
    over_limit_windows: int = 0
    endpoints: dict[str, dict[str, int | float]] = field(default_factory=dict)
    writes: dict[str, dict[str, Any]] = field(default_factory=dict)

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
        for name, stats in _stats(row.get("writes"), "writes").items():
            count, held = stats.get("count"), stats.get("max_held_ms")
            if (
                type(count) is not int
                or count <= 0
                or not release_gate._valid_duration(held)
                or not release_gate._valid_duration(stats.get("max_wait_ms"))
            ):
                raise ValueError("写入次数、等待或持有耗时无效")
            sample = _peak_sample(stats)
            peak = self.writes.setdefault(name, {"count": 0, "over_limit_windows": 0})
            peak["count"] += count
            if "max_held_ms" not in peak or held > peak["max_held_ms"]:
                peak.update(max_held_ms=held, max_held_window=window, max_held_sample=sample)
            if held > release_gate.BACKEND_WRITE_HELD_MS:
                peak["over_limit_windows"] += 1
                exceeded = True
        self.over_limit_windows += int(exceeded)


def check_report(report: Path, *, duration: int, window_seconds: int) -> dict[str, object]:
    """复核完整分窗报告；任何一窗不合格都不给出部分结论。"""
    expected = duration // window_seconds
    summary = _Summary()
    identity = None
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
                for key in ("active_tasks", "python_heap_bytes", "database_bytes"):
                    if type(row.get(key)) is not int or row[key] <= 0:
                        raise ValueError(f"{key} 必须为正整数")
                actual = row.get("duration_seconds")
                if not release_gate._valid_duration(actual) or actual <= 0:
                    raise ValueError("duration_seconds 必须为有限正数")
                elapsed += actual
                current = _identity(row)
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
    return {
        "sampling_complete": True,
        "windows": number,
        "duration_seconds": elapsed,
        "requests": summary.requests,
        "endpoints": summary.endpoints,
        "writes": summary.writes,
        "write_limit_ms": release_gate.BACKEND_WRITE_HELD_MS,
        "over_limit_windows": summary.over_limit_windows,
        "note": (
            "仅说明采样完整，P95/P99 是各自最差窗口值而非全局分位数。"
            "不能替代原压测退出码、证明候选版本或判定发布通过。"
        ),
    }


def main(arguments: list[str] | None = None) -> int:
    """读取已有报告，成功时向标准输出写一份 JSON 汇总。"""
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path, metavar="REPORT")
    parser.add_argument("--duration", required=True, type=int)
    parser.add_argument("--window-seconds", required=True, type=int)
    options = parser.parse_args(arguments)
    if (
        options.duration <= 0
        or options.window_seconds <= 0
        or options.duration % options.window_seconds
    ):
        parser.error("--duration 和 --window-seconds 必须为正整数，且窗长须整除总时长")
    try:
        summary = check_report(
            options.report, duration=options.duration, window_seconds=options.window_seconds
        )
    except OSError as error:
        print(f"无法读取报告文件（{type(error).__name__}）", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"报告复核失败：{error}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
