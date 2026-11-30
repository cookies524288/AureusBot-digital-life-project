"""D229 本地插件 UI 静态资源读取。"""

from collections.abc import Awaitable, Callable
from os import PathLike, stat_result
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from starlette.datastructures import Headers
from starlette.responses import FileResponse, Response
from starlette.staticfiles import NotModifiedResponse, StaticFiles
from starlette.types import Scope

_PLUGIN_ID = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")
_UI_SUFFIXES = frozenset(
    {
        ".avif",
        ".css",
        ".gif",
        ".ico",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".mjs",
        ".otf",
        ".png",
        ".svg",
        ".ttf",
        ".webp",
        ".woff",
        ".woff2",
    }
)


class _PluginFiles(StaticFiles):
    """只为一个插件提供路径，复用 Starlette 的文件与条件请求检查。"""

    def file_response(
        self,
        full_path: str | PathLike[str],
        stat_result: stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = FileResponse(
            full_path,
            stat_result=stat_result,
            status_code=status_code,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )
        if self.is_not_modified(response.headers, Headers(scope=scope)):
            return NotModifiedResponse(response.headers)
        return response


def register_plugin_assets(
    app: FastAPI,
    plugins_dir: Path | None,
    require_ready: Callable[..., Awaitable[str]],
) -> None:
    """认证后仅读取单个插件目录中的 UI 构建资源，不列目录、不写入、不执行后端代码。"""

    @app.api_route(
        "/plugins/{plugin_id}/{asset:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    async def plugin_asset(
        plugin_id: str,
        asset: str,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
    ) -> Response:
        if plugins_dir is None or not _valid_plugin_id(plugin_id) or not _valid_asset_path(asset):
            raise HTTPException(404)

        plugin_root = plugins_dir / plugin_id
        try:
            if plugin_root.is_symlink():
                raise HTTPException(404)
            resolved_plugin_root = plugin_root.resolve(strict=True)
            resolved_plugins_root = plugins_dir.resolve(strict=True)
            if resolved_plugin_root.parent != resolved_plugins_root:
                raise HTTPException(404)
        except (OSError, ValueError):
            raise HTTPException(404) from None
        if not resolved_plugin_root.is_dir():
            raise HTTPException(404)

        suffix = Path(asset).suffix.lower()
        if suffix not in _UI_SUFFIXES:
            raise HTTPException(404)

        try:
            resolved_asset = (resolved_plugin_root / asset).resolve(strict=True)
            resolved_asset.relative_to(resolved_plugin_root)
        except (OSError, ValueError):
            raise HTTPException(404) from None
        if not resolved_asset.is_file():
            raise HTTPException(404)

        files = _PluginFiles(directory=resolved_plugin_root, check_dir=False)
        return await files.get_response(
            resolved_asset.relative_to(resolved_plugin_root).as_posix(), request.scope
        )


def _valid_plugin_id(plugin_id: str) -> bool:
    return (
        bool(plugin_id)
        and plugin_id[0] in "abcdefghijklmnopqrstuvwxyz0123456789"
        and len(plugin_id) <= 64
        and all(character in _PLUGIN_ID for character in plugin_id)
    )


def _valid_asset_path(asset: str) -> bool:
    if not asset or "\\" in asset or ":" in asset:
        return False
    return all(
        part not in {"", ".", ".."} and not part.endswith((".", " ")) for part in asset.split("/")
    )
