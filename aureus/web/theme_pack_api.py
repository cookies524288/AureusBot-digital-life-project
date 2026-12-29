"""材质包的公开读取、静态服务和维护者管理接口（D310）。"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .api_contracts import ActiveThemePackResponse, ThemePackCatalogResponse, ThemePackMetadata
from .config_api import _translate_errors
from .config_files import ConfigService
from .theme_packs import (
    BUILTIN_THEME_PACK_ID,
    MAX_ZIP_BYTES,
    ThemePack,
    ThemePackConflict,
    ThemePackError,
    ThemePackMissing,
    ThemePackService,
    builtin_theme_pack,
)

_MEDIA_TYPES = {
    ".json": "application/json",
    ".css": "text/css",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}


class ThemePackActivation(BaseModel):
    """请求激活的材质包 ID。"""

    pack_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")


def _active_state(active_id: str, pack: ThemePack, reason: str | None = None) -> dict[str, object]:
    return {
        "active_id": active_id,
        "pack": pack.public_metadata(),
        "fallback_to_default": reason is not None,
        "fallback_reason": reason,
        "revision": pack.revision,
    }


def register_theme_pack_routes(
    app: FastAPI,
    config: ConfigService | None,
    initial_id: str,
    require_ready: Callable[..., Awaitable[str]],
    same_origin: Callable[[Request], bool],
    may_preview: Callable[[Request], Awaitable[bool]],
    on_change: Callable[[str], None],
) -> None:
    """接入外观 API，材质校验与文件读写在线程执行。"""
    service = ThemePackService(config.paths.themes_dir) if config is not None else None

    def active_id() -> str:
        return config.runtime.web.theme_pack if config is not None else initial_id

    def management_service() -> tuple[ConfigService, ThemePackService]:
        if config is None or service is None:
            raise HTTPException(503, detail="当前未挂载材质包数据目录。")
        return config, service

    def check_origin(request: Request) -> None:
        if not same_origin(request):
            raise HTTPException(403, detail="请求来源不匹配。")

    @app.get("/api/theme-packs/active", response_model=ActiveThemePackResponse)
    async def read_active(response: Response) -> dict[str, object]:
        requested = active_id()
        reason = None
        pack = builtin_theme_pack()
        if requested != BUILTIN_THEME_PACK_ID:
            if service is None:
                reason = "当前未挂载材质包数据目录。"
            else:
                try:
                    pack = await asyncio.to_thread(service.load, requested)
                except ThemePackError as error:
                    reason = "；".join(error.errors)
        response.headers["Cache-Control"] = "no-store"
        return _active_state(requested, pack, reason)

    @app.get("/api/theme-packs", response_model=ThemePackCatalogResponse)
    async def list_packs(_token: Annotated[str, Depends(require_ready)]) -> dict[str, object]:
        _, manager = management_service()
        try:
            packs, invalid = await asyncio.to_thread(manager.scan)
        except ThemePackError as error:
            raise HTTPException(422, detail=error.errors) from error
        return {
            "active_id": active_id(),
            "packs": [pack.public_metadata() for pack in packs],
            "invalid_packs": [asdict(pack) for pack in invalid],
        }

    @app.put("/api/theme-packs/active", response_model=ActiveThemePackResponse)
    async def activate(
        payload: ThemePackActivation,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
    ) -> dict[str, object]:
        check_origin(request)
        settings, manager = management_service()
        async with settings.write_lock:
            try:
                pack = await asyncio.to_thread(manager.load, payload.pack_id)
            except ThemePackMissing as error:
                raise HTTPException(404, detail=str(error)) from error
            except ThemePackError as error:
                raise HTTPException(422, detail=error.errors) from error
            with _translate_errors(settings):
                await asyncio.to_thread(settings.activate_theme_pack, payload.pack_id)
        on_change("theme-packs")
        return _active_state(payload.pack_id, pack)

    @app.post("/api/theme-packs/import", response_model=ThemePackMetadata)
    async def import_pack(
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
        file: Annotated[UploadFile, File()],
        overwrite: Annotated[bool, Form()] = False,
    ) -> dict[str, object]:
        check_origin(request)
        settings, manager = management_service()
        if PurePosixPath(file.filename or "").suffix.lower() != ".zip":
            raise HTTPException(422, detail=["请选择 .zip 材质包。"])
        content = await file.read(MAX_ZIP_BYTES + 1)
        async with settings.write_lock:
            try:
                pack = await asyncio.to_thread(manager.install, content, overwrite=overwrite)
            except ThemePackConflict as error:
                raise HTTPException(409, detail=str(error)) from error
            except ThemePackError as error:
                raise HTTPException(422, detail=error.errors) from error
        on_change("theme-packs")
        return pack.public_metadata()

    @app.delete("/api/theme-packs/{pack_id}", status_code=204)
    async def delete_pack(
        pack_id: str, request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> Response:
        check_origin(request)
        if pack_id == BUILTIN_THEME_PACK_ID:
            raise HTTPException(400, detail="不能删除内置材质包。")
        settings, manager = management_service()
        async with settings.write_lock:
            try:
                await asyncio.to_thread(manager.delete, pack_id)
            except ThemePackMissing as error:
                raise HTTPException(404, detail=str(error)) from error
            except ThemePackError as error:
                raise HTTPException(422, detail=error.errors) from error
            if active_id() == pack_id:
                with _translate_errors(settings):
                    await asyncio.to_thread(settings.activate_theme_pack, BUILTIN_THEME_PACK_ID)
        on_change("theme-packs")
        return Response(status_code=204)

    @app.get(
        "/api/theme-packs/template.zip",
        response_class=Response,
        responses={
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        },
    )
    async def download_template(_token: Annotated[str, Depends(require_ready)]) -> Response:
        _, manager = management_service()
        content = await asyncio.to_thread(manager.template_zip)
        return Response(
            content,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="aureus-theme-template.zip"'},
        )

    @app.api_route(
        "/themes/{pack_id}/{asset:path}", methods=["GET", "HEAD"], include_in_schema=False
    )
    async def serve_asset(pack_id: str, asset: str, request: Request) -> Response:
        if pack_id != active_id() and not await may_preview(request):
            raise HTTPException(403, detail="只允许公开读取当前激活的材质包。")
        media_type = _MEDIA_TYPES.get(PurePosixPath(asset).suffix.lower())
        if service is None or media_type is None:
            raise HTTPException(404)
        try:
            pack = await asyncio.to_thread(service.load, pack_id)
        except ThemePackError as error:
            raise HTTPException(404) from error
        content = pack.asset(asset)
        if content is None:
            raise HTTPException(404)
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "private, no-cache",
            "Content-Length": str(len(content)),
        }
        if media_type == "image/svg+xml":
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return Response(
            b"" if request.method == "HEAD" else content, media_type=media_type, headers=headers
        )
