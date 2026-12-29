"""Authenticated console routes for long-term manually maintained memos (D501)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from functools import partial
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError

from aureus.agenda.memos import (
    MemoOverCapacityError,
    MemoRevisionConflict,
    MemoSnapshot,
    MemoStore,
    write_memo,
)

from .api_contracts import MemoCreateBody, MemoListResponse, MemoSummary, MemoUpdateBody

_INVALID_REVISION = "备忘录版本号缺失或无效，请刷新页面并核对最新内容。"


async def read_memos(store: MemoStore | None) -> MemoListResponse:
    """Project the same capacity and visibility rules for Monitor and Overview."""
    snapshot = await asyncio.to_thread(store.snapshot) if store is not None else MemoSnapshot()
    return MemoListResponse.model_validate(snapshot, from_attributes=True)


def register_memo_routes(
    app: FastAPI,
    *,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    store: MemoStore | None,
    on_change: Callable[[str], None],
) -> None:
    """Register CRUD routes for the shared memo notebook."""
    notify = partial(on_change, "memos")

    async def write_store(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> AsyncIterator[MemoStore]:
        if not same_origin(request):
            raise HTTPException(403, "请求来源无效。")
        if store is None or not store.enabled:
            raise HTTPException(409, "备忘录当前未开启。")
        if request.method == "DELETE":
            revisions = request.query_params.getlist("revision")
            if len(revisions) != 1 or not revisions[0].isascii() or not revisions[0].isdigit():
                raise HTTPException(422, _INVALID_REVISION)
        try:
            yield store
        except RequestValidationError as error:
            if any(issue["loc"][-1] == "revision" for issue in error.errors()):
                raise HTTPException(422, _INVALID_REVISION) from None
            raise
        except MemoRevisionConflict as error:
            raise HTTPException(
                409,
                {
                    "code": "memo_revision_conflict",
                    "message": str(error),
                    "current": MemoSummary.model_validate(error.current).model_dump(mode="json"),
                },
            ) from None

    @app.get("/api/memos", response_model=MemoListResponse)
    async def list_memos(_token: Annotated[str, Depends(require_ready)]) -> MemoListResponse:
        return await read_memos(store)

    @app.post("/api/memos", response_model=MemoSummary, status_code=201)
    async def create_memo(
        body: MemoCreateBody,
        active: Annotated[MemoStore, Depends(write_store)],
    ) -> MemoSummary:
        try:
            memo = await write_memo(partial(active.add_memo, body.content), notify)
        except MemoOverCapacityError as error:
            raise HTTPException(
                409, {"code": "memo_over_capacity", "message": str(error)}
            ) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return MemoSummary.model_validate(memo)

    @app.patch("/api/memos/{memo_id}", response_model=MemoSummary)
    async def update_memo(
        memo_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
        body: MemoUpdateBody,
        active: Annotated[MemoStore, Depends(write_store)],
    ) -> MemoSummary:
        try:
            memo = await write_memo(
                partial(active.update_memo, memo_id, body.content, revision=body.revision), notify
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if memo is None:
            raise HTTPException(404, "未找到这条备忘录。")
        return MemoSummary.model_validate(memo)

    @app.delete("/api/memos/{memo_id}", status_code=204)
    async def delete_memo(
        memo_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
        revision: Annotated[int, Query(ge=1, le=2**63 - 1)],
        active: Annotated[MemoStore, Depends(write_store)],
    ) -> Response:
        deleted = await write_memo(partial(active.delete_memo, memo_id, revision=revision), notify)
        if not deleted:
            raise HTTPException(404, "未找到这条备忘录。")
        return Response(status_code=204)
