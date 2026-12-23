"""学习页：查看实际表达向量空间、显式开始和取消一批补建。"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal, NotRequired

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import TypedDict

from aureus.core.embedding_progress import EmbeddingProgress
from aureus.heartbeat.expression_recall import EXPRESSION_MAINTENANCE_BATCH, ExpressionRecall
from aureus.memory.expression_index import ExpressionSpaceCoverage

from .core_bridge import Bridge, SameLoopBridge

_PATH = "/api/resources/learning/vector-spaces"
_WORKBENCH = "/api/webui/expression"
_NO_STORE = {"Cache-Control": "no-store"}


class ExpressionVectorSpace(TypedDict):
    """Current coverage in one saved or active space."""

    space: str
    available: bool
    established: int
    eligible: int


class ExpressionBackfillStarted(TypedDict):
    """The accepted batch identifier."""

    id: str


class ExpressionBackfillState(TypedDict):
    """Public status of an owned maintenance run."""

    state: Literal["running", "writing", "written", "unchanged", "failed", "cancelled"]


class ExpressionBackfillJob(ExpressionBackfillStarted, ExpressionBackfillState):
    """Only committed writes count towards the result."""

    written: int


class ExpressionVectorSpaces(TypedDict):
    """Resource coverage with a job visible only to its owner."""

    items: list[ExpressionVectorSpace]
    batch_limit: int
    job: ExpressionBackfillJob | None


class ExpressionEmbeddingFingerprint(TypedDict):
    """Unmeasured spaces omit the dimension."""

    hash: str
    dimension: NotRequired[int]


class WorkbenchVectorSpace(TypedDict):
    """Workbench metadata for one expression vector space."""

    space_id: str
    embedding_fingerprint: ExpressionEmbeddingFingerprint
    state: Literal["syncing", "active", "saved"]
    can_delete: Literal[False]
    vector_count: int
    size_bytes: int
    last_used_at: None


class WorkbenchVectorSpaces(TypedDict):
    """Only an active model supplies a target space."""

    success: Literal[True]
    state: Literal["syncing", "failed", "ready", "empty"]
    items: list[WorkbenchVectorSpace]
    target_space_id: NotRequired[str]


class WorkbenchVectorProgress(TypedDict):
    """Coverage and current availability of expression indexing."""

    status: Literal[
        "disabled", "unconfigured", "waiting_profile", "running", "pending", "completed"
    ]
    completed: int
    total: int
    percent: int


class StartBackfill(BaseModel):
    """只接受页面明确选中的空间。"""

    model_config = ConfigDict(extra="forbid")

    space: str = Field(pattern=r"^[a-f0-9]{64}$")


def register_expression_vector_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    session_is_active: Callable[[str], bool],
    progress: EmbeddingProgress | None,
    recall: ExpressionRecall | None,
    bridge: Bridge | None = None,
) -> None:
    """补建不会产生表达簇的网页展示授权。"""
    bridge = bridge if bridge is not None else SameLoopBridge()

    async def available() -> str | None:
        progress_service, recall_service = progress, recall
        if recall_service is None or progress_service is None:
            return None
        if not await bridge.run(
            lambda: progress_service.expression_enabled, name="embedding.expression_enabled"
        ):
            return None
        return await bridge.run(lambda: recall_service.space, name="expression.space")

    async def maintenance_run() -> Any | None:
        recall_service = recall
        if recall_service is None:
            return None
        return await bridge.run(
            lambda: recall_service.maintenance_run, name="expression.maintenance_run"
        )

    async def build_busy() -> bool:
        recall_service = recall
        return recall_service is not None and await bridge.run(
            lambda: recall_service.build_busy, name="expression.build_busy"
        )

    async def check_session(token: str) -> None:
        if not await asyncio.to_thread(session_is_active, token):
            raise HTTPException(401, "请先登录。", headers=_NO_STORE)

    async def read_spaces(token: str) -> tuple[str | None, list[ExpressionSpaceCoverage]]:
        await check_session(token)
        active = await available()
        progress_service = progress
        if progress_service is None:
            return active, []
        binding = await bridge.run(
            lambda: progress_service.models.embedding_spaces, name="embedding.binding"
        )
        try:
            scopes = await bridge.call(
                lambda: progress_service.expression_scopes(), name="embedding.scopes"
            )
            rows = await bridge.call(
                lambda: progress_service.expression_spaces(scopes, active),
                name="embedding.spaces",
            )
            current = await bridge.call(
                lambda: progress_service.expression_scopes(), name="embedding.scopes"
            )
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "暂时无法读取表达向量空间。", headers=_NO_STORE) from None
        await check_session(token)
        if (
            active != await available()
            or scopes != current
            or binding
            is not await bridge.run(
                lambda: progress_service.models.embedding_spaces, name="embedding.binding"
            )
        ):
            raise HTTPException(409, "模型路线或来源授权已变更，请刷新。", headers=_NO_STORE)
        return active, rows

    @app.get(_PATH, response_model=ExpressionVectorSpaces)
    async def list_spaces(token: Annotated[str, Depends(require_ready)]) -> JSONResponse:
        active, rows = await read_spaces(token)
        run = await maintenance_run()
        return JSONResponse(
            {
                "items": [
                    {
                        "space": row.space,
                        "available": row.space == active,
                        "established": row.established,
                        "eligible": row.eligible,
                    }
                    for row in rows
                ],
                "batch_limit": EXPRESSION_MAINTENANCE_BATCH,
                "job": {"id": run.id, "state": run.state, "written": run.written}
                if run is not None and run.owner == token
                else None,
            },
            headers=_NO_STORE,
        )

    async def workbench_spaces(
        request: Request, token: str
    ) -> tuple[str | None, list[ExpressionSpaceCoverage]]:
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "请从当前网页访问学习资料。", headers=_NO_STORE)
        return await read_spaces(token)

    @app.get(_WORKBENCH + "/runtime/vectors/spaces", response_model=WorkbenchVectorSpaces)
    async def workbench_list(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> JSONResponse:
        active, rows = await workbench_spaces(request, token)
        building = await build_busy()
        run = await maintenance_run()
        failed = (
            run is not None and run.space == active and run.owner == token and run.state == "failed"
        )
        result = {
            "success": True,
            "state": "syncing"
            if building
            else "failed"
            if failed
            else "ready"
            if any(row.established for row in rows)
            else "empty",
            "items": [
                {
                    "space_id": row.space,
                    "embedding_fingerprint": {
                        "hash": row.space,
                        **({"dimension": row.dimension} if row.dimension is not None else {}),
                    },
                    "state": (
                        ("syncing" if building else "active") if row.space == active else "saved"
                    ),
                    "can_delete": False,
                    "vector_count": row.established,
                    "size_bytes": row.size_bytes,
                    "last_used_at": None,
                }
                for row in rows
            ],
        }
        if active is not None:
            result["target_space_id"] = active
        return JSONResponse(result, headers=_NO_STORE)

    @app.get(_WORKBENCH + "/vector-build-progress", response_model=WorkbenchVectorProgress)
    async def workbench_progress(
        request: Request,
        token: Annotated[str, Depends(require_ready)],
    ) -> JSONResponse:
        active, rows = await workbench_spaces(request, token)
        current = next((row for row in rows if row.space == active), None)
        done, total = (current.established, current.eligible) if current is not None else (0, 0)
        progress_service = progress
        if progress_service is None or not await bridge.run(
            lambda: progress_service.expression_enabled, name="embedding.expression_enabled"
        ):
            state = "disabled"
        elif (
            await bridge.run(
                lambda: progress_service.models.embedding_spaces.expression,
                name="embedding.binding",
            )
            is None
        ):
            state = "unconfigured"
        elif current is None:
            state = "waiting_profile"
        elif await build_busy():
            state = "running"
        else:
            state = "pending" if done < total else "completed"
        return JSONResponse(
            {
                "status": state,
                "completed": done,
                "total": total,
                "percent": round(done * 100 / total) if total else 0,
            },
            headers=_NO_STORE,
        )

    @app.post(_PATH + "/backfill", status_code=202, response_model=ExpressionBackfillStarted)
    async def start(
        body: StartBackfill, request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> JSONResponse:
        if not same_origin(request):
            raise HTTPException(403, "请从当前页面执行补建。", headers=_NO_STORE)
        if progress is None or recall is None or body.space != await available():
            raise HTTPException(409, "所选表达向量空间不可用。", headers=_NO_STORE)
        service = progress
        assert service is not None
        recall_service = recall
        assert recall_service is not None
        model_binding = await bridge.run(
            lambda: service.models.embedding_spaces, name="embedding.binding"
        )
        try:
            scopes = await bridge.call(lambda: service.expression_scopes(), name="embedding.scopes")
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "暂时无法核对来源授权。", headers=_NO_STORE) from None
        await check_session(token)
        if (
            await bridge.run(lambda: service.models.embedding_spaces, name="embedding.binding")
            is not model_binding
        ):
            raise HTTPException(409, "模型路线已变更，请刷新。", headers=_NO_STORE)

        async def allows() -> bool:
            current = await bridge.call(
                lambda: service.expression_scopes(), name="embedding.scopes"
            )
            return (
                scopes <= current
                and await asyncio.to_thread(session_is_active, token)
                and await bridge.run(
                    lambda: service.models.embedding_spaces, name="embedding.binding"
                )
                is model_binding
            )

        run = await bridge.run(
            lambda: recall_service.start_maintenance(token, body.space, scopes, allows),
            name="expression.start_maintenance",
        )
        if run is None:
            raise HTTPException(409, "正在补建或所选空间已变更，请刷新。", headers=_NO_STORE)
        return JSONResponse({"id": run.id}, status_code=202, headers=_NO_STORE)

    @app.delete(_PATH + "/backfill/{job}", response_model=ExpressionBackfillState)
    async def cancel(
        job: str, request: Request, token: Annotated[str, Depends(require_ready)]
    ) -> JSONResponse:
        if not same_origin(request):
            raise HTTPException(403, "请从当前页面取消补建。", headers=_NO_STORE)
        run = await maintenance_run()
        if recall is None or run is None or run.id != job or run.owner != token:
            raise HTTPException(404, "找不到这次补建。", headers=_NO_STORE)
        recall_service = recall
        if not await bridge.run(
            lambda: recall_service.cancel_maintenance(run), name="expression.cancel_maintenance"
        ):
            raise HTTPException(409, "本次补建已提交写入或已结束。", headers=_NO_STORE)
        return JSONResponse({"state": run.state}, headers=_NO_STORE)
