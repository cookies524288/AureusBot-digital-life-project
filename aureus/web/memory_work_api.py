"""Expose authorized summary progress without originals, proposals or account keys."""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, NotRequired

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from typing_extensions import TypedDict

from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import MemoryIndex, SummaryScope
from aureus.memory.summary_store import SummaryVisibilityChangedError
from aureus.memory.summary_work import (
    Lane,
    Stage,
    StaleWorkError,
    State,
    WorkItem,
    WorkPage,
    get_work,
)
from aureus.memory.work_totals import StageCounts, stage_counts

from .memory_history_api import (
    HistoryAccess,
    HistoryStatus,
    conversation_label,
    register_history_routes,
)
from .memory_transfer_contracts import MemoryProduction

WORK = "/api/resources/memory/work"


class ResumeSummaryWork(BaseModel):
    """Authorize one additional attempt for the exact reviewed version."""

    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=1)
    reviewed: StrictBool


class MemoryWorkReceipt(TypedDict):
    """Status after the single-writer transaction settled."""

    key: str
    revision: int
    state: State


class MemoryWorkRow(MemoryWorkReceipt):
    """Public progress fields for a single retained window."""

    lane: Lane
    purpose: str
    scope: str
    start: int
    end: int
    stage: Stage
    pending_count: int
    accepted_count: int
    attempts: int
    reason: str
    field: str
    next_check: datetime | None
    updated_at: datetime
    can_resume: bool


class MemoryWorkResponse(MemoryProduction):
    """One authorized page plus the current scheduler's admission status."""

    total: int
    rows: list[MemoryWorkRow]
    status: str
    person_status: str | None
    history: NotRequired[HistoryStatus]
    stages: NotRequired[StageCounts]


def production_counts(page: WorkPage) -> MemoryProduction:
    """Keep optional flow counts and the work page on the same definitions."""
    return {
        "pending_count": page.pending_count,
        "paused_count": page.paused_count,
        "completed_count": page.completed_count,
        "accepted_count": page.accepted_count,
        "oldest_eligible_at": page.oldest_eligible_at,
        "last_success_at": page.last_success_at,
    }


def _row(item: WorkItem, names: dict[str, str], can_resume: bool) -> MemoryWorkRow:
    return {
        "key": item.key,
        "revision": item.revision,
        "state": item.state,
        "stage": item.stage,
        "lane": item.partition.lane,
        "purpose": item.purpose,
        "scope": conversation_label(item.partition.scope, names),
        "start": item.start,
        "end": item.end,
        "pending_count": item.pending_count,
        "accepted_count": item.accepted_count,
        "attempts": item.attempts,
        "reason": item.reason,
        "field": item.field,
        "next_check": item.next_check,
        "updated_at": item.updated_at,
        "can_resume": can_resume,
    }


def register_memory_work_routes(
    app: FastAPI,
    require_inspection: Callable[..., Awaitable[str]],
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    active_session: Callable[[str], bool],
    memory: MemoryIndex | None,
    history: HistoryAccess,
    work_status: Callable[[str], Awaitable[tuple[str, bool]]],
    on_change: Callable[[str], None],
) -> None:
    """Work reads never advance a cursor. A resume only grants one idle admission."""
    allows, inbox, clock = history.allows, history.inbox, history.clock
    register_history_routes(
        app,
        require_inspection,
        require_ready,
        same_origin,
        active_session,
        memory,
        history,
        work_status,
        on_change,
    )

    @app.get(WORK, response_model=MemoryWorkResponse)
    async def summary_work(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_inspection)],
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        state: State | None = None,
        include_history: bool = False,
        include_stages: bool = False,
    ) -> MemoryWorkResponse:
        if "origin" in request.headers and not same_origin(request):
            raise HTTPException(403, "请在当前网页查看整理进度。")
        response.headers["Cache-Control"] = "no-store"
        if memory is None:
            raise HTTPException(409, "长期记忆功能当前关闭。")
        try:
            page = await asyncio.to_thread(
                memory.list_summary_work, offset=offset, limit=limit, state=state, allows=allows
            )
            keys = {
                ConversationKey.from_scope_key(item.partition.scope[0])
                for item in page.rows
                if item.partition.family == "inbox"
            }
            names = (
                await asyncio.to_thread(inbox.visible_conversation_names, keys)
                if inbox is not None and keys
                else {}
            )
        except sqlite3.Error as error:
            raise HTTPException(503, "暂时无法读取记忆整理进度。") from error
        status, enabled = await work_status("summary")
        person_status, person_enabled = (
            await work_status("person")
            if any(item.purpose == "person" for item in page.rows)
            else (None, False)
        )
        result = MemoryWorkResponse(
            **production_counts(page),
            total=page.total,
            rows=[],
            status=status,
            person_status=person_status,
        )
        try:
            if include_stages:
                result["stages"] = await asyncio.to_thread(stage_counts, memory, allows)
            if include_history:
                result["history"] = await asyncio.to_thread(history.status, memory, token, enabled)
        except SummaryVisibilityChangedError as error:
            raise HTTPException(409, "会话权限已变更，请重新读取。") from error
        except sqlite3.Error as error:
            raise HTTPException(503, "暂时无法读取记忆整理进度。") from error
        if not await asyncio.to_thread(active_session, token):
            raise HTTPException(401, "登录已失效，请重新登录。")
        if not all(allows(item.partition.scope) for item in page.rows):
            raise HTTPException(409, "会话权限已变更，请重新读取。")
        now = clock.now()
        result["rows"] = [
            _row(
                item,
                names,
                (person_enabled if item.purpose == "person" else enabled)
                and item.state == "paused"
                and item.key != memory.active_summary_work
                and not (item.reason == "dispatched" and item.next_check and item.next_check > now),
            )
            for item in page.rows
        ]
        return result

    @app.post(WORK + "/{key}/resume", response_model=MemoryWorkReceipt)
    async def resume_summary_work(
        request: Request,
        response: Response,
        token: Annotated[str, Depends(require_ready)],
        key: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
        review: ResumeSummaryWork,
    ) -> MemoryWorkReceipt:
        if not same_origin(request):
            raise HTTPException(403, "请在当前网页确认继续整理。")
        response.headers["Cache-Control"] = "no-store"
        if not review.reviewed:
            raise HTTPException(422, "需要先核对任务范围和尝试次数。")
        if memory is None:
            raise HTTPException(409, "长期记忆功能当前关闭。")

        def authorized(scope: SummaryScope) -> bool:
            if not active_session(token):
                raise HTTPException(401, "登录已失效，请重新登录。")
            return allows(scope)

        def reviewed_purpose(index: MemoryIndex) -> str:
            with index.read_connection() as conn:
                target = get_work(conn, key)
                if not allows(target.partition.scope):
                    raise KeyError(key)
                return target.purpose

        try:
            status, enabled = await work_status(await asyncio.to_thread(reviewed_purpose, memory))
            if not enabled:
                raise HTTPException(409, status)
            item = await memory.resume_summary_work(
                key, review.revision, reviewed=review.reviewed, allows=authorized
            )
        except KeyError as error:
            raise HTTPException(404, "未找到可维护的整理任务。") from error
        except StaleWorkError as error:
            raise HTTPException(409, "任务已更新或无法继续，请重新读取进度。") from error
        except sqlite3.Error as error:
            raise HTTPException(503, "未能确认整理任务状态，请重新读取进度。") from error
        on_change("memory")
        return {"key": item.key, "state": item.state, "revision": item.revision}
