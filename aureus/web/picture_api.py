"""资源页的图片目录与相似图片接口。"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response

from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.memory import MemoryIndex
from aureus.web import media_resource_contracts as contracts
from aureus.web.picture_catalog import browse_pictures


def register_picture_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    database: Path | None,
    memory: MemoryIndex | None,
    images: InboxImageIndex | None,
    default_size: int,
    max_size: int,
) -> None:
    """注册归档图片目录和收件箱图片索引接口。"""

    @app.get("/api/resources/pictures", response_model=contracts.PicturesResponse)
    async def list_pictures(
        _token: Annotated[str, Depends(require_ready)],
        response: Response,
        q: Annotated[str, Query(max_length=200)] = "",
        availability: Literal["", "archived", "reference"] = "",
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=max_size)] = default_size,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        rows, total = (
            await asyncio.to_thread(
                browse_pictures,
                database,
                memory is not None,
                images,
                q.strip(),
                availability,
                offset,
                limit,
            )
            if database is not None
            else ([], 0)
        )
        return {
            "enabled": database is not None and (memory is not None or images is not None),
            "items": rows,
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    @app.get(
        "/api/resources/images",
        response_model=contracts.IndexedImagesResponse | contracts.SimilarImagesResponse,
    )
    async def browse_images(
        _token: Annotated[str, Depends(require_ready)],
        response: Response,
        before: Annotated[int | None, Query(gt=0)] = None,
        similar_to: Annotated[int | None, Query(gt=0)] = None,
        limit: Annotated[int, Query(ge=1, le=max_size)] = default_size,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if images is None:
            return {"enabled": False, "items": [], "total": 0, "next_before": None}
        if similar_to is not None:
            matches = await asyncio.to_thread(images.similar, similar_to, limit)
            if matches is None:
                raise HTTPException(404, "这张图片没有索引。")
            return {"enabled": True, "items": matches, "next_before": None}
        rows, total = await asyncio.to_thread(images.browse_page, before, limit + 1)
        return {
            "enabled": True,
            "items": rows[:limit],
            "total": total,
            "next_before": rows[limit - 1]["id"] if len(rows) > limit else None,
        }
