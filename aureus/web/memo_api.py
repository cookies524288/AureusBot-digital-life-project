"""Authenticated console routes for long-term manually maintained memos (D501)."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response

from aureus.agenda.memos import DEFAULT_MEMO_MAX_ITEMS, MemoStore

from .api_contracts import MemoCreateBody, MemoListResponse, MemoSummary, MemoUpdateBody


def register_memo_routes(
    app: FastAPI,
    *,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    store: MemoStore | None,
    on_change: Callable[[str], None],
) -> None:
    """Register CRUD routes for the shared memo notebook."""

    def require_enabled_store() -> MemoStore:
        if store is None or not store.enabled:
            raise HTTPException(409, "备忘录当前未开启。")
        return store

    @app.get("/api/memos", response_model=MemoListResponse)
    async def list_memos(_token: Annotated[str, Depends(require_ready)]) -> MemoListResponse:
        if store is None or not store.enabled:
            return MemoListResponse(
                enabled=False,
                max_items=store.max_items if store is not None else DEFAULT_MEMO_MAX_ITEMS,
                items=[],
            )
        rows = await asyncio.to_thread(store.list_memos)
        return MemoListResponse(
            enabled=True,
            max_items=store.max_items,
            items=[
                MemoSummary(
                    id=row.id,
                    content=row.content,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ],
        )

    @app.post("/api/memos", response_model=MemoSummary, status_code=201)
    async def create_memo(
        request: Request,
        body: MemoCreateBody,
        _token: Annotated[str, Depends(require_ready)],
    ) -> MemoSummary:
        if not same_origin(request):
            raise HTTPException(403, "请求来源无效。")
        active = require_enabled_store()
        try:
            memo = await asyncio.to_thread(active.add_memo, body.content)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        on_change("memos")
        return MemoSummary(
            id=memo.id,
            content=memo.content,
            created_at=memo.created_at,
            updated_at=memo.updated_at,
        )

    @app.patch("/api/memos/{memo_id}", response_model=MemoSummary)
    async def update_memo(
        memo_id: int,
        request: Request,
        body: MemoUpdateBody,
        _token: Annotated[str, Depends(require_ready)],
    ) -> MemoSummary:
        if not same_origin(request):
            raise HTTPException(403, "请求来源无效。")
        active = require_enabled_store()
        try:
            memo = await asyncio.to_thread(active.update_memo, memo_id, body.content)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if memo is None:
            raise HTTPException(404, "未找到这条备忘录。")
        on_change("memos")
        return MemoSummary(
            id=memo.id,
            content=memo.content,
            created_at=memo.created_at,
            updated_at=memo.updated_at,
        )

    @app.delete("/api/memos/{memo_id}", status_code=204)
    async def delete_memo(
        memo_id: int,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
    ) -> Response:
        if not same_origin(request):
            raise HTTPException(403, "请求来源无效。")
        active = require_enabled_store()
        deleted = await asyncio.to_thread(active.delete_memo, memo_id)
        if not deleted:
            raise HTTPException(404, "未找到这条备忘录。")
        on_change("memos")
        return Response(status_code=204)
