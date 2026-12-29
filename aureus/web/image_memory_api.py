"""Session-bound reads and reviewed changes for image memory (D528)."""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from contextlib import contextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from aureus.common import ConfigError
from aureus.memory.emoji import emoji_media_type
from aureus.memory.history_jobs import HistoryAction
from aureus.memory.image_history import ImageHistoryJob, ImageHistoryPreview
from aureus.memory.image_maintenance import ChangeReceipt, Impact
from aureus.memory.image_occurrences import StaleOccurrenceError
from aureus.memory.image_work_review import ImageWorkEntry
from aureus.memory.summary_store import SummaryVisibilityChangedError
from aureus.memory.summary_work import StaleWorkError
from aureus.web import image_memory_contracts as contracts
from aureus.web.image_memory_access import ImageMemoryAccess, ImageSession
from aureus.web.memory_history_api import ControlHistory

_PREFIX = "/api/resources/image-memory"
_HEADERS = {"Cache-Control": "no-store"}
type Identity = Annotated[str, Path(pattern=r"^[a-f0-9]{64}$")]
type Thumbnail = Callable[[str, str], Awaitable[Response]]


class _ImageRoute(APIRoute):
    """Validation failures must never echo submitted descriptions or opaque identifiers."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def protected(request: Request) -> Response:
            try:
                response = await handler(request)
            except RequestValidationError as error:
                raise HTTPException(422, "请核对图片记忆请求的参数。", headers=_HEADERS) from error
            except HTTPException as error:
                error.headers = {**(error.headers or {}), **_HEADERS}
                raise
            response.headers.update(_HEADERS)
            return response

        return protected


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except LookupError as error:
        raise HTTPException(404, "找不到当前可查看的图片记录或任务。", headers=_HEADERS) from error
    except (StaleWorkError, StaleOccurrenceError, SummaryVisibilityChangedError) as error:
        raise HTTPException(
            409, "图片记录、权限或处理范围已变化，请刷新后重新确认。", headers=_HEADERS
        ) from error
    except (ConfigError, sqlite3.Error, OSError) as error:
        raise HTTPException(503, "暂时无法访问图片记忆服务。", headers=_HEADERS) from error
    except ValueError as error:
        raise HTTPException(
            422, "请核对图片记录、筛选范围、操作和处理上限。", headers=_HEADERS
        ) from error


def register_image_memory_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool] | None,
    access: ImageMemoryAccess | None,
    on_change: Callable[[str], None] | None,
) -> Thumbnail:
    """All writes await a Core receipt before asking the console to invalidate its cache."""
    router = APIRouter(prefix=_PREFIX, route_class=_ImageRoute)

    def session(token: str) -> ImageSession:
        if access is None or access.history is None:
            raise HTTPException(503, "图片记忆服务未连接。", headers=_HEADERS)
        return ImageSession(access, access.history, token)

    def operator(request: Request, token: Annotated[str, Depends(require_ready)]) -> ImageSession:
        if (request.method != "GET" or "origin" in request.headers) and (
            same_origin is None or not same_origin(request)
        ):
            raise HTTPException(403, "请在当前网页管理图片记忆。", headers=_HEADERS)
        return session(token)

    async def read[T](user: ImageSession, operation: Callable[[], T]) -> T:
        with _errors():
            result = await asyncio.to_thread(operation)
            await asyncio.to_thread(user.check_session)
            return result

    async def write[T](operation: Awaitable[T]) -> T:
        with _errors():
            result = await operation
        if on_change:
            on_change("memory")
        return result

    @router.get("/items")
    async def image_memory_items(
        user: Annotated[ImageSession, Depends(operator)],
        query: Annotated[contracts.ImageMemoryFilters, Query()],
    ) -> contracts.ImageMemoryPage:
        return await read(user, lambda: user.items(query))

    @router.get("/items/{ref}")
    async def image_memory_detail(
        ref: Identity,
        user: Annotated[ImageSession, Depends(operator)],
        query: Annotated[contracts.ImageMemorySection, Query()],
    ) -> contracts.ImageMemoryDetail:
        return await read(user, lambda: user.detail(ref, query))

    @router.post("/observations")
    async def edit_image_observation(
        body: contracts.ImageMemoryEdit,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> contracts.ImageMemoryEdited:
        return await write(user.edit(body))

    @router.post("/changes/preview")
    async def preview_image_change(
        body: contracts.ImageMemoryChange,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> Impact:
        return await read(user, lambda: user.preview(body))

    @router.post("/changes/apply")
    async def apply_image_change(
        body: contracts.ImageMemoryApply,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> ChangeReceipt:
        return await write(user.apply(body))

    @router.get("/work")
    async def image_memory_work(
        user: Annotated[ImageSession, Depends(operator)],
        query: Annotated[contracts.ImageMemoryWorkFilter, Query()],
    ) -> contracts.ImageMemoryProgress:
        return await read(user, lambda: user.work(query))

    @router.post("/work/{key}/resume")
    async def resume_image_work(
        key: Identity,
        body: contracts.ImageMemoryRetry,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> ImageWorkEntry:
        return await write(user.retry(key, body))

    @router.post("/history/preview")
    async def preview_image_history(
        body: contracts.ImageMemoryHistorySelection,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> ImageHistoryPreview:
        return await read(user, lambda: user.preview_history(body))

    @router.post("/history/start")
    async def start_image_history(
        body: contracts.ImageMemoryHistoryStart,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> ImageHistoryJob:
        return await write(user.start(body))

    @router.post("/history/{key}/{action}")
    async def control_image_history(
        key: Identity,
        action: HistoryAction,
        body: ControlHistory,
        user: Annotated[ImageSession, Depends(operator)],
    ) -> ImageHistoryJob:
        return await write(user.control(key, action, body.revision))

    async def thumbnail(token: str, handle: str) -> Response:
        user = session(token)
        data = await read(user, lambda: user.thumbnail(handle))
        mime = emoji_media_type(data)
        if not mime:
            raise HTTPException(404, "这张原图暂不可用。", headers=_HEADERS)
        return Response(
            data, media_type=mime, headers={**_HEADERS, "X-Content-Type-Options": "nosniff"}
        )

    app.include_router(router)
    return thumbnail
