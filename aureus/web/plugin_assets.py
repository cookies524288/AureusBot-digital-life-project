"""D266 本地插件已验证快照的静态资源。"""

import re
from collections.abc import Awaitable, Callable
from mimetypes import guess_type
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response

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


def register_plugin_assets(
    app: FastAPI,
    require_ready: Callable[..., Awaitable[str]],
    same_http_origin: Callable[[Request], bool],
    snapshot_asset: Callable[[str, str, str], bytes | None],
) -> None:
    """仅读取通过本次激活固定的内容。"""

    @app.api_route(
        "/plugins/{plugin_id}/{package_sha256}/{asset:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    def plugin_asset(
        plugin_id: str,
        package_sha256: str,
        asset: str,
        request: Request,
        _token: Annotated[str, Depends(require_ready)],
    ) -> Response:
        fetch_site = request.headers.get("sec-fetch-site")
        if (fetch_site is not None and fetch_site != "same-origin") or (
            "origin" in request.headers and not same_http_origin(request)
        ):
            raise HTTPException(403)
        suffix = PurePosixPath(asset).suffix.lower()
        if suffix not in _UI_SUFFIXES or not _valid_asset_path(asset):
            raise HTTPException(404)
        content = snapshot_asset(plugin_id, package_sha256, asset)
        if content is None:
            raise HTTPException(404)

        media_type = "text/javascript" if suffix in {".js", ".mjs"} else guess_type(asset)[0]
        return Response(
            content if request.method == "GET" else b"",
            media_type=media_type or "application/octet-stream",
            headers={
                "Cache-Control": "no-store",
                "Content-Length": str(len(content)),
                "Content-Security-Policy": "sandbox; default-src 'none'",
                "Cross-Origin-Resource-Policy": "same-origin",
                "X-Content-Type-Options": "nosniff",
            },
        )


def _valid_asset_path(asset: str) -> bool:
    return all(
        re.fullmatch(r"[A-Za-z0-9._-]+", part) is not None and not part.endswith(".")
        for part in asset.split("/")
    )
