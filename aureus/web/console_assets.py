"""D226 新网页的已知页面和静态资源。"""

import asyncio
import re
from errno import ENAMETOOLONG
from os import PathLike, stat_result
from pathlib import Path
from stat import S_ISREG

from anyio import to_thread
from fastapi import FastAPI, HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import FileResponse, RedirectResponse, Response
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
_GZIP_ASSET_SUFFIXES = {".js", ".css"}
_ENCODING_QUALITY = re.compile(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)")
_MEDIA_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
REVALIDATED_SHARED_ASSETS = frozenset({"ark-pixel.woff2", "organ-tile.png"})
SHARED_ASSET_MEDIA_TYPES = {
    "ark-pixel.woff2": "font/woff2",
    "organ-tile.png": "image/png",
    "memory-graph.js": "text/javascript",
}


def _accepts_gzip(headers: Headers) -> bool:
    qualities: dict[str, float] = {}
    for value in headers.getlist("accept-encoding"):
        for item in value.split(","):
            name, separator, parameter = item.lower().partition(";")
            quality = 1.0
            if separator:
                key, equals, weight = parameter.strip().partition("=")
                weight = weight.strip()
                if key.strip() != "q" or not equals or not _ENCODING_QUALITY.fullmatch(weight):
                    continue
                quality = float(weight)
            qualities[name.strip()] = quality
    gzip_quality = qualities.get("gzip", qualities.get("*", 0.0))
    return gzip_quality > 0 and gzip_quality >= qualities.get("identity", 0.0)


class _ConsoleFiles(StaticFiles):
    """只提供请求的文件，不启用目录索引或 SPA 回退。"""

    async def get_asset_response(self, path: str, scope: Scope) -> Response:
        """按请求协商同一哈希资源的表示，原文件仍负责字节范围。"""
        original = await self.get_response(path, scope)
        asset = Path(path)
        if asset.suffix not in _GZIP_ASSET_SUFFIXES or not _HASHED_ASSET_NAME.search(asset.name):
            return original

        original.headers["Vary"] = "Accept-Encoding"
        headers = Headers(scope=scope)
        if "range" in headers or not _accepts_gzip(headers):
            return original

        try:
            compressed_path, compressed_stat = await to_thread.run_sync(
                self.lookup_path, path + ".gz"
            )
        except OSError as exc:
            if exc.errno == ENAMETOOLONG:
                return original
            raise
        if compressed_stat is None or not S_ISREG(compressed_stat.st_mode):
            return original

        response = FileResponse(
            compressed_path,
            media_type=_MEDIA_TYPES[asset.suffix],
            stat_result=compressed_stat,
            headers={
                "Accept-Ranges": "none",
                "Cache-Control": original.headers["Cache-Control"],
                "Content-Encoding": "gzip",
                "Vary": "Accept-Encoding",
                "X-Content-Type-Options": "nosniff",
            },
        )
        response.headers["ETag"] = response.headers["ETag"].removesuffix('"') + '-gzip"'
        if self.is_not_modified(response.headers, headers):
            return NotModifiedResponse(response.headers)
        return response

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


def _release_download(path: Path, media_type: str) -> FileResponse:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if path.parent.is_symlink() or path.parent.is_junction():
        raise HTTPException(404, headers=headers)
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        raise HTTPException(404, headers=headers) from None
    if not S_ISREG(info.st_mode):
        raise HTTPException(404, headers=headers)
    return FileResponse(
        path, media_type=media_type, filename=path.name, stat_result=info, headers=headers
    )


def register_console_assets(app: FastAPI, root: Path) -> None:
    """接管新壳入口；未知路径继续交给 FastAPI。"""
    entry = _ConsoleFiles(directory=root, check_dir=False)
    assets = _ConsoleFiles(directory=root / "assets", check_dir=False)

    async def console_index(request: Request) -> Response:
        return await entry.get_response("index.html", request.scope)

    for path in ("/", *CONSOLE_PAGE_PATHS):
        app.add_api_route(path, console_index, methods=["GET", "HEAD"], include_in_schema=False)

    @app.api_route("/console/source.zip", methods=["GET", "HEAD"], include_in_schema=False)
    def console_source() -> FileResponse:
        return _release_download(root.parent / "aureus-source.zip", "application/zip")

    @app.api_route("/console/notices.txt", methods=["GET", "HEAD"], include_in_schema=False)
    def console_notices() -> FileResponse:
        return _release_download(root.parent / "console-NOTICES.txt", "text/plain")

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
            or asset.lower().endswith(".gz")
            or any(not part or part.endswith((".", " ")) for part in asset.split("/"))
        ):
            raise HTTPException(status_code=404)
        return await assets.get_asset_response(asset, request.scope)


def register_shared_assets(app: FastAPI, root: Path) -> None:
    """Serve the legacy redirect and shared assets after the console routes."""

    @app.api_route("/legacy", methods=["GET", "HEAD"], include_in_schema=False)
    async def legacy_redirect() -> RedirectResponse:
        """Redirect old bookmarks to the current console."""
        return RedirectResponse("/", status_code=307, headers={"Cache-Control": "no-store"})

    shared_files = StaticFiles(directory=root, check_dir=False)

    @app.api_route("/assets/{asset}", methods=["GET", "HEAD"], include_in_schema=False)
    async def shared_asset(asset: str, request: Request) -> Response:
        media_type = SHARED_ASSET_MEDIA_TYPES.get(asset)
        path = root / asset
        if media_type is None or not path.is_file():
            raise HTTPException(404)
        # Only fonts and textures support conditional requests.
        revalidated = asset in REVALIDATED_SHARED_ASSETS
        cache_control = "private, no-cache" if revalidated else "no-store"
        stat_result = await asyncio.to_thread(path.stat) if revalidated else None
        response = FileResponse(
            path,
            media_type=media_type,
            stat_result=stat_result,
            headers={"Cache-Control": cache_control},
        )
        if revalidated and shared_files.is_not_modified(response.headers, request.headers):
            return NotModifiedResponse(response.headers)
        return response

    @app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
    async def favicon() -> FileResponse:
        path = root / "aureus.ico"
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/x-icon")
