"""D111 学习工作台的认证静态入口与离线资源。"""

import os
import re
from collections.abc import Awaitable, Callable
from os import stat_result
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import Scope

WORKBENCH_ROOT = Path(__file__).parent / "static" / "learning-workbench"
_ENTRY_FILES = frozenset({"index.html", "workbench.js", "workbench.css"})
_HASHED_ASSET_NAME = re.compile(r"-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+$")
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "frame-ancestors 'self'; base-uri 'self'; object-src 'none'"
    ),
}


def _cache_control(full_path: str | os.PathLike[str]) -> str:
    """入口文件每次协商、带哈希的构建资源长期缓存，其余文件不缓存。"""
    relative = Path(full_path).resolve().relative_to(WORKBENCH_ROOT.resolve())
    if len(relative.parts) == 1 and relative.name in _ENTRY_FILES:
        return "private, no-cache"
    if relative.parts[0] == "assets" and _HASHED_ASSET_NAME.search(relative.name):
        return "private, max-age=31536000, immutable"
    return "no-store"


class _WorkbenchFiles(StaticFiles):
    """沿用 StaticFiles 的路径检查和条件请求处理，只按文件类别补缓存头。"""

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = FileResponse(
            full_path,
            status_code=status_code,
            stat_result=stat_result,
            headers={"Cache-Control": _cache_control(full_path), **_SECURITY_HEADERS},
        )
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response


_workbench_files = _WorkbenchFiles(directory=WORKBENCH_ROOT, html=True, check_dir=False)


def register_learning_assets(app: FastAPI, require_ready: Callable[..., Awaitable[str]]) -> None:
    """沿用 Aureus 登录，只提供构建目录内的同源文件。"""

    @app.get("/learning-workbench/{asset:path}", include_in_schema=False)
    async def learning_asset(
        asset: str, request: Request, _token: Annotated[str, Depends(require_ready)]
    ) -> Response:
        return await _workbench_files.get_response(asset, request.scope)
