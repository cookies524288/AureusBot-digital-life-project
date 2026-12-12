"""Serve the built Aureus console for a static design snapshot.

Maps production console URLs (/overview, /console/assets/..., /assets/...)
onto aureus/web/static without starting the backend.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

CONSOLE_PAGES = {
    "/",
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
}

MIME_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".txt": "text/plain; charset=utf-8",
}


class Handler(BaseHTTPRequestHandler):
    """提供控制台页面和预览目录内的静态资源。"""

    root: Path

    def do_GET(self) -> None:
        """返回请求资源的响应头和正文。"""
        self._serve(send_body=True)

    def do_HEAD(self) -> None:
        """只返回请求资源的响应头。"""
        self._serve(send_body=False)

    def _serve(self, *, send_body: bool) -> None:
        path = unquote(urlsplit(self.path).path)
        target = self._resolve(path)
        if target is None:
            self.send_error(404)
            return
        data = target.read_bytes()
        self.send_response(200)
        self.send_header(
            "Content-Type",
            MIME_TYPES.get(target.suffix.lower(), "application/octet-stream"),
        )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if send_body:
            self.wfile.write(data)

    def _resolve(self, path: str) -> Path | None:
        if path == "/favicon.ico":
            return self._inside(self.root / "aureus.ico")
        if path.startswith("/console/assets/"):
            return self._inside(
                self.root / "console" / "assets" / path.removeprefix("/console/assets/")
            )
        if path.startswith("/assets/"):
            return self._inside(self.root / path.removeprefix("/assets/"))
        if path in CONSOLE_PAGES or "." not in Path(path).name:
            return self._inside(self.root / "console" / "index.html")
        return self._inside(self.root / path.lstrip("/"))

    def _inside(self, candidate: Path) -> Path | None:
        resolved = candidate.resolve()
        if not resolved.is_file() or self.root not in resolved.parents:
            return None
        return resolved

    def log_message(self, format: str, *args: object) -> None:
        """预览期间不输出逐条请求日志。"""
        return


def main() -> None:
    """按指定的静态目录和端口启动本机预览服务。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=5175)
    parser.add_argument("--root", type=Path, default=Path("aureus/web/static"))
    args = parser.parse_args()
    root = args.root.resolve()
    Handler.root = root
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"serving {root} on http://127.0.0.1:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
