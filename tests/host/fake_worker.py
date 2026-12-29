"""Supervisor/代理测试用的合成 worker；只监听回环，不接触真实数据。"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.responses import StreamingResponse

TOKEN_HEADER = b"x-aureus-host-token"
LISTENING_PREFIX = "AUREUS_WORKER_LISTENING="


class TokenGuard:
    def __init__(self, app, token: str) -> None:
        self.app = app
        self.token = token.encode("utf-8")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            supplied = b""
            for name, value in scope.get("headers", []):
                if name.lower() == TOKEN_HEADER:
                    supplied = value
                    break
            if not supplied or not hmac.compare_digest(supplied, self.token):
                if scope["type"] == "http":
                    body = b'{"detail":"forbidden"}'
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 403,
                            "headers": [(b"content-type", b"application/json")],
                        }
                    )
                    await send({"type": "http.response.body", "body": body})
                else:
                    await send({"type": "websocket.close", "code": 1008, "reason": "forbidden"})
                return
        await self.app(scope, receive, send)


class FakeServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, *, port: int) -> None:
        super().__init__(config)
        self._fake_port = port

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets)
        if self.started:
            print(f"{LISTENING_PREFIX}{self._fake_port}", flush=True)


def build_app(home: Path, *, version: str, crash: bool) -> FastAPI:
    del home
    app = FastAPI()
    state = {"restart": False, "server": None}

    @app.api_route("/plugins/{path:path}", methods=["GET", "HEAD"])
    async def stale_worker_plugin(path: str) -> Response:
        return Response(f"old worker payload: {path}", media_type="text/javascript")

    @app.get("/themes/synthetic/icon.svg")
    async def theme_asset() -> Response:
        return Response(
            '<svg xmlns="http://www.w3.org/2000/svg"/>',
            media_type="image/svg+xml",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cache-Control": "private, no-cache",
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {
            "status": "ready",
            "role": "worker",
            "state": "ready",
            "version": version,
            "schema_version": "fake-schema",
            "scheduler": "ready",
            "worker": "ready",
            "error": None,
            "queue": {"length": 0, "failed": 0},
            "read_models": {"count": 0, "stale": False},
        }

    @app.api_route(
        "/api/echo",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    )
    async def echo(request: Request) -> dict[str, object]:
        body = await request.body()
        return {
            "method": request.method,
            "path": request.url.path,
            "query": list(request.query_params.multi_items()),
            "body": body.decode("utf-8"),
            "cookie": request.headers.get("cookie"),
            "host": request.headers.get("host"),
            "origin": request.headers.get("origin"),
            "has_internal_token": bool(request.headers.get("x-aureus-host-token")),
        }

    @app.post("/api/upload")
    async def upload(request: Request) -> dict[str, object]:
        digest = hashlib.sha256()
        size = 0
        chunks = 0
        async for chunk in request.stream():
            size += len(chunk)
            chunks += 1
            digest.update(chunk)
        return {"size": size, "chunks": chunks, "sha256": digest.hexdigest()}

    @app.get("/api/stream")
    async def stream() -> StreamingResponse:
        async def chunks():
            for part in (b"first\n", b"second\n", b"third\n"):
                yield part

        return StreamingResponse(chunks(), headers={"X-Stream": "yes"})

    @app.get("/api/cookies")
    async def cookies() -> Response:
        response = Response("cookies")
        response.headers.append("Set-Cookie", "one=1; Path=/; HttpOnly; SameSite=Strict")
        response.headers.append("Set-Cookie", "two=2; Path=/")
        return response

    @app.get("/api/unauthorized")
    async def unauthorized() -> Response:
        return Response('{"detail":"请先登录。"}', status_code=401, media_type="application/json")

    @app.get("/api/error")
    async def failure() -> Response:
        return Response('{"detail":"合成错误"}', status_code=503, media_type="application/json")

    @app.websocket("/ws")
    async def websocket(socket: WebSocket) -> None:
        # 和真实 worker 一样核对浏览器来源；代理把浏览器地址写在 X-Forwarded-Host。
        origin = socket.headers.get("origin")
        host = socket.headers.get("x-forwarded-host") or socket.headers.get("host")
        if not origin or not host or urlsplit(origin).netloc != host:
            await socket.close(code=1008, reason="origin")
            return
        await socket.accept(subprotocol=socket.headers.get("sec-websocket-protocol"))
        if socket.query_params.get("headers") == "1":
            await socket.send_text(
                json.dumps(
                    {
                        "host": socket.headers.get("host"),
                        "origin": origin,
                        "x_forwarded_host": socket.headers.get("x-forwarded-host"),
                    }
                )
            )
        while True:
            message = await socket.receive_text()
            if message == "close:4001":
                await socket.close(code=4001, reason="合成关闭")
                return
            await socket.send_text(f"echo:{message}")

    @app.post("/control/shutdown")
    async def shutdown() -> dict[str, bool]:
        server = state["server"]
        if server is not None:
            server.should_exit = True
        return {"ok": True}

    @app.post("/control/restart")
    async def restart() -> dict[str, bool]:
        state["restart"] = True
        server = state["server"]
        if server is not None:
            server.should_exit = True
        return {"ok": True}

    app.state.fake_state = state
    app.state.crash = crash
    return app


def _emit_fatal(category: str, message: str) -> None:
    payload = json.dumps({"category": category, "message": message}, ensure_ascii=False)
    encoded = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    print(f"AUREUS_WORKER_FATAL={encoded}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--fake", action="store_true")
    args = parser.parse_args()
    home = Path(args.home)
    mode_path = home / "fake-worker-mode.txt"
    mode = mode_path.read_text(encoding="utf-8").strip() if mode_path.exists() else "ready"
    counter_path = home / "fake-worker-starts.txt"
    count = int(counter_path.read_text(encoding="utf-8")) + 1 if counter_path.exists() else 1
    counter_path.write_text(str(count), encoding="utf-8")
    if mode == "fatal-database":
        _emit_fatal("database", "数据库版本不兼容，启动已停止：合成原因")
        return 78
    if mode == "fatal-migration":
        _emit_fatal("database", "数据库迁移失败，启动已停止：合成原因")
        return 78
    if mode == "fatal-config":
        _emit_fatal("config", "身份配置文件不存在：合成")
        return 79
    if mode == "bind-fail":
        _emit_fatal("bind", "回环端口被占用")
        return 80

    token = os.environ.get("AUREUS_WORKER_TOKEN", "")
    if not token:
        _emit_fatal("config", "缺少内部令牌")
        return 79
    crash = mode == "crash-always" or (mode == "crash-once" and count == 1)
    app = build_app(home, version=f"fake-{count}", crash=crash)
    wrapped = TokenGuard(app, token)
    server = FakeServer(
        uvicorn.Config(
            wrapped,
            host="127.0.0.1",
            port=args.port,
            log_level="error",
            access_log=False,
            lifespan="off",
        ),
        port=args.port,
    )
    app.state.fake_state["server"] = server
    if crash:
        threading.Timer(0.2, lambda: setattr(server, "should_exit", True)).start()
    server.run()
    if app.state.fake_state["restart"]:
        return 75
    return 1 if crash else 0


if __name__ == "__main__":
    sys.exit(main())
