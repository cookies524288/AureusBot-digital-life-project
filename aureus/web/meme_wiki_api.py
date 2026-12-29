"""同源网页会话的本地梗库导入接口。"""

import asyncio
import csv
from collections.abc import Awaitable, Callable
from io import StringIO
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from aureus.common import Clock
from aureus.memory.meme_catalog import CatalogStatus, CatalogUpdateError, MemeCatalog
from aureus.memory.meme_wiki import MemeWiki

from .meme_wiki_contracts import MemeImportResponse

_MAX_BYTES = 16 * 1024 * 1024


class CatalogSettings(BaseModel):
    """维护者分别选择词库启用与联网同步。"""

    model_config = ConfigDict(extra="forbid")
    enabled: bool
    auto_update: bool


def register_meme_wiki_routes(
    app: FastAPI,
    database: Path,
    clock: Clock,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
) -> None:
    """接收维护者直接上传的 JSON 或 CSV。"""
    wiki = MemeWiki(database)
    catalog = MemeCatalog(database)

    @app.get("/api/memes/catalog")
    def catalog_status(_token: Annotated[str, Depends(require_ready)]) -> CatalogStatus:
        return catalog.status()

    @app.put("/api/memes/catalog")
    def configure_catalog(
        settings: CatalogSettings, request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> CatalogStatus:
        if not same_origin(request):
            raise HTTPException(403, "请从当前网页设置梗库。")
        return catalog.configure(settings.enabled, settings.auto_update)

    @app.post("/api/memes/catalog/update")
    def update_catalog(
        request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> CatalogStatus:
        if not same_origin(request):
            raise HTTPException(403, "请从当前网页更新梗库。")
        try:
            return catalog.refresh(clock)
        except PermissionError as error:
            raise HTTPException(409, str(error)) from error
        except CatalogUpdateError as error:
            raise HTTPException(502, str(error)) from error

    @app.post("/api/memes/import", response_model=MemeImportResponse)
    async def import_memes(
        request: Request,
        format: Literal["json", "csv"],
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, int]:
        if not same_origin(request):
            raise HTTPException(403, "请从当前网页导入梗库。")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > _MAX_BYTES:
                raise HTTPException(413, "梗库文件最大为 16 MiB。")
            data.extend(chunk)
        try:
            entries = StringIO(data.decode("utf-8-sig"), newline="")
            count = await asyncio.to_thread(wiki.import_entries, entries, format)
        except (ValueError, csv.Error) as error:
            raise HTTPException(422, str(error)) from error
        return {"imported": count}
