"""学习页的语言包下载、无写入预览和确认导入。"""

import asyncio
import sqlite3
from collections.abc import Awaitable, Callable
from hashlib import sha256
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from typing_extensions import TypedDict

from aureus.common import Clock, SystemClock
from aureus.memory.language import LanguageKind, LanguageStore
from aureus.memory.language_package import (
    MAX_PACKAGE_BYTES,
    ExpressionPackage,
    JargonPackage,
    make_package,
    read_package,
)

_PATH = "/api/resources/learning/package/{kind}"


class LanguagePackagePreview(TypedDict):
    """Preview before saving the selected file."""

    digest: str
    can_save: int
    can_recall: int


class LanguagePackageReceipt(TypedDict):
    """A committed import may lack a post-write recall count."""

    added: int
    skipped: int
    can_recall: int | None


def register_language_package_routes(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    language: LanguageStore | None,
    clock: Clock | None,
) -> None:
    """包的复用由条目审核和状态决定，不使用会话标记授权。"""
    package_clock = clock or SystemClock()

    @app.get(_PATH, response_model=ExpressionPackage | JargonPackage)
    async def export_package(
        kind: LanguageKind, _token: Annotated[str, Depends(require_ready)]
    ) -> Response:
        if language is None:
            raise HTTPException(409, "学习功能当前关闭。")
        try:
            timestamp = package_clock.now().isoformat()
            data = await asyncio.to_thread(make_package, language, kind, timestamp)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return Response(
            data,
            media_type="application/json",
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="aureus-{kind}.json"',
            },
        )

    @app.post(_PATH)
    async def preview_or_import(
        kind: LanguageKind,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
        confirmed: Annotated[str | None, Query(pattern="^[0-9a-f]{64}$")] = None,
    ) -> LanguagePackagePreview | LanguagePackageReceipt:
        if not same_origin(request):
            raise HTTPException(403, "请从当前网页导入语言包。")
        if language is None:
            raise HTTPException(409, "学习功能当前关闭。")
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
            raise HTTPException(415, "请选择 MaiBot v1 格式的 JSON 语言包。")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_PACKAGE_BYTES:
                raise HTTPException(413, "语言包最大为 8 MiB。")
            data.extend(chunk)
        digest = sha256(data).hexdigest()
        if confirmed is not None and confirmed != digest:
            raise HTTPException(409, "文件与预览不同，请重新预览。")
        try:
            rows = await asyncio.to_thread(read_package, kind, bytes(data))
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if confirmed is None:
            can_recall = await asyncio.to_thread(language.package_recall_count, kind, rows)
            return {"digest": digest, "can_save": len(rows), "can_recall": can_recall}
        added = await asyncio.to_thread(language.save_package, kind, rows)
        try:
            can_recall = await asyncio.to_thread(language.package_recall_count, kind, rows)
        except sqlite3.Error:
            can_recall = None
        return {"added": added, "skipped": len(rows) - added, "can_recall": can_recall}
