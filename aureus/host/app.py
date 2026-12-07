"""host 的公开 FastAPI 应用：静态外壳、启动页和受信反向代理。"""

import asyncio
import html
import mimetypes
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from aureus import __version__
from aureus.web.auth import is_loopback
from aureus.web.console_assets import (
    CONSOLE_PAGE_PATHS,
    SHARED_ASSET_MEDIA_TYPES,
    register_console_assets,
)

from .proxy import WorkerProxy

STATIC_ROOT = Path(__file__).resolve().parents[1] / "web" / "static"
_LOADING_REFRESH_SECONDS = 1


class HealthSource(Protocol):
    """host 应用读取的最小监管器接口。"""

    @property
    def health(self) -> object:
        """当前 worker 健康快照。"""
        ...

    @property
    def worker_url(self) -> str | None:
        """Worker 的回环基地址。"""
        ...

    @property
    def token(self) -> str:
        """仅 host 与 worker 之间使用的内部令牌。"""
        ...


def create_host_app(
    supervisor: HealthSource,
    *,
    static_root: Path | None = None,
    loading_refresh_seconds: int = _LOADING_REFRESH_SECONDS,
) -> FastAPI:
    """创建 host 的公开应用。

    host 只负责静态外壳和代理；登录、数据库、插件权限和后台任务都在 worker。
    """
    root = static_root or STATIC_ROOT
    app = FastAPI(title="AureusBot Host", docs_url=None, redoc_url=None, openapi_url=None)
    proxy = WorkerProxy(supervisor)
    app.state.worker_proxy = proxy
    app.add_middleware(
        _LoadingPageMiddleware,
        supervisor=supervisor,
        refresh_seconds=loading_refresh_seconds,
    )

    register_console_assets(app, root / "console")

    @app.api_route("/legacy", methods=["GET", "HEAD"], include_in_schema=False)
    async def legacy_redirect() -> RedirectResponse:
        """旧书签跳到新壳；不继续提供旧壳 HTML。"""
        return RedirectResponse("/", status_code=307, headers={"Cache-Control": "no-store"})

    @app.api_route("/assets/{asset}", methods=["GET", "HEAD"], include_in_schema=False)
    async def shared_asset(asset: str, request: Request) -> Response:
        media_type = SHARED_ASSET_MEDIA_TYPES.get(asset)
        if media_type is None:
            raise HTTPException(404)
        path = root / asset
        if not path.is_file():
            raise HTTPException(404)
        return _static_file_response(path, request, media_type=media_type)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        path = root / "aureus.ico"
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/x-icon")

    @app.get("/api/health", include_in_schema=False)
    async def api_health() -> JSONResponse:
        probe = getattr(supervisor, "probe_health", None)
        health = await asyncio.to_thread(probe) if callable(probe) else supervisor.health
        state = getattr(health, "state", "failed")
        payload = {
            "status": state,
            "role": "host",
            "state": state,
            "version": __version__,
            "schema_version": getattr(health, "schema_version", None),
            "scheduler": getattr(health, "scheduler", None) or "unknown",
            "worker": state,
            "error": _public_health_error(state, getattr(health, "error", None)),
            "restarts": int(getattr(health, "restarts", 0)),
            "proxy": proxy.metrics.to_dict(),
        }
        return JSONResponse(
            payload,
            status_code=200 if state == "ready" else 503,
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/host/status", include_in_schema=False)
    async def host_status(request: Request) -> dict[str, object]:
        client = request.client.host if request.client else ""
        host_name = request.url.hostname or ""
        if not is_loopback(client) or not is_loopback(host_name):
            raise HTTPException(404)
        health = supervisor.health
        return {
            "state": getattr(health, "state", "failed"),
            "version": getattr(health, "version", None),
            "error": getattr(health, "error", None),
        }

    @app.api_route("/api", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    async def api_root(request: Request) -> Response:
        return await proxy.http(request)

    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    async def api_proxy(path: str, request: Request) -> Response:
        del path
        return await proxy.http(request)

    @app.api_route(
        "/plugins/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def plugin_ui_proxy(path: str, request: Request) -> Response:
        # 插件快照需要 worker 内的授权状态；3.141 前先保留 worker 路由并代理。
        del path
        return await proxy.http(request)

    @app.api_route("/themes/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def theme_assets_proxy(path: str, request: Request) -> Response:
        del path
        return await proxy.http(request)

    @app.websocket("/ws")
    async def websocket_proxy(socket: WebSocket) -> None:
        if not _browser_same_origin(socket):
            await socket.close(code=1008, reason="来源不匹配。")
            return
        await proxy.websocket(socket)

    @app.websocket("/terminal/ws")
    async def terminal_proxy(socket: WebSocket) -> None:
        if not _local_terminal_socket(socket):
            await socket.close(code=1008, reason="终端只允许本机连接。")
            return
        await proxy.websocket(socket, upstream_path="/ws/terminal")

    return app


class _LoadingPageMiddleware(BaseHTTPMiddleware):
    """worker 未就绪时用加载/错误页替换新壳入口；静态资源仍可读取。"""

    def __init__(
        self,
        app: ASGIApp,
        *,
        supervisor: HealthSource,
        refresh_seconds: int,
    ) -> None:
        super().__init__(app)
        self._supervisor = supervisor
        self._refresh_seconds = refresh_seconds

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method in {"GET", "HEAD"} and _is_console_page(request.url.path):
            health = self._supervisor.health
            if getattr(health, "state", "failed") != "ready":
                state = getattr(health, "state", "failed")
                error = getattr(health, "error", None)
                return HTMLResponse(
                    _loading_page(state, error, self._refresh_seconds),
                    status_code=200,
                    headers={"Cache-Control": "no-store"},
                )
        return await call_next(request)


def _is_console_page(path: str) -> bool:
    return path == "/" or path in CONSOLE_PAGE_PATHS or path.startswith("/extensions/")


def _browser_same_origin(socket: WebSocket) -> bool:
    """浏览器握手的 Origin 必须和浏览器看到的 Host 一致。

    worker 看到的 Host 是 host 代理自己的回环地址，核对不了浏览器地址；
    在 host 这一层先拒绝跨站页面发起的 WebSocket。
    """
    origin = socket.headers.get("origin")
    host = socket.headers.get("host")
    if not origin or not host:
        return False
    return urlsplit(origin).netloc == host


def _local_terminal_socket(socket: WebSocket) -> bool:
    client = socket.client.host if socket.client else ""
    host = socket.headers.get("host", "")
    host_name = urlsplit(f"//{host}").hostname or ""
    if not is_loopback(client) or not is_loopback(host_name):
        return False
    origin = socket.headers.get("origin")
    return not (origin is not None and urlsplit(origin).netloc != host)


def _loading_page(state: object, error: object, refresh_seconds: int) -> str:
    if state == "failed":
        reason = str(error or "核心启动失败，请查看日志。")
        refresh = ""
        heading = "核心启动失败"
    elif state == "restarting":
        reason = str(error or "核心正在重启。")
        refresh = f'<meta http-equiv="refresh" content="{refresh_seconds}">'
        heading = "核心正在重启"
    elif state == "stopped":
        reason = "核心已经停止。"
        refresh = ""
        heading = "核心已停止"
    else:
        return _startup_page(refresh_seconds)
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"{refresh}<title>{html.escape(heading)}</title>"
        "<style>body{margin:0;min-height:100vh;display:grid;place-items:center;"
        "background:#111;color:#eee;font:16px/1.7 system-ui,sans-serif}"
        "main{max-width:44rem;padding:2rem}h1{font-size:1.4rem}"
        "p{color:#bbb;white-space:pre-wrap}</style></head><body><main>"
        f"<h1>{html.escape(heading)}</h1><p>{html.escape(reason)}</p>"
        "</main></body></html>"
    )


def _startup_page(refresh_seconds: int) -> str:
    """核心启动期间沿用启动器的像素画面，就绪后保留原地址与启动回执。"""
    shell = (STATIC_ROOT / "startup-shell.html").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<noscript><meta http-equiv="refresh" content="{refresh_seconds}"></noscript>
<title>Aureus</title></head><body>{shell}<script>
let theme = 'light';
try {{
  if (localStorage.getItem('aureus-theme') === 'dark') theme = 'dark';
}} catch {{ /* 浏览器禁用本地存储时，沿用控制台的默认主题。 */ }}
document.documentElement.dataset.theme = theme;
const shell = document.getElementById('startup-shell');
const destination = new URL(location.href);
const stamp = Number(destination.searchParams.get('aureus-startup-at'));
const startupAt = Number.isSafeInteger(stamp) && stamp > 0 ? stamp : Date.now();
shell.style.setProperty('--startup-elapsed', `${{Math.max(0, Date.now() - startupAt)}}ms`);
shell.style.setProperty('--startup-progress', '55');
shell.setAttribute('aria-valuenow', '55');
shell.querySelector('[data-startup-percent]').textContent = '55%';
async function pollCore() {{
  const response = await fetch('/api/health', {{cache:'no-store'}});
  const health = await response.json();
  if (health.state === 'ready') {{
    destination.searchParams.set('aureus-startup-at', String(startupAt));
    history.replaceState(history.state, '', destination);
    try {{ sessionStorage.setItem('aureus-startup-pending', '1'); }}
    catch {{ /* 无法写入一次性动效标记时，继续进入已就绪的页面。 */ }}
  }}
  if (health.state === 'starting') {{
    setTimeout(checkCore, {refresh_seconds * 1000});
    return;
  }}
  location.reload();
}}
function checkCore() {{ pollCore().catch(() => location.reload()); }}
checkCore();
</script></body></html>"""


def _public_health_error(state: str, error: object) -> str | None:
    """把启动错误压成健康接口可公开的类别，避免带出路径或内部输出。"""
    if state in {"starting", "ready", "stopped"}:
        return None
    if state == "restarting":
        return "核心正在重启。"
    message = str(error) if error is not None else ""
    if "数据库迁移" in message or "数据库版本" in message:
        return "数据库迁移或版本检查失败，请查看日志。"
    if "配置" in message or "身份" in message:
        return "配置或身份文件有问题，请查看日志。"
    if "连续异常退出" in message:
        return "核心连续异常退出，已停止自动重启。"
    return "核心启动失败，请查看日志。"


def _static_file_response(
    path: Path, request: Request, *, media_type: str | None = None
) -> Response:
    media_type = media_type or mimetypes.guess_type(path.name)[0]
    response = FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )
    if request.method == "HEAD":
        response.headers["Content-Length"] = str(path.stat().st_size)
    return response
