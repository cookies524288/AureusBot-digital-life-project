"""后台任务与读模型的只读状态接口（3.144）。"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse

from aureus.background import (
    JobQueue,
    ReadModelError,
    ReadModelNotFoundError,
    ReadModelRegistry,
)

from .background_contracts import BackgroundStatusResponse, ReadModelPending, ReadModelResponse


def register_background_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    jobs: JobQueue,
    read_models: ReadModelRegistry | None,
) -> None:
    """登记登录后的只读后台状态和通用读模型接口。"""

    @app.get("/api/background/status", response_model=BackgroundStatusResponse)
    async def background_status(
        _token: Annotated[str, Depends(require_ready)],
    ) -> JSONResponse:
        try:
            counts = await asyncio.to_thread(jobs.counts)
            running = await asyncio.to_thread(jobs.running_jobs)
            models = await asyncio.to_thread(read_models.status) if read_models is not None else []
        except sqlite3.Error:
            raise HTTPException(503, "后台状态暂时无法读取。") from None
        built = [str(item["built_at"]) for item in models if item.get("built_at")]
        queue_length = counts["queued"] + counts["running"]
        return JSONResponse(
            {
                "queue": counts,
                "queue_length": queue_length,
                "failed_jobs": counts["failed"],
                "running": [
                    {
                        "id": job.id,
                        "kind": job.kind,
                        "priority": job.priority,
                        "attempts": job.attempts,
                        "lease_until": job.lease_until,
                    }
                    for job in running
                ],
                "read_models": models,
                "read_models_summary": {
                    "count": len(models),
                    "built_at": max(built) if built else None,
                    "stale": any(bool(item.get("stale")) for item in models),
                    "failed": sum(1 for item in models if item.get("status") == "failed"),
                },
                "last_build_at": max(built) if built else None,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get(
        "/api/background/read-models/{name}",
        response_model=ReadModelResponse,
        responses={202: {"model": ReadModelPending}},
    )
    async def read_model(name: str, _token: Annotated[str, Depends(require_ready)]) -> Any:
        if read_models is None:
            raise HTTPException(503, "当前运行没有接入后台读模型。")
        try:
            snapshot = await asyncio.to_thread(read_models.get_snapshot, name)
        except ReadModelNotFoundError:
            raise HTTPException(404, "没有这个读模型。") from None
        except (ReadModelError, sqlite3.Error):
            raise HTTPException(503, "读模型数据暂时无法读取。") from None
        if snapshot is None:
            state = await asyncio.to_thread(read_models.snapshot_state, name)
            if state["status"] == "failed":
                raise HTTPException(503, "读模型构建失败，请查看后台状态。")
            return JSONResponse(
                {"detail": "读模型正在准备，请稍后重试。"},
                status_code=202,
                headers={"Retry-After": "1", "Cache-Control": "no-store"},
            )
        return JSONResponse(
            {
                "data": snapshot.data,
                "built_at": snapshot.built_at.isoformat(),
                "stale": snapshot.stale,
                "version": snapshot.version,
            },
            headers={"Cache-Control": "no-store"},
        )
