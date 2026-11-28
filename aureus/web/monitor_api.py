"""观察页只读问题汇总：仅投影固定诊断类别（D168）。"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query

from aureus.common import Clock
from aureus.heartbeat.events import (
    EVENT_DIARY_FAILED,
    EVENT_ORGAN_CALL_ABANDONED,
    EVENT_PERSONA_REVIEW_FAILED,
    EVENT_REPLY_DELIVERY_FAILED,
)
from aureus.safety import Ledger
from aureus.safety.gateway import EVENT_CALL_FAILED, EVENT_CALL_REJECTED
from aureus.timeline import TimelineDatabase, TimelineQuery

from .log_digest import SOURCE_HELP, Problem, diagnose, group_key, read_recent_problems

_EVENTS = {
    EVENT_CALL_REJECTED: ("model", "warn", "网关拒绝调用"),
    EVENT_CALL_FAILED: ("model", "error", "网关调用失败"),
    EVENT_ORGAN_CALL_ABANDONED: ("model", "warn", "器官调用已放弃"),
    EVENT_REPLY_DELIVERY_FAILED: ("channel", "error", "回复投递失败"),
    EVENT_DIARY_FAILED: ("background", "error", "日记生成失败"),
    EVENT_PERSONA_REVIEW_FAILED: ("background", "error", "人设回顾失败"),
}
_ORGAN_NAMES = {"planner": "规划器", "replyer": "回复器", "emoji": "表情器官"}
_RECORD_LIMIT = 500


def _group(
    problems: list[Problem], start: datetime, end: datetime, source: str, level: str, limit: int
) -> tuple[list[dict[str, Any]], bool]:
    groups: dict[str, dict[str, Any]] = {}
    for problem in problems:
        if not start <= problem.time <= end or (source and source != problem.source):
            continue
        impact, suggestion = SOURCE_HELP[problem.source]
        item = groups.setdefault(
            problem.key,
            {
                "key": problem.key,
                "source": problem.source,
                "level": problem.level,
                "category": problem.category,
                "title": problem.title,
                "impact": impact,
                "suggestion": problem.suggestion or suggestion,
                "module": problem.module,
                "function": problem.function,
                "count": 0,
                "first_seen": problem.time,
                "last_seen": problem.time,
                "samples": [],
            },
        )
        item["count"] += 1
        item["first_seen"] = min(item["first_seen"], problem.time)
        item["last_seen"] = max(item["last_seen"], problem.time)
        if problem.level == "error":
            item["level"] = "error"
    matching = sorted(
        (item for item in groups.values() if not level or item["level"] == level),
        key=lambda item: (item["last_seen"], item["key"]),
        reverse=True,
    )
    return matching[:limit], len(matching) > limit


def register_monitor_routes(
    app: FastAPI,
    *,
    require_ready: Callable[..., Awaitable[str]],
    timeline: TimelineDatabase,
    ledger: Ledger | None,
    log_dir: Path | None,
    clock: Clock,
) -> None:
    """接入现有已打开的账本、时间线和数据根目录，不另建数据库。"""

    @app.get("/api/monitor/issues")
    async def issues(
        _token: Annotated[str, Depends(require_ready)],
        hours: int = 24,
        level: Literal["", "error", "warn"] = "",
        source: Literal["", "model", "channel", "background", "startup"] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
    ) -> dict[str, Any]:
        if hours not in {1, 24, 168}:
            raise HTTPException(422, "时间范围须为 1、24 或 168 小时。")
        end = clock.now()
        start = end - timedelta(hours=hours)
        result: dict[str, Any] = {
            "window": {"hours": hours, "from": start, "to": end},
            "enabled": ledger is not None and log_dir is not None,
            "items": [],
            "truncated": False,
            "log_readable": False,
        }
        if ledger is None or log_dir is None:
            return result
        entries, events, tail = await asyncio.gather(
            asyncio.to_thread(ledger.failures_since, start, _RECORD_LIMIT + 1),
            timeline.async_query(
                TimelineQuery(
                    since_time=start,
                    limit=_RECORD_LIMIT + 1,
                    latest=True,
                    event_types=tuple(_EVENTS),
                )
            ),
            asyncio.to_thread(read_recent_problems, log_dir),
        )
        problems, readable, clipped = tail
        for entry in entries[:_RECORD_LIMIT]:
            reason = entry.failure_reason or ""
            category, suggestion = diagnose(reason)
            title = _ORGAN_NAMES.get(entry.organ_id, "模型") + "调用失败"
            problems.append(
                Problem(
                    group_key("ledger", entry.organ_id, entry.model, reason),
                    entry.timestamp,
                    "error",
                    "model",
                    category,
                    title,
                    suggestion=suggestion,
                )
            )
        for event in events[-_RECORD_LIMIT:]:
            origin, severity, title = _EVENTS[event.event_type]
            key = group_key(
                "timeline",
                event.event_type,
                str(event.metadata.get("organ_id", "")),
                str(event.metadata.get("reason_code", "")),
                str(event.metadata.get("channel", "")),
            )
            problems.append(Problem(key, event.timestamp, severity, origin, title, title))
        items, more = _group(problems, start, end, source, level, limit)
        return {
            **result,
            "items": items,
            "log_readable": readable,
            "truncated": more or clipped or max(len(entries), len(events)) > _RECORD_LIMIT,
        }
