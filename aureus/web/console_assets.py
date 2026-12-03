"""D226 新网页的已知页面和静态资源。"""

import re
from os import PathLike, stat_result
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import Scope

CONSOLE_PAGE_PATHS = (
    "/auth",
    "/overview",
    "/timeline",
    "/chat",
    "/people",
    "/memory",
    "/memory/profiles",
    "/memory/images",
    "/memory/text",
    "/memory/graph",
    "/memory/transfer",
    "/memory/flow",
    "/memory/operations",
    "/memory/inspection",
    "/monitor",
    "/monitor/logs",
    "/inbox",
    "/config",
    "/persona",
    "/keys",
    "/prompts",
    "/models",
    "/organs",
    "/learning",
    "/plugins",
)
_EXTENSION_PATH = re.compile(r"[a-z0-9][a-z0-9-]{0,63}(?:/[a-z0-9][a-z0-9-]{0,63})*")
_HASHED_ASSET_NAME = re.compile(r"-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+$")
_MEDIA_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
SHARED_ASSET_MEDIA_TYPES = {
    "ark-pixel.woff2": "font/woff2",
    "organ-tile.png": "image/png",
    "memory-graph.js": "text/javascript",
}


class _ConsoleFiles(StaticFiles):
    """只提供请求的文件，不启用目录索引或 SPA 回退。"""

    def file_response(
        self,
        full_path: str | PathLike[str],
        stat_result: stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        path = Path(full_path)
        cache_control = (
            "private, max-age=31536000, immutable"
            if _HASHED_ASSET_NAME.search(path.name)
            else "private, no-cache"
        )
        response = FileResponse(
            path,
            media_type=_MEDIA_TYPES.get(path.suffix),
            status_code=status_code,
            stat_result=stat_result,
            headers={"Cache-Control": cache_control, "X-Content-Type-Options": "nosniff"},
        )
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response


def register_console_assets(app: FastAPI, root: Path) -> None:
    """接管新壳入口；未知路径继续交给 FastAPI。"""
    entry = _ConsoleFiles(directory=root, check_dir=False)
    assets = _ConsoleFiles(directory=root / "assets", check_dir=False)

    async def console_index(request: Request) -> Response:
        return await entry.get_response("index.html", request.scope)

    for path in ("/", *CONSOLE_PAGE_PATHS):
        app.add_api_route(path, console_index, methods=["GET", "HEAD"], include_in_schema=False)

    @app.api_route(
        "/extensions/{extension_path:path}", methods=["GET", "HEAD"], include_in_schema=False
    )
    async def extension_index(extension_path: str, request: Request) -> Response:
        if not _EXTENSION_PATH.fullmatch(extension_path):
            raise HTTPException(status_code=404)
        return await console_index(request)

    @app.api_route("/console/assets/{asset:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def console_asset(asset: str, request: Request) -> Response:
        if (
            "\\" in asset
            or ":" in asset
            or any(not part or part.endswith((".", " ")) for part in asset.split("/"))
        ):
            raise HTTPException(status_code=404)
        return await assets.get_response(asset, request.scope)
