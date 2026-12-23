"""维护者可见的策展运行报告。"""

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response

from aureus.common.sqlite import open_connection
from aureus.heartbeat.language_curation import CURATION_REPORT_ITEM_LIMIT
from aureus.web import recall_contracts as contracts


def _safe_items(kind: str, payload: str) -> list[dict[str, str | int]]:
    """历史报告未记录逐条授权范围，只提取固定结果和无关联计数。"""
    items = json.loads(payload)
    if not isinstance(items, list):
        raise ValueError("策展报告详情不是列表")
    summaries: list[dict[str, str | int]] = []
    for item in items[:CURATION_REPORT_ITEM_LIMIT]:
        if not isinstance(item, dict):
            continue
        reason = item.get("reason")
        if kind in ("expression", "jargon") and reason in ("exact", "unused"):
            summaries.append({"outcome": reason})
        elif kind in ("expression", "emoji") and reason == "duplicate":
            summaries.append({"outcome": "duplicate"})
        elif kind == "expression" and reason in ("persona", "stale_review"):
            summaries.append({"outcome": reason})
        elif kind == "emoji" and reason == "enriched":
            summaries.append({"outcome": "enriched"})
        elif kind == "jargon":
            passed, count = item.get("passed"), item.get("evidence_count")
            # 复核至多读取 500 条消息，历史格式把计数序列化为字符串。
            if (
                passed in ("True", "False")
                and isinstance(count, str)
                and count.isascii()
                and count.isdecimal()
                and len(count) <= 3
                and int(count) <= 500
            ):
                summaries.append(
                    {
                        "outcome": "passed" if passed == "True" else "failed",
                        "evidence_count": int(count),
                    }
                )
    return summaries


def _read_reports(path: Path, offset: int, limit: int) -> tuple[list[dict[str, object]], int]:
    with closing(open_connection(path, read_only=True)) as connection:
        connection.execute("BEGIN")
        total = connection.execute("SELECT count(*) FROM curation_runs").fetchone()[0]
        if offset >= total:
            return [], total
        rows = connection.execute(
            """SELECT run_id, mode, kind, recorded_at, scanned, merged, disabled,
                      enriched, reverified, items
               FROM curation_runs ORDER BY recorded_at DESC, run_id DESC LIMIT ? OFFSET ?""",
            (limit, offset),
        ).fetchall()
    reports = []
    for row in rows:
        report = dict(row)
        report["items"] = _safe_items(row["kind"], row["items"])
        reports.append(report)
    return reports, total


def register_curation_report_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    database: Path | None,
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
) -> None:
    """注册认证后的分页只读策展报告。"""

    @app.get(
        "/api/resources/memory/curation-reports", response_model=contracts.CurationReportsResponse
    )
    async def reports(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_ready)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> dict[str, object]:
        if "origin" in request.headers and not same_origin(request):
            raise HTTPException(403, "请在当前网页查看策展报告。")
        try:
            items, total = (
                await asyncio.to_thread(_read_reports, database, offset, limit)
                if database is not None
                else ([], 0)
            )
        except (sqlite3.Error, ValueError, RecursionError):
            raise HTTPException(503, "暂时无法读取策展报告。") from None
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "登录已失效，请重新登录。")
        response.headers["Cache-Control"] = "no-store"
        end = offset + len(items)
        return {
            "enabled": database is not None,
            "items": items,
            "total": total,
            "next_offset": end if end < total else None,
        }
