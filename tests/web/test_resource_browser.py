"""用独立 Chrome 实例和编造的 API 数据验收资源页的浏览交互。"""

import base64
import errno
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from hashlib import sha256
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from random import sample
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from typing import cast
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from websockets.sync.client import ClientConnection, connect

from aureus.channels import WebChannel
from aureus.common import ManualClock
from aureus.memory import EmojiStore, HistoricalMemory, MemoryIndex, MemorySource
from aureus.web import create_app
from aureus.web.server import SESSION_COOKIE
from tests.web.test_server import START, FakeHeartbeat, Rig, set_password

pytestmark = pytest.mark.browser

STATIC = Path(__file__).resolve().parents[2] / "aureus" / "web" / "static"
STAMP = "2026-11-23T00:00:00Z"
TOTAL = 320
MEMORY_BATCH_TOTAL = 15
REVIEW_ENDPOINT = "/api/resources/learning/reviews"
SCOPE_ENDPOINT = "/api/resources/learning/scope"
ORIGINS_ENDPOINT = "/api/resources/learning/origins"
MEMORY_TRANSFER_ENDPOINT = "/api/resources/memory/transfer"


def _items(path: str, kind: str) -> list[dict[str, object]]:
    labels = {"jargon": "黑话", "expression": "表达", "emoji": "表情", "image_assets": "图片"}
    return [_item(path, kind, labels.get(kind, "记忆"), number) for number in range(TOTAL)]


def _item(path: str, kind: str, label: str, number: int) -> dict[str, object]:
    text = f"合成{label}{number:03}"
    source = {"table": "paragraphs", "source_key": str(number), "instance": "browser-fixture"}
    if path.endswith("/learning"):
        return {
            "entry_key": f"{kind}-{number}",
            "text": text,
            "detail": "合成释义",
            "example": "例句",
            "count": 2,
            "speakers": [],
            "source_refs": [],
            "evidence_ids": [],
            "is_enabled": True,
        }
    if path.endswith("/media"):
        digest = sha256(f"browser-emoji-{number}".encode()).hexdigest()
        return {
            "entry_key": f"asset:{digest}",
            "text": text,
            "description": text,
            "tags": [],
            "source": source,
            "media_kind": kind,
            "digest": digest,
            "is_banned": False,
            "has_file": True,
            "is_registered": True,
            "media_type": "image/gif" if number % 16 == 2 else "image/png",
            "use_count": number,
            "collection_count": 2,
        }
    if path.endswith("/profiles"):
        return {"record": {"name": f"合成人物{number:03}", **source}, "person_id": number}
    if path.endswith("/flow"):
        return {
            "summary": f"合成事件{number:03}",
            "event_type": "profile_created",
            "recorded_at": STAMP,
            "conversations": ["合成会话"],
        }
    if path.endswith("/pictures"):
        archived = kind == "archived" or (not kind and number % 2 == 0)
        return {
            "kind": "archive" if archived else "inbox",
            "id": TOTAL - number,
            "text": f"合成{'图片' if archived else '收件箱'}{number:03}",
            "conversation": "合成会话",
            "timestamp": STAMP,
            "source": source if archived else None,
            "digest": f"{number:064x}" if archived else None,
            "attachment": f"sample-{number}.png",
        }
    if path.endswith("/images"):
        return {
            "id": TOTAL - number,
            "conversation": f"合成收件箱{number:03}",
            "timestamp": STAMP,
            "attachment": f"sample-{number}.png",
        }
    return {
        "entry_id": str(number),
        "source": source,
        "text": text,
        "original_text": "合成原件",
        "is_enabled": True,
        "is_recallable": True,
        "recorded_at": STAMP,
        "evidence": [],
    }


class ResourceServer(ThreadingHTTPServer):
    emoji_uploads: dict[str, dict[str, object]]
    emoji_reviews: dict[str, str]
    removed_memories: set[tuple[str, int]]
    expression_reviews: dict[str, list[dict[str, str]]]
    recall_rating: str | None
    memory_transfer: TestClient | None
    emoji_workbench: TestClient | None
    emoji_writes: list[tuple[str, str, int, dict[str, object]]]


class ResourceFixture(SimpleHTTPRequestHandler):
    @property
    def emoji_uploads(self) -> dict[str, dict[str, object]]:
        return cast(ResourceServer, self.server).emoji_uploads

    @property
    def emoji_reviews(self) -> dict[str, str]:
        return cast(ResourceServer, self.server).emoji_reviews

    @property
    def removed_memories(self) -> set[tuple[str, int]]:
        return cast(ResourceServer, self.server).removed_memories

    @property
    def expression_reviews(self) -> dict[str, list[dict[str, str]]]:
        return cast(ResourceServer, self.server).expression_reviews

    def _workbench_request(self) -> bool:
        server = cast(ResourceServer, self.server)
        client = server.emoji_workbench
        if client is None or not self.path.startswith("/api/webui/emoji/"):
            return False
        response = client.request(
            self.command,
            f"http://{self.headers['Host']}{self.path}",
            headers={
                name: self.headers[name]
                for name in ("Content-Type", "Cookie", "Origin", "Sec-Fetch-Site")
                if name in self.headers
            },
            content=self.rfile.read(int(self.headers.get("Content-Length", "0"))),
        )
        if self.command != "GET":
            server.emoji_writes.append(
                (self.command, self.path, response.status_code, response.json())
            )
        self.send_response(response.status_code)
        for name in ("Content-Type", "Retry-After", "ETag"):
            if name in response.headers:
                self.send_header(name, response.headers[name])
        self.send_header("Content-Length", str(len(response.content)))
        self.end_headers()
        self.wfile.write(response.content)
        return True

    def do_GET(self) -> None:
        if self._workbench_request():
            return
        url = urlsplit(self.path)
        if url.path.startswith("/assets/"):
            self.path = url.path.removeprefix("/assets")
            super().do_GET()
        elif url.path == "/" or url.path.startswith("/learning-workbench/"):
            super().do_GET()
        elif url.path == "/api/webui/emoji/1/thumbnail" and url.query == "original=true":
            gif = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
            self._send("image/gif", gif)
        elif url.path == "/api/status":
            self._send_json({"must_change_password": False, "bot_pronoun": "ta"})
        elif url.path == "/api/organs/vlm/prompt-preview":
            self._send_json(
                {
                    "scenes": [
                        {
                            "id": "image_description",
                            "label": "普通图片描述",
                            "note": "实际请求会附上来信图片；预览不读取或发送图片。",
                            "messages": [
                                {"role": "system", "content": "合成系统提示"},
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "text", "text": "合成图片描述指令\n只返回文字"},
                                        {"type": "image", "label": "〔来信图片〕"},
                                    ],
                                },
                            ],
                        },
                        {
                            "id": "emoji_gif",
                            "label": "GIF QQ 表情识别",
                            "note": "预览不读取或发送图片。",
                            "messages": [
                                {"role": "system", "content": "合成系统提示"},
                                {
                                    "role": "user",
                                    "content": [
                                        {"type": "text", "text": "输入类型：GIF\n返回表情标签"},
                                        {"type": "image", "label": "〔GIF 表情拼图〕"},
                                    ],
                                },
                            ],
                        },
                    ]
                }
            )
        elif url.path == "/api/timeline":
            records = [
                {"id": 41, "content": "没有依据的旧回复"},
                {"id": 42, "content": "可评价的合成回复", "recall_feedback_available": True},
            ]
            self._send_json(
                {
                    "records": [
                        {
                            "time": STAMP,
                            "actor": "me",
                            "event_type": "message",
                            "visibility": "user_only",
                            "metadata": {},
                            **record,
                        }
                        for record in records
                    ],
                    "context": {"boundary_id": None},
                }
            )
        elif url.path == "/api/timeline/42/recall-feedback":
            rating = cast(ResourceServer, self.server).recall_rating
            data = [{"key": "a" * 64, "label": "时间线记录 #40", "rating": rating}]
            self._send("application/json; charset=utf-8", json.dumps(data).encode())
        elif url.path == "/ws":
            self.send_error(404)
        elif url.path.startswith("/api/resources/media/"):
            asset = b'<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"/>'
            self._send("image/svg+xml", asset)
        elif url.path == REVIEW_ENDPOINT:
            entry_key = parse_qs(url.query)["entry_key"][0]
            self._send_json({"items": self.expression_reviews.get(entry_key, [])})
        elif url.path in (SCOPE_ENDPOINT, ORIGINS_ENDPOINT):
            self._send_json(
                {
                    "items": [
                        {"key": "group-10", "label": "同名群 · 群聊 10"},
                        {"key": "group-20", "label": "同名群 · 群聊 20"},
                        {"key": "private-10", "label": "合成私聊 · 私聊 10"},
                    ]
                }
            )
        elif url.path == "/api/resources/memory/inspection":
            self._send_json(
                {
                    "coverage": "原件缺失未检查；零异常不代表全库完整。",
                    "checked": 3,
                    "checks": [
                        {"label": "维护停用", "count": 1, "detail": "不需要重建索引。"},
                        {"label": "已移除", "count": 0, "detail": "仍保留原件。"},
                        {"label": "可见标签不一致", "count": 1, "detail": "本次不重建索引。"},
                    ],
                }
            )
        elif url.path.startswith("/api/resources/"):
            self._send_page(url.path, parse_qs(url.query))
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self._workbench_request():
            return
        if self.path == "/api/login":
            self._send_json({"ok": True})
            return
        if self.path in (MEMORY_TRANSFER_ENDPOINT, MEMORY_TRANSFER_ENDPOINT + "/preview"):
            client = cast(ResourceServer, self.server).memory_transfer
            if client is not None:
                response = client.post(
                    f"http://{self.headers['Host']}{self.path}",
                    content=self.rfile.read(int(self.headers["Content-Length"])),
                    headers={name: self.headers[name] for name in ("Origin", "Content-Type")},
                )
                self._send("application/json", response.content, status=response.status_code)
                return
        if self.path != "/api/resources/emoji":
            self.send_error(404)
            return
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        digest = sha256(data).hexdigest()
        uploads = self.emoji_uploads
        created = digest not in uploads
        description = self.headers.get("X-Emoji-Registration-Description")
        text = unquote(description) if description is not None else ""
        uploads.setdefault(
            digest,
            {
                "text": text,
                "description": text,
                "tags": [],
                "source": None,
                "media_kind": "emoji",
                "digest": digest,
                "is_banned": False,
                "has_file": True,
                "is_registered": description is not None,
                "use_count": 0,
                "collection_count": 0,
            },
        )
        self._send_json({"digest": digest, "created": created})

    def do_PATCH(self) -> None:
        if self._workbench_request():
            return
        if self.path == "/api/timeline/42/recall-feedback":
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if body["evidence_key"] != "a" * 64:
                self.send_error(404)
                return
            cast(ResourceServer, self.server).recall_rating = body["rating"]
            self._send_json({"rating": body["rating"]})
            return
        if self.path == REVIEW_ENDPOINT:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            for key in payload["entry_keys"]:
                self.expression_reviews.setdefault(key, []).insert(
                    0,
                    {
                        "status": payload["status"],
                        "reason": payload["reason"],
                        "recorded_at": STAMP,
                    },
                )
            self._send_json({"changed": len(payload["entry_keys"])})
            return
        if self.path == "/api/resources/memory/batch":
            batch = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            targets = {(item["kind"], item["entry_id"]) for item in batch["targets"]}
            if batch["removed"]:
                self.removed_memories.update(targets)
            else:
                self.removed_memories.difference_update(targets)
            self._send_json({"changed": len(targets)})
            return
        prefix = "/api/resources/emoji/"
        if not self.path.startswith(prefix):
            self.send_error(404)
            return
        if self.path.endswith("/review"):
            digest = self.path.removeprefix(prefix).removesuffix("/review")
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            self.emoji_reviews[digest] = body["verdict"]
            self._send_json({"review": body["verdict"]})
            return
        digest = self.path.removeprefix(prefix)
        item = self.emoji_uploads.get(digest)
        if item is None:
            self.send_error(404)
            return
        item.update(json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0")))))
        if "description" in item:
            item["text"] = item["description"]
        self._send_json({"ok": True})

    def do_DELETE(self) -> None:
        if not self._workbench_request():
            self.send_error(501)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, content_type: str, data: bytes, *, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, data: dict[str, object]) -> None:
        self._send("application/json; charset=utf-8", json.dumps(data).encode())

    def _send_page(self, path: str, params: dict[str, list[str]]) -> None:
        kind = params.get("kind", params.get("availability", [""]))[0]
        query = params.get("q", [""])[0]
        offset = int(params.get("offset", ["0"])[0])
        limit = int(params.get("limit", ["50"])[0])
        results = [item for item in _items(path, kind) if query in str(item)]
        counts = {"paragraphs": len(results)}
        if path.endswith("/learning"):
            origin_groups = {"group-10": range(24), "group-20": range(23, 25)}
            authorized_groups = {"group-10": (25,), "group-20": range(26, 50)}
            for field, groups in (
                ("origin_conversation_key", origin_groups),
                ("authorized_conversation_key", authorized_groups),
            ):
                if scope := params.get(field):
                    keys = {f"{kind}-{index}" for index in groups.get(scope[0], ())}
                    results = [item for item in results if item["entry_key"] in keys]
        if path.endswith("/learning") and kind == "expression":
            for item in results:
                history = self.expression_reviews.get(str(item["entry_key"]), [])
                item["review_status"] = history[0]["status"] if history else "pending"
            if review := params.get("review"):
                results = [item for item in results if item["review_status"] == review[0]]
        if path.endswith("/memory") and query == "合成批量":
            results = self._batch_memories(params)
        if path.endswith("/media") and kind == "emoji":
            uploads = [item for item in self.emoji_uploads.values() if query in str(item)]
            results = uploads + results
            for item in results:
                item["review"] = self.emoji_reviews.get(str(item["digest"]), "unreviewed")
            if review := params.get("review"):
                results = [item for item in results if item["review"] == review[0]]
            all_uploads = list(self.emoji_uploads.values())
            counts = {
                "total": TOTAL + len(all_uploads),
                "registered": TOTAL
                + sum(
                    bool(item["is_registered"] and not item["is_banned"]) for item in all_uploads
                ),
                "unregistered": sum(
                    bool(not item["is_registered"] and not item["is_banned"])
                    for item in all_uploads
                ),
                "banned": sum(bool(item["is_banned"]) for item in all_uploads),
                "removed": 0,
            }
            status = params.get("status", [""])[0]
            if status == "banned":
                results = [item for item in results if item["is_banned"]]
            elif status == "registered":
                results = [
                    item for item in results if item["is_registered"] and not item["is_banned"]
                ]
            elif status == "unregistered":
                results = [
                    item for item in results if not item["is_registered"] and not item["is_banned"]
                ]
            if image_format := params.get("format"):
                results = [
                    item for item in results if item.get("media_type") == f"image/{image_format[0]}"
                ]
            if params.get("sort") == ["most_used"]:
                results.sort(key=lambda item: int(str(item["use_count"])), reverse=True)
        if "before" in params:
            offset = TOTAL - int(params["before"][0]) + 1
        next_offset = offset + limit if offset + limit < len(results) else None
        next_before = None if next_offset is None else results[next_offset - 1].get("id")
        self._send_json(
            {
                "enabled": True,
                "items": results[offset : offset + limit],
                "total": len(results),
                "next_offset": None if path.endswith("/images") else next_offset,
                "next_before": next_before,
                "counts": counts,
                "conversations": ["合成会话"],
                "start": STAMP,
                "end": STAMP,
            }
        )

    def _batch_memories(self, params: dict[str, list[str]]) -> list[dict[str, object]]:
        removed = params.get("removed") == ["true"]
        enabled_only = params.get("recall") == ["enabled"]
        results = []
        for number in range(MEMORY_BATCH_TOTAL):
            kind = "history" if number % 2 else "live"
            entry_id = number // 2 + 1
            enabled = number != MEMORY_BATCH_TOTAL - 1
            if ((kind, entry_id) in self.removed_memories) != removed or (
                enabled_only and not enabled
            ):
                continue
            results.append(
                {
                    **_item("/memory", kind, "批量", number),
                    "kind": kind,
                    "entry_id": entry_id,
                    "is_removed": removed,
                    "is_enabled": enabled,
                    "is_recallable": enabled and not removed,
                }
            )
        return results


class Browser:
    def __init__(self, socket: ClientConnection, origin: str) -> None:
        self.socket = socket
        self.origin = origin
        self.serial = 0

    def command(self, method: str, **params: object) -> dict:
        self.serial += 1
        self.socket.send(json.dumps({"id": self.serial, "method": method, "params": params}))
        while True:
            result = json.loads(self.socket.recv(timeout=15))
            if result.get("id") == self.serial:
                assert "error" not in result, result
                return result["result"]

    def evaluate(self, expression: str) -> object:
        result = self.command(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        assert "exceptionDetails" not in result, result.get("exceptionDetails")
        return result["result"].get("value")

    def open(self, page: str, width: int, height: int, *, warmup: bool = False) -> None:
        self.command("Page.enable")
        self.command("Emulation.setFocusEmulationEnabled", enabled=True)
        self.resize(width, height)
        self.command(
            "Emulation.setEmulatedMedia",
            features=[
                {"name": "prefers-reduced-motion", "value": "reduce"},
            ],
        )
        if not warmup:
            # 既有用例直接进入目标页；启动预热由 test_startup_warmup 单独验收（D206）。
            self.command(
                "Page.addScriptToEvaluateOnNewDocument",
                source="try{localStorage.setItem('aureus-page-prefetch','off')}catch(e){}",
            )
        navigation = self.command("Page.navigate", url=f"{self.origin}/?run={self.serial}#{page}")
        assert "errorText" not in navigation, navigation.get("errorText")

    def resize(self, width: int, height: int) -> None:
        self.command(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )


def _chrome() -> str:
    for executable in ("google-chrome", "chromium", "chrome", "msedge"):
        if path := shutil.which(executable):
            return path
    for env, filename in (
        ("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
        ("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
    ):
        if parent := os.environ.get(env):
            path = Path(parent) / filename
            if path.is_file():
                return str(path)
    pytest.skip("资源页布局验收需要 Chrome、Chromium 或 Edge")


def _debug_socket(profile: Path) -> str:
    port_file = profile / "DevToolsActivePort"
    deadline = monotonic() + 10
    while not port_file.exists():
        assert monotonic() < deadline, "独立浏览器未启动调试端口"
        sleep(0.05)
    port = int(port_file.read_text(encoding="utf-8").splitlines()[0])
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/json/list")
        return next(
            tab["webSocketDebuggerUrl"]
            for tab in json.load(connection.getresponse())
            if tab["type"] == "page"
        )
    finally:
        connection.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with (
        TemporaryDirectory(prefix="aureus-resource-chrome-") as directory,
        _open_browser(Path(directory)) as instance,
    ):
        yield instance


@contextmanager
def _open_browser(
    profile: Path,
    memory_transfer: TestClient | None = None,
    *,
    emoji_workbench: TestClient | None = None,
    emoji_writes: list[tuple[str, str, int, dict[str, object]]] | None = None,
) -> Iterator[Browser]:
    chrome = _chrome()
    server = _resource_server()
    server.emoji_uploads = {}
    server.emoji_reviews = {}
    server.removed_memories = set()
    server.expression_reviews = {}
    server.recall_rating = None
    server.memory_transfer = memory_transfer
    server.emoji_workbench = emoji_workbench
    server.emoji_writes = emoji_writes if emoji_writes is not None else []
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    process = subprocess.Popen(
        [
            chrome,
            "--headless",
            "--disable-background-networking",
            "--disable-component-update",
            "--no-first-run",
            "--no-proxy-server",
            "--remote-debugging-port=0",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            f"--user-data-dir={profile}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with connect(_debug_socket(profile), proxy=None) as socket:
            yield Browser(socket, f"http://127.0.0.1:{server.server_port}")
    finally:
        process.terminate()
        process.wait(timeout=10)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _resource_server() -> ResourceServer:
    handler = partial(ResourceFixture, directory=STATIC)
    for port in sample(range(49152, 65536), 16):
        try:
            return ResourceServer(("127.0.0.1", port), handler)
        except OSError as error:
            if error.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
    raise RuntimeError("无法在允许的动态端口范围内启动浏览器夹具")


@contextmanager
def _open_emoji_workbench_browser(
    tmp_path: Path,
    store: EmojiStore,
    *,
    writes: list[tuple[str, str, int, dict[str, object]]] | None = None,
) -> Iterator[Browser]:
    rig = Rig(tmp_path, resource_emojis=store)
    set_password(rig)
    try:
        with rig.client() as client:
            assert client.get("/api/webui/emoji/list").status_code == 401
            with _open_browser(
                tmp_path / "chrome", emoji_workbench=client, emoji_writes=writes
            ) as browser:
                browser.command(
                    "Network.setCookie",
                    name=SESSION_COOKIE,
                    value=rig.sessions.create(),
                    url=browser.origin,
                    httpOnly=True,
                )
                browser.command(
                    "Page.addScriptToEvaluateOnNewDocument",
                    source="""
                      window.emojiNativeFetch = window.fetch.bind(window);
                      Object.defineProperty(navigator, 'connection', {
                        value: {saveData: true}, configurable: true,
                      });
                    """,
                )
                yield browser
    finally:
        rig.close()


EMOJI_WORKBENCH_FETCH = """(() => {
  const fixtureFetch=window.fetch;
  window.emojiReads=[];
  window.fetch=async (resource,options)=>{
    const url=new URL(resource,location.href);
    if(url.origin!==location.origin || !url.pathname.startsWith('/api/webui/emoji/')) {
      return fixtureFetch(resource,options);
    }
    const response=await window.emojiNativeFetch(resource,options);
    if(url.pathname==='/api/webui/emoji/list') {
      emojiReads.push({query:Object.fromEntries(url.searchParams),
        status:response.status,body:await response.clone().json()});
    }
    return response;
  };
})()"""


HARNESS = """
async (run) => {
  const root = () => document.querySelector('.page.active');
  const visible = node => Boolean(node?.getClientRects().length);
  const nodes = selector => [...(root()?.querySelectorAll(selector) ?? [])].filter(visible);
  const find = selector => nodes(selector)[0];
  const button = label => nodes('button').find(node => node.textContent.trim() === label);
  const text = value => root()?.innerText.includes(value);
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const waitFor = async (predicate, message) => {
    const until = performance.now() + 3500;
    while (performance.now() < until) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw Error(message + '\\n' + (root()?.innerText ?? document.body?.innerText.slice(0, 1000)));
  };
  const click = selector => find(selector).click();
  const press = label => {
    const control = button(label);
    check(control, '未找到可见按钮：' + label);
    control.click();
  };
  const page = () => find('.resource-pagination span')?.textContent.trim();
  return run({root, find, visible, button, text, check, waitFor, click, press, page});
}
"""


def _run(browser: Browser, script: str) -> None:
    browser.evaluate(
        f"({HARNESS})(async ({{root, find, visible, button, text, check, "
        f"waitFor, click, press, page}}) => {{{script}}})"
    )


@pytest.mark.parametrize(
    ("width", "theme"),
    [(1280, "light"), (1440, "light"), (1280, "dark"), (375, "light"), (375, "dark")],
)
def test_model_actions_and_persona_autofill_keep_their_layout_and_theme(
    browser: Browser, width: int, theme: str
) -> None:
    browser.open("models", width, 900)
    _run(
        browser,
        f"""
        await waitFor(
          () => typeof state !== 'undefined' && state.loggedIn && state.page === 'models',
          '模型页尚未就绪');
        document.documentElement.dataset.theme = {json.dumps(theme)};
        const model = normalizeModel({{name:'合成模型', identifier:'fake', provider:'demo'}});
        mdl.cfg = {{providers:[{{name:'demo'}}], models:[model], organs:{{}}}};
        mdl.provider = '';
        document.querySelectorAll('.page').forEach(page =>
          page.classList.toggle('active', page.id === 'page-models'));
        $('md-content').classList.remove('hidden');
        renderModelRows([model]);
        const wrap = document.querySelector('.model-table-wrap');
        const card = document.querySelector('.model-compact');
        const bounds = node => node.getBoundingClientRect();
        if (innerWidth > 820) {{
          const head = wrap.querySelector('th.model-actions');
          const cell = wrap.querySelector('td.model-actions');
          check(getComputedStyle(head).display === 'table-cell', '表头必须是表格单元格');
          check(getComputedStyle(cell).display === 'table-cell', '表体必须是表格单元格');
          check(bounds(head).left === bounds(cell).left &&
            bounds(head).right === bounds(cell).right, '表头和表体未对齐');
          const adjacent = getComputedStyle(head.previousElementSibling);
          check(getComputedStyle(head).backgroundColor === adjacent.backgroundColor,
            '操作栏与相邻表头底色不一致');
          check(Math.abs(bounds(wrap).right - bounds(head).right - 1) < 0.6,
            '操作栏未铺满边框内缘');
          check(bounds(cell.querySelector('.model-action:last-child')).right < bounds(cell).right,
            '操作按钮超出单元格');
        }} else {{
          check(!visible(wrap) && visible(card), '移动端应显示模型卡片');
          check(bounds(card.querySelector('.model-action:last-child')).right < bounds(card).right,
            '移动端操作按钮超出卡片');
        }}
        check(document.documentElement.scrollWidth === innerWidth, '模型页有横向溢出');
        const action = (innerWidth > 820 ? wrap : card).querySelector('.model-action');
        check(getComputedStyle(action).boxShadow.includes('0px 2px 0px'), '操作按钮缺少底边');
        check(action.getAttribute('aria-label') === '测速模型 合成模型', '操作按钮可访问名称改变');
        await showPage('persona');
        const control = $('ps-user-name');
        control.value = '合成称呼';
        check(visible(control) && control.autocomplete === 'off',
          '称呼输入不可见或缺少自动填充属性');
        check(document.documentElement.scrollWidth === innerWidth, '设定页有横向溢出');
        """,
    )
    expected = browser.evaluate(
        "({surface:getComputedStyle($('ps-user-name')).backgroundColor,"
        "text:getComputedStyle($('ps-user-name')).color})"
    )
    browser.command("DOM.enable")
    browser.command("CSS.enable")
    root = browser.command("DOM.getDocument")["root"]["nodeId"]
    control = browser.command("DOM.querySelector", nodeId=root, selector="#ps-user-name")["nodeId"]
    browser.command("CSS.forcePseudoState", nodeId=control, forcedPseudoClasses=["autofill"])
    _run(
        browser,
        f"""
        const control = $('ps-user-name');
        const expected = {json.dumps(expected)};
        check(control.matches(':autofill'), 'CDP 未启用自动填充伪状态');
        for (const focus of [false, true]) {{
          if (focus) control.focus();
          const style = getComputedStyle(control);
          check(style.boxShadow.includes(`${{expected.surface}} 0px 0px 0px 1000px inset`),
            `自动填充底色未匹配主题 ${{style.boxShadow}}`);
          check(style.webkitTextFillColor === expected.text && control.value === '合成称呼',
            '自动填充文字色或输入值异常');
          if (focus) check(style.boxShadow.includes('0px 0px 0px 3px'), '自动填充覆盖焦点标记');
        }}
        """,
    )


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_button_depth_keeps_focus_and_respects_disabled_and_motion(
    browser: Browser, motion: str
) -> None:
    browser.open("models", 1280, 900)
    _run(
        browser,
        """
        await waitFor(
          () => typeof state !== 'undefined' && state.loggedIn && state.page === 'models',
          '模型页尚未就绪');
        const fixture = document.createElement('div');
        fixture.id = 'button-fixture';
        for (const [variant, attributes] of [
          ['primary', {}], ['small', {}], ['danger', {}], ['ghost', {}],
          ['', {disabled:true}], ['', {'aria-disabled':'true'}], ['small', {role:'tab'}],
        ]) {
          const props = {class:`btn ${variant}`, type:'button', ...attributes};
          fixture.append(el('button', props, '合成按钮'));
        }
        $('page-models').prepend(fixture);
        const buttons = [...fixture.children];
        for (const button of buttons.slice(0,-1)) {
          const style = getComputedStyle(button);
          check(style.boxShadow.includes('0px 2px 0px') && style.boxShadow.includes('0px 1px 0px'),
            `按钮缺少底边或顶部内高光：${button.className} ${style.boxShadow}`);
        }
        check(getComputedStyle(buttons[3]).boxShadow.startsWith('rgba(0, 0, 0, 0)'),
          '幽灵按钮底边不透明');
        check(getComputedStyle(buttons.at(-1)).boxShadow === 'none', '页签误加立体底边');
        fixture.style.setProperty('--dur-fast', '0ms');
        fixture.style.setProperty('--dur', '0ms');
        """,
    )
    browser.command(
        "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": motion}]
    )
    browser.command("DOM.enable")
    browser.command("CSS.enable")
    root = browser.command("DOM.getDocument")["root"]["nodeId"]
    buttons = browser.command("DOM.querySelectorAll", nodeId=root, selector="#button-fixture .btn")[
        "nodeIds"
    ]
    for button in buttons[:6]:
        browser.command("CSS.forcePseudoState", nodeId=button, forcedPseudoClasses=["hover"])
    _run(
        browser,
        """
        const buttons = [...$('button-fixture').children];
        const canRaise = matchMedia(
          '(hover:hover) and (prefers-reduced-motion:no-preference)').matches;
        for (const [index, button] of buttons.slice(0,-1).entries()) {
          const transform = getComputedStyle(button).transform;
          check(transform === (canRaise && index < 4 ? 'matrix(1, 0, 0, 1, 0, -1)' : 'none'),
            `悬停位移错误 ${index} ${transform}`);
        }
        """,
    )
    for button in buttons[:6]:
        browser.command(
            "CSS.forcePseudoState", nodeId=button, forcedPseudoClasses=["hover", "active"]
        )
    _run(
        browser,
        """
        const buttons = [...$('button-fixture').children];
        const moves = matchMedia('(prefers-reduced-motion:no-preference)').matches;
        for (const [index, button] of buttons.slice(0,-1).entries()) {
          const style = getComputedStyle(button);
          const enabled = index < 4;
          check(style.transform === (moves && enabled ? 'matrix(1, 0, 0, 1, 0, 1)' : 'none'),
            `按下位移错误 ${index} ${style.transform}`);
          check(style.boxShadow.includes('0px 2px 3px') === enabled,
            `按下内阴影错误 ${index} ${style.boxShadow}`);
        }
        """,
    )
    browser.command(
        "CSS.forcePseudoState", nodeId=buttons[0], forcedPseudoClasses=["focus", "focus-visible"]
    )
    _run(
        browser,
        """
        const style = getComputedStyle($('button-fixture').firstElementChild);
        check(style.outlineStyle === 'solid' && style.outlineWidth === '2px', '键盘焦点轮廓消失');
        """,
    )


def test_inbox_components_render_in_order_and_treat_poke_hints_as_text(browser: Browser) -> None:
    browser.open("timeline", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => typeof renderInboxMessage === 'function', '收件箱脚本未就绪');
      const group = {account_id:'9000', kind:'group', recipient_id:'8000'};
      const bubble = message => renderInboxMessage(message).querySelector('.msg-line .bubble');
      const mixed = bubble({conversation:group, sender_id:'2200', direction:'incoming',
        content:'兼容正文不可重复展示', components:[
          {kind:'text', text:'起始 '}, {kind:'at', target_account_id:'9000'},
          {kind:'reply', target_message_id:'-10', target_account_id:'2300'},
          {kind:'at', all_members:true}, {kind:'text', text:' 末尾'},
        ]});
      check([...mixed.children].map(part => part.textContent).join('|') ===
        '起始 |@QQ 9000|引用消息 -10 · 原发件人：QQ 2300|@全体成员| 末尾', '按真实组件顺序显示');
      const hint = '<img src="https://invalid.example/track">';
      const notice = bubble({conversation:group, sender_id:'2200', event_type:'poke_notice',
        components:[{kind:'poke', target_account_id:'2300', action:hint, suffix:'一下'}]});
      check(notice.textContent === `群戳：QQ 2200 → QQ 2300 · ${hint} 一下`, '群戳两方及提示');
      check(!notice.querySelector('img,a'), '提示不能加载远程图片或变成链接');
      const direct = bubble({conversation:{...group,kind:'private'}, sender_id:'9000',
        event_type:'poke_notice', components:[{kind:'poke', target_account_id:'2100'}]});
      check(direct.textContent === '私聊戳：QQ 9000 → QQ 2100', '缺提示时不补写');
      const legacy = bubble({content:'旧正文', quoted_message_id:'11', mentioned:true});
      check(legacy.textContent.includes('原发件人：未知') && legacy.textContent.includes('@未知'),
        '旧记录不猜参与者');
    """,
    )


def test_narrow_typing_bubbles_follow_only_the_open_conversation(browser: Browser) -> None:
    browser.open("inbox", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => typeof followConversationTyping === 'function' && state.loggedIn,
        '网页未就绪');
      closeSocket();
      const key = {platform:'qq', account_id:'bot', kind:'group', recipient_id:'A'};
      const first = {key, name:'同名群'};
      const second = {key:{...key,recipient_id:'B'}, name:'同名群'};
      const requests = [];
      window.api = async (path, method, body, headers, signal) => {
        if (path.includes('/typing')) {
          return new Promise(resolve => requests.push({path, signal, resolve}));
        }
        if (path.includes('/operations')) return {ok:true,data:{enabled:true}};
        return {ok:true,data:[]};
      };
      await showPage('chat');
      inbox.view = 'qq';
      inbox.conversations = [first, second];
      const wrappedApi = window.api;
      window.api = (path, ...args) => {
        if (path === '/api/inbox/conversations') return Promise.resolve({ok:true,data:{
          enabled:true, conversations:[first, second],
        }});
        if (path.startsWith('/api/inbox/messages?')) {
          return Promise.resolve({ok:true,data:{messages:[]}});
        }
        return wrappedApi(path, ...args);
      };
      await showPage('inbox');
      const latest = () => requests.at(-1);
      const respond = (request, typing) => request.resolve({ok:true,data:{typing}});
      const bubble = id => document.querySelector(id === 'chat'
        ? '#chat-typing .typing-status' : '#inbox-messages .inbox-typing .bubble');
      await waitFor(() => latest()?.path.includes('recipient_id=A'), '无 WS 时桌面仍请求认证接口');
      const stale = latest();
      const conversations = document.querySelectorAll('#inbox-conversations button');
      conversations[1].click();
      await waitFor(() => latest()?.path.includes('recipient_id=B'), '后续请求只取 B');
      check(stale.signal.aborted, '离开 A 立即取消旧请求');
      respond(stale, true);
      respond(latest(), false);
      await new Promise(resolve => setTimeout(resolve, 50));
      check(!bubble('inbox'), '迟到的 A 不得让 B 显示气泡');
      const count = requests.length;
      await waitFor(() => requests.length > count, 'B 继续按需轮询');
      respond(latest(), true);
      await waitFor(() => bubble('inbox')?.textContent === '输入中', 'B 显示真实输入');
      check(bubble('inbox').getBoundingClientRect().left > 195, '窄屏贴平台机器人右侧');
      check(getComputedStyle(bubble('inbox').lastChild).display === 'none',
        '减少动效时只留静态文字');
      check(!document.querySelector('#inbox-send') && visible(find('#inbox-activity')),
        '平台只读，不恢复人工发送入口，也不挤掉 Bot 活动面板');
      await showPage('chat');
      check(!bubble('inbox') && !bubble('chat'), '切页立即清除桌面，不显示跨会话输入');
      window.WebSocket = class {
        static OPEN = 1;
        readyState = 1;
        close() {}
      };
      openSocket();
      const connection = socket;
      connection.onopen();
      await waitFor(() => latest()?.path === '/api/chat/typing', '连上后查询当前私聊');
      respond(latest(), true);
      await waitFor(() => bubble('chat')?.textContent === '输入中', '网页私聊显示气泡');
      check(bubble('chat').getBoundingClientRect().left < 50, '网页气泡贴 bot 左侧');
      check(!document.querySelector('#chat-log .typing-status'), '不计入聊天消息');
      connection.onclose();
      check(!bubble('chat'), '断开立刻清除网页输入');
      openSocket();
      socket.onopen();
      await waitFor(() => latest()?.path === '/api/chat/typing', '重连重新查询');
      respond(latest(), false);
      closeSocket();
      check(!bubble('chat'), '重连不能恢复旧结果');
    """,
    )


def test_narrow_inbox_captions_are_independent_and_ignore_stale_requests(browser: Browser) -> None:
    browser.open("inbox", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => typeof renderInboxImage === 'function' && state.loggedIn, '页面未就绪');
      const key = {platform:'qq',account_id:'bot',kind:'group',recipient_id:'A'};
      const requests = [];
      window.api = (path, method, body, headers, signal) => {
        if (path.includes('view=description')) {
          return new Promise(resolve => requests.push({path, resolve, signal}));
        }
        return Promise.resolve({ok:true,data:{messages:[],enabled:false}});
      };
      inbox.view = 'qq';
      inbox.enabled = true;
      inbox.conversations = [{key,name:'甲'}, {key:{...key,recipient_id:'B'},name:'乙'}];
      await renderInboxView();
      const message = {source:'inbox',id:20,conversation:key};
      const list = document.querySelector('#inbox-messages');
      const images = [renderInboxImage(message, 0), renderInboxImage(message, 1)];
      list.append(...images);
      const first = images[0].querySelector('button[aria-label="查看图片 1描述"]');
      const second = images[1].querySelector('button[aria-label="查看图片 2描述"]');
      first.click();
      second.click();
      check(requests[0].path.includes('/images/0?') && requests[1].path.includes('/images/1?'),
        '位置独立');
      first.click();
      check(requests[0].signal.aborted && first.textContent === '查看描述', '第一张可独立返回');
      requests[0].resolve({ok:true,data:{description:'过期图注',source:'vlm'}});
      requests[1].resolve({ok:true,data:{description:'第二张描述',source:'vlm'}});
      await waitFor(() => images[1].textContent.includes('第二张描述'), '第二张显示真实来源');
      check(images[1].textContent.includes('视觉模型') && !list.textContent.includes('过期图注'),
        '不串附件');
      first.click();
      requests[2].resolve({ok:true,data:{description:null,source:null,reason:'missing',vlm_available:false}});
      const description = images[0].querySelector(':scope > p.muted:not(.hidden)');
      await waitFor(() => description?.textContent.includes('未取得说明'), '缺图注如实显示');
      check(description.textContent.split('\n').join('|') ===
        '这张图片未取得说明。|当前看图器官：不可用。不会对旧图自动识别。',
        '只展示当前器官状态，不把它归为历史缺图注的原因');
      first.click();
      check(!images[0].firstElementChild.classList.contains('hidden'), '缺图注仍能返回原图');
      second.click();
      second.click();
      await selectInboxConversation(inbox.conversations[1]);
      requests[3].resolve({ok:true,data:{description:'旧会话图注',source:'vlm'}});
      await new Promise(resolve => setTimeout(resolve, 50));
      check(!list.textContent.includes('旧会话图注')
        && !images[1].textContent.includes('旧会话图注'),
        '切会话丢弃迟到结果，不写回旧图节点');
      check(root().scrollWidth <= root().clientWidth, '窄屏没有横向溢出');
    """,
    )


def test_inbox_activity_panel_shows_latest_round_and_stops_after_leaving(browser: Browser) -> None:
    browser.open("inbox", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => typeof renderInboxActivity === 'function' && state.loggedIn,
        '活动面板脚本未就绪');
      pagePrefetchEnabled = false;
      const group = {platform:'qq',account_id:'1',kind:'group',recipient_id:'2'};
      const other = {platform:'qq',account_id:'1',kind:'group',recipient_id:'4'};
      const conversation = {key:group,name:'合成群'};
      const otherConversation = {key:other,name:'另一群'};
      const stamp = '2026-11-23T00:00:00Z';
      const records = {
        [JSON.stringify(group)]: [
          {id:10,time:stamp,actor:'user',actor_id:'3',event_type:'message',
            content:'合成来信',visibility:'group',metadata:{sender_name:'合成好友'}},
          {id:11,time:stamp,actor:'me',event_type:'judgment',round_id:10,
            content:'判断了刚收到的消息里的情绪。',visibility:'private',
            metadata:{in_reply_to:[10]}},
          {id:12,time:stamp,actor:'me',event_type:'reply_reference',round_id:10,
            content:'建议回复：打个招呼',visibility:'group',
            metadata:{in_reply_to:[10],actions:[{action:'reply',status:'completed',
              reason:'对方在打招呼',reference:'回复参考：你好'}]}},
          {id:13,time:stamp,actor:'me',event_type:'reply_delivered',round_id:10,
            content:'你好呀',visibility:'group',metadata:{reply_id:9,segment:1}},
        ],
        [JSON.stringify(other)]: [
          {id:20,time:stamp,actor:'user',actor_id:'5',event_type:'message',
            content:'另一群的来信',visibility:'group',metadata:{sender_name:'另一人'}},
        ],
      };
      const timelineRequests = [];
      window.api = async path => {
        if (path.startsWith('/api/timeline?')) {
          timelineRequests.push(path);
          const query = new URLSearchParams(path.split('?')[1]);
          const key = JSON.parse(query.get('conversation'));
          const rows = records[JSON.stringify(key)] || [];
          const since = Number(query.get('since_id'));
          return {ok:true,data:{records:rows.filter(row => row.id > since),
            since_id:rows.at(-1)?.id ?? since, has_more:false}};
        }
        return {ok:true,data:{messages:[],next_before_id:null}};
      };
      await showPage('inbox', () => {});
      inbox.view = 'qq';
      inbox.enabled = true;
      inbox.conversations = [conversation, otherConversation];
      await renderInboxView();
      const pageNode = document.querySelector('#page-inbox');
      check(pageNode.scrollWidth <= pageNode.clientWidth, '窄屏不得横向溢出');
      check(!document.querySelector('#inbox-operations')
        && !document.querySelector('#inbox-send-text')
        && !document.querySelector('#inbox-file'), '人工输入区已移除');
      const panel = document.querySelector('#inbox-activity');
      await waitFor(() => panel.textContent.includes('回复参考：你好'), '活动面板显示回复参考');
      const steps = [...panel.querySelectorAll('.inbox-activity-step')];
      check(steps.map(node => node.querySelector('.inbox-activity-step-name').textContent).join('|')
        === '收到消息|判断|规划|回复建议|投递', '按现行调用详情合同显示五步');
      check(panel.textContent.includes('轮次 #10') && steps[0].textContent.includes('合成好友')
        && steps[1].textContent.includes('判断了刚收到的消息')
        && steps[2].textContent.includes('选择回复')
        && steps[2].textContent.includes('对方在打招呼')
        && steps[3].textContent.includes('回复参考：你好')
        && steps[4].querySelector('.inbox-activity-step-body').textContent === '已送达'
        && !panel.textContent.includes('你好呀'), '各步保留证据，投递状态不重复正文');
      check(panel.querySelectorAll('button').length === 0, '面板只读');
      check(timelineRequests[0].includes('conversation='), '请求带会话过滤');
      await selectInboxConversation(otherConversation);
      await waitFor(() => panel.textContent.includes('另一群的来信'), '切换会话后显示新会话');
      check(!panel.textContent.includes('合成来信') && !panel.textContent.includes('回复参考：你好')
        && !panel.textContent.includes('已送达'),
        '切换会话清空旧内容');
      const before = timelineRequests.length;
      PAGES.inbox.leave();
      await new Promise(resolve => setTimeout(resolve, 1700));
      check(timelineRequests.length === before,
        '离开页面后停止轮询：' + JSON.stringify(timelineRequests.slice(before)));
    """,
    )


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_page_entrance_keeps_current_and_disabled_button_styles(
    browser: Browser, motion: str
) -> None:
    browser.open("chat", 1280, 900)
    browser.command(
        "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": motion}]
    )
    _run(
        browser,
        r"""
      await waitFor(() => typeof state !== 'undefined' && state.loggedIn && state.page === 'chat'
        && visible(find('#chat-text')),
        '私聊页就绪');
      const nav = name => document.querySelector(`[data-page="${name}"]`);
      const requests = [];
      api = path => new Promise(resolve => requests.push({path, resolve}));
      const original = Element.prototype.animate;
      const entrances = [];
      const staged = [];
      Element.prototype.animate = function(frames, timing) {
        if (this.matches('section.page')) {
          const key = this.id.slice(5);
          check(nav(key).getAttribute('aria-current') === 'page', '首帧前同步当前页');
          if (key === 'memory') check(
            find('[data-memory-tab="images"]').getAttribute('aria-disabled') === 'true',
            '书签对应的页内标签先选中');
          entrances.push(key);
        }
        const animation = original.call(this, frames, timing);
        if (this.closest('#page-config') && !this.matches('section.page')) {
          animation.pause();
          animation.currentTime = 0;
          staged.push(this);
        }
        return animation;
      };
      try {
        const older = showPage('images');
        const current = find('[data-memory-tab="images"]');
        const other = find('[data-memory-tab="query"]');
        check(current.getAttribute('aria-disabled') === 'true' &&
          other.getAttribute('aria-disabled') === 'false',
          '只锁当前页内标签');
        current.focus();
        const requestCount = requests.length;
        current.click();
        nav('memory').click();
        check(requests.length === requestCount && document.activeElement === current,
          '当前按钮不可再次加载但仍可聚焦');

        nav('config').click();
        const newer = pageNavigation.loading;
        const saves = ['#cf-save', '#cf-reset', '#cf-restore-all'].map(find);
        check(saves.every(control => control.disabled), '设置不可用的按钮保持原生禁用');
        const disabledStyle = control => [
          getComputedStyle(control).opacity, getComputedStyle(control).translate,
          getComputedStyle(control).boxShadow];
        const still = JSON.stringify(saves.map(disabledStyle));
        if (!reducedMotion.matches) await waitFor(() => staged.length, '设置内容开始入场');
        check(JSON.stringify(saves.map(disabledStyle)) === still,
          '入场动画不覆盖禁用按钮位移、透明度或基座');
        nav('config').focus();
        requests.find(request => request.path === '/api/config').resolve({ok:false, status:0});
        await newer;
        for (const request of requests) request.resolve({ok:false, status:0});
        await older;
        check(root().id === 'page-config' &&
          nav('config').getAttribute('aria-current') === 'page' &&
          document.activeElement === nav('config'), '迟到的响应不恢复旧页或焦点');
        check(JSON.stringify(entrances) ===
          JSON.stringify(reducedMotion.matches ? [] : ['memory','config']),
          '保留减少动态偏好');
      } finally { Element.prototype.animate = original; }
    """,
    )


@pytest.mark.parametrize(("width", "height"), [(1280, 900), (390, 740)])
def test_learning_pagination_and_category_switch(browser: Browser, width: int, height: int) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      const selectors = {
        expression: 'input[placeholder="搜索情境、风格或上下文..."]',
        jargon: 'input[placeholder="搜索黑话内容..."]',
      };
      const pager = () => find('[aria-label="数据分页"]');
      const page = () => pager()?.querySelector('[aria-current="page"]')?.textContent;
      const pageButton = label => pager()?.querySelector(`button[aria-label="${label}"]`);
      const contains = label => root().getElementById('root').innerText.includes(label);
      const requests = (domain, search, page) => fixture.listReads.filter(row =>
        row.domain === domain && row.search === search && row.page === page).length;
      const activate = async label => {
        const tab = await wait(() => nodes('[role=tab]').find(item =>
          item.textContent.trim() === label), `缺少${label}页签`);
        tab.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
        await wait(() => nodes('[role=tab][aria-selected=true]').some(item =>
          item.textContent.trim() === label), `${label}页签未激活`);
      };
      const chooseSort = async (label, choice) => {
        const trigger = find(`[aria-label="${label}"]`);
        trigger.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
        (await wait(() => nodes('[role=option]').find(item => item.textContent.trim() === choice),
          choice)).click();
      };
      check(nodes('[role=tab]').map(item => item.textContent.trim()).join('|') ===
        '表达方式|黑话|表情包', '学习只有三个上层分类，聚类不是独立页签');
      await wait(() => contains('默认-表达-第1页'), '初始表达列表');
      check(pageButton('上一页').disabled, '表达首页没有上一页');
      await chooseSort('表达方式排序', '最早活跃');
      await wait(() => contains('默认-表达-第1页-time_asc'), '非默认排序结果');
      input(find(selectors.expression), '表达过滤');
      check(requests('expression', '表达过滤', 1) === 0, '输入当下不发搜索请求');
      await wait(() => contains('表达过滤-表达-第1页-time_asc'), '防抖后应用表达查询和排序');
      check(!contains('默认-表达-第1页'), '搜索不混入未筛选结果');
      pageButton('第 2 页').click();
      await wait(() => page() === '2' && contains('表达过滤-表达-第2页-time_asc'),
        '表达搜索第二页');
      check(!contains('表达过滤-表达-第1页') && pageButton('下一页').disabled,
        '末页替换而非追加且禁止继续翻页');
      await more('聚类');
      const clusterSearch = await wait(() => find('input[placeholder="搜索表达簇"]'), '聚类子页');
      check(clusterSearch.closest('[role=tabpanel][data-state=active]')?.id.includes('expression'),
        '聚类仍属于表达分类');
      (await wait(() => button('返回表达'), '聚类返回表达列表')).click();
      await wait(() => page() === '2' && contains('表达过滤-表达-第2页-time_asc'),
        '子页返回保留结果');
      const beforeExpression = requests('expression', '表达过滤', 2);
      input(find(selectors.expression), '尚未防抖的表达草稿');
      await activate('黑话');
      await wait(() => contains('默认-黑话-第1页'), '初始黑话首页');
      check(find(selectors.jargon).value === '' && pageButton('上一页').disabled &&
        !pageButton('下一页').disabled, '黑话首页分页和查询独立');
      const footer = pageButton('下一页').getBoundingClientRect();
      check(footer.bottom <= innerHeight && footer.right <= innerWidth, '分页按钮在可视区');
      await chooseSort('黑话排序', '最早创建');
      input(find(selectors.jargon), '黑话过滤');
      await wait(() => contains('黑话过滤-黑话-第1页-created_asc'), '应用黑话查询和排序');
      pageButton('下一页').click();
      await wait(() => contains('黑话过滤-黑话-第2页-created_asc') && page() === '2',
        '黑话查询可分页');
      check(!contains('黑话过滤-黑话-第1页') && !button('返回表达'), '黑话只显示当前页');
      const beforeJargon = requests('jargon', '黑话过滤', 2);
      await activate('表达方式');
      await wait(() => contains('表达过滤-表达-第2页-time_asc') && page() === '2',
        '切回表达保留搜索、排序和页码');
      check(find(selectors.expression).value === '表达过滤' &&
        !fixture.listReads.some(row => row.search === '尚未防抖的表达草稿'),
        '表达仅恢复已应用的查询，不发未生效的搜索请求');
      await activate('黑话');
      await wait(() => contains('黑话过滤-黑话-第2页-created_asc') && page() === '2',
        '切回黑话保留搜索、排序和页码');
      check(find(selectors.jargon).value === '黑话过滤', '黑话搜索不被表达查询覆盖');
      check(requests('expression', '表达过滤', 2) === beforeExpression &&
        requests('jargon', '黑话过滤', 2) === beforeJargon, '返回用缓存，不强制重查当前页');
      pageButton('上一页').click();
      await wait(() => contains('黑话过滤-黑话-第1页-created_asc') && page() === '1',
        '黑话上翻保留筛选');
      input(find(selectors.jargon), '无匹配内容');
      await wait(() => pager()?.textContent.includes('0 条 · 第 0/0 页'), '空列表没有可翻的页');
      check(pageButton('上一页').disabled && pageButton('下一页').disabled, '空列表禁用翻页');
      input(find(selectors.jargon), '');
      await wait(() => contains('默认-黑话-第1页-created_asc') && page() === '1',
        '清空搜索回到排序后的首页');
    """,
        """(() => {
      const original = window.fetch;
      fixture.listReads = [];
      window.fetch = (resource, options) => {
        const url = new URL(resource, location.href);
        const domain = {'/api/webui/expression/list':'expression',
          '/api/webui/jargon/list':'jargon'}[url.pathname];
        if (!domain) return original(resource, options);
        const page = Number(url.searchParams.get('page'));
        const pageSize = Number(url.searchParams.get('page_size'));
        const search = url.searchParams.get('search') || '';
        const sort = url.searchParams.get('sort_by');
        fixture.listReads.push({domain, page, search});
        const category = domain === 'jargon' ? '黑话' : '表达';
        const label = `${search || '默认'}-${category}-第${page}页-${sort}`;
        const row = domain === 'jargon'
          ? { id:page, content:label, meaning:'合成释义', count:1, is_jargon:true,
              is_complete:true, is_global:false, created_by:'ai', session_ids:[], chat_names:[],
              created_timestamp:1, updated_timestamp:1 }
          : { id:page, situation:`合成情境 ${page}`, style:label, last_active_time:1,
              chat_id:'synthetic', create_date:1, checked:false, modified_by:null };
        const empty = search === '无匹配内容';
        return Promise.resolve(Response.json({success:true, page, page_size:pageSize,
          total:empty ? 0 : pageSize * 2, data:empty ? [] : [row]}));
      };
    })()""",
        width=width,
        height=height,
    )


LEARNING_SOURCE_RESPONSES = """(() => {
  const native = window.fetch;
  const sources = [
    ['group-10', '同名群', '10', true], ['group-20', '同名群', '20', true],
    ['private-10', '空来源', '10', false],
  ].map(([id, name, target, group]) => ({chat_id:id, session_id:id, chat_name:name,
    target_id:target, is_group:group, platform:'qq'}));
  const control = fixture.sourceTest = {sources, calls:[], catalogs:[], holdCatalog:false,
    holdSource:null, failSearch:null, resolveList:null};
  const catalog = data => Response.json({success:true, data});
  window.fetch = async (input, options={}) => {
    const url = new URL(input, location.href);
    const [, api, prefix, kind, action] = url.pathname.split('/');
    control.calls.push({path:url.pathname, method:options.method || 'GET',
      params:Object.fromEntries(url.searchParams)});
    if (api !== 'api' || prefix !== 'webui' || !['expression','jargon'].includes(kind) ||
        !['list','chats'].includes(action)) return native(input, options);
    if (action === 'chats') {
      if (kind === 'jargon' && control.holdCatalog) {
        return new Promise(resolve => control.catalogs.push({signal:options.signal,
          succeed:choices => resolve(catalog(choices)),
          fail:() => resolve(Response.json({detail:'合成来源读取失败'}, {status:503})),
        }));
      }
      return catalog(sources);
    }
    const query = url.searchParams;
    const page = Number(query.get('page'));
    const pageSize = Number(query.get('page_size'));
    const search = query.get('search') || '';
    const source = query.get(kind === 'jargon' ? 'session_id' : 'chat_id') || 'all';
    if (search && search === control.failSearch) {
      return Response.json({detail:'合成黑话列表不可用'}, {status:503});
    }
    const name = kind === 'jargon' ? '黑话' : '表达';
    const label = `${name}/${source}/${page}`;
    const row = kind === 'jargon'
      ? {id:page, content:label, meaning:'合成释义', session_id:source, session_ids:[source],
         is_complete:true, is_jargon:true, count:1, created_by:'ai', chat_names:[]}
      : {id:page, situation:'合成情境', style:label, chat_id:source, last_active_time:1};
    const total = source === 'private-10' ? 0 : source === 'all' ? pageSize * 3 : 1;
    const listing = () => Response.json({success:true, total, page, page_size:pageSize,
      data:total ? [row] : []});
    if (source === control.holdSource) {
      return new Promise(resolve => { control.resolveList = () => resolve(listing()); });
    }
    return listing();
  };
})()"""


def test_learning_conversation_filter_replaces_pages_and_ignores_stale_responses(
    browser: Browser,
) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      const control = fixture.sourceTest;
      const scope = () => find('[aria-label="黑话来源"]');
      const text = label => root().getElementById('root').innerText.includes(label);
      const pager = () => find('[aria-label="数据分页"]');
      const next = () => pager()?.querySelector('[aria-label="下一页"]');
      await contractTab('黑话');
      await wait(() => text('黑话/all/1') && scope()?.textContent.includes('全部来源'), '默认全部');
      check(scope().title === '仅筛选维护列表，不改变召回范围', '来源不是召回授权');
      check(document.documentElement.scrollWidth <= innerWidth && innerWidth === 390,
        '窄屏无横向溢出');
      next().click();
      await wait(() => text('黑话/all/2') && !text('黑话/all/1'), '全局列表第二页');
      await contractSelectOption('黑话来源', '同名群 · 群号 10');
      await wait(() => text('黑话/group-10/1') && next().disabled, '来源筛选重新分页');
      control.holdSource = 'group-20';
      await contractSelectOption('黑话来源', '同名群 · 群号 20');
      await wait(() => control.resolveList, '已发出第二个同名群的列表读取');
      check(!find('[aria-label="删除黑话"]'), '查询新来源时不能操作上一来源的卡片');
      await contractSelectOption('黑话来源', '空来源 · 用户 10');
      await wait(() => pager()?.textContent.includes('第 0/0 页'), '新来源为空');
      control.holdSource = null;
      control.resolveList();
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      check(!text('黑话/group-20/1') && pager().textContent.includes('第 0/0 页') &&
        scope().textContent.includes('空来源'), '已返回的旧页不能覆盖当前来源');
      await contractSelectOption('黑话来源', '同名群 · 群号 20');
      await wait(() => text('黑话/group-20/1'), '另一个同名群可独立筛选');
      await contractSelectOption('黑话来源', '全部来源');
      await wait(() => text('黑话/all/1') && !text('黑话/group-20/1'), '清空返回全局首页');
      await contractTab('表达方式');
      await wait(() => text('表达/all/1'), '表达的默认选择独立');
      await contractSelectOption('表达来源', '同名群 · 群号 20');
      await wait(() => text('表达/group-20/1') && !text('表达/all/1'), '表达实际按同源筛选');
      check(control.calls.some(({path, params}) => path.endsWith('/expression/list') &&
        params.chat_id === 'group-20' && params.page === '1'), '表达使用只读来源参数');
      check(control.calls.some(({path, params}) => path.endsWith('/jargon/list') &&
        params.session_id === 'group-20' && params.page === '1'), '黑话使用只读来源参数');
      check(control.calls.every(({path, method, params}) => method === 'GET' &&
        !path.startsWith('/api/resources/learning/scope') &&
        !('authorized_conversation_key' in params) && !('origin_conversation_key' in params)),
        '来源筛选从不设置旧会话授权');
    """,
        LEARNING_SOURCE_RESPONSES,
    )


@pytest.mark.parametrize("outcome", ["failure", "stale"])
def test_learning_scope_reload_disables_unconfirmed_choices(browser: Browser, outcome: str) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      const control = fixture.sourceTest;
      const scope = () => find('[aria-label="黑话来源"]');
      const text = label => root().getElementById('root').innerText.includes(label);
      await contractTab('黑话');
      await wait(() => text('黑话/all/1'), '首次读到全局黑话');
      if (OUTCOME === 'failure') {
        find('[aria-label="选择黑话：黑话/all/1"]').click();
        await wait(() => button('标记为黑话') && button('批量删除'), '选中后可批量维护');
        const term = '合成失败关键词';
        control.failSearch = term;
        input(find('input[placeholder="搜索黑话内容..."]'), term);
        await wait(() => text('合成黑话列表不可用'), '现行列表失败有具体错误');
        check(!find('[aria-label="删除黑话"]') && !button('标记为黑话') &&
          !button('批量删除'), '列表失败后旧卡片和批量写入不可操作');
        control.failSearch = null;
        button('重试').click();
        await wait(() => text('黑话/all/1'), '同一查询重试成功');
        check(control.calls.filter(({path, params}) => path.endsWith('/jargon/list') &&
          params.search === term && params.page === '1').length === 2, '重试不重置查询');
      }
      await contractSelectOption('黑话来源', '同名群 · 群号 20');
      await wait(() => text('黑话/group-20/1'), '首次来源筛选');
      control.holdCatalog = true;
      const callStart = control.calls.length;
      await contractTab('表达方式');
      await contractTab('黑话');
      await wait(() => control.catalogs.length === 2 && scope()?.disabled, '来源重新核实');
      check(!text('黑话/group-20/1') && !find('[aria-label="删除黑话"]'), '旧来源记录不可操作');
      if (OUTCOME === 'failure') {
        control.catalogs.forEach(request => request.fail());
        await wait(() => scope().disabled && scope().textContent.includes('来源读取失败'),
          '来源失败保留明确提示和禁用选择');
        await wait(() => text('黑话/all/1'), '来源失败仍可浏览全局');
        find('[aria-label="下一页"]').click();
        await wait(() => text('黑话/all/2'), '来源失败不阻止全局翻页');
      } else {
        await contractTab('表达方式');
        await wait(() => control.catalogs.slice(0,2).every(request => request.signal.aborted),
          '卸载时取消旧来源请求');
        await contractTab('黑话');
        await wait(() => control.catalogs.length === 4, '新一轮来源重新核实');
        control.catalogs.slice(2).forEach(request => request.succeed([control.sources[0]]));
        await wait(() => !scope().disabled && text('黑话/all/1'), '失效来源回到全局');
        await contractSelectOption('黑话来源', '同名群 · 群号 10');
        await wait(() => text('黑话/group-10/1'), '新来源可以独立筛选');
        control.catalogs.slice(0,2).forEach(request => request.succeed([control.sources[1]]));
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        scope().dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
        await wait(() => nodes('[role=option]').length > 0, '查看当前来源选择');
        check(nodes('[role=option]').map(item => item.textContent.trim()).join('|') ===
          '全部来源|同名群 · 群号 10' && text('黑话/group-10/1'), '迟到目录不能恢复撤下的来源');
      }
      check(!control.calls.slice(callStart).some(({path,params}) => path.endsWith('/jargon/list') &&
        params.session_id === 'group-20'), '没有读取未经核实的旧来源');
    """.replace("OUTCOME", json.dumps(outcome)),
        LEARNING_SOURCE_RESPONSES,
    )


def test_language_pages_have_no_manual_approval_controls(browser: Browser) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      const tab = name => nodes('[role=tab]').find(item=>item.textContent.includes(name))
        .dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
      tab('黑话');
      const select=await wait(()=>find('[aria-label="选择黑话：合成黑话"]'),'黑话可选');
      check(!button('标记为黑话') && !button('标记为无黑话'),'未选时不能提交批量定性');
      select.click();
      await wait(()=>button('标记为黑话') && button('标记为无黑话'),'选中后可批量定性');
      tab('表达方式');
      (await wait(()=>find('[aria-label="选择表达方式：合成情境 1"]'),'表达列表')).click();
      check(!button('快速审核') && !button('审核所选') &&
        !find('select[name="review"]'),'没有审核操作或审核筛选');
      check(find('button[aria-label="停用"]') && find('button[aria-label="编辑"]'),
        '仍可直接维护表达');
      find('button[aria-label="编辑"]').click();
      const dialog=await wait(()=>find('[role=dialog]'),'编辑器打开');
      check(dialog.textContent.includes('编辑表达方式') && !dialog.textContent.includes('保存审核'),
        '表达编辑不是审核');
    """,
        width=1280,
    )


def test_learning_scope_shows_preview_and_cancel_never_confirms(browser: Browser) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      const control = fixture.sourceTest;
      await contractTab('黑话');
      await contractSelectOption('黑话来源', '同名群 · 群号 10');
      await wait(() => find('[aria-label="选择黑话：黑话/group-10/1"]'), '来源条目可维护');
      check(!button('批量删除'), '未选择条目时不显示批量删除');
      find('[aria-label="删除黑话"]').click();
      const dialog = await wait(() => find('[role=alertdialog]'), '单条删除先确认');
      check(dialog.textContent.includes('黑话/group-10/1') && button('删除'),
        '确认前展示受影响条目');
      button('取消').click();
      await wait(() => !find('[role=alertdialog]'), '关闭确认');
      check(find('[aria-label="选择黑话：黑话/group-10/1"]') &&
        control.calls.every(call => call.method === 'GET' &&
          !call.path.startsWith('/api/resources/learning/scope')), '取消不发送确认或设置授权');
    """,
        LEARNING_SOURCE_RESPONSES,
        width=1280,
        height=900,
    )


def test_expression_quality_jumps_pages_and_cancels_rescue(browser: Browser) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        r"""
      await more('表达质检记录');
      const text=()=>root().getElementById('root').innerText;
      await wait(()=>text().includes('合成质检说法 1'),'质检首页');
      const jump=find('input[aria-label="质检记录跳页"]');
      input(jump,'3'); jump.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
      await wait(()=>text().includes('合成质检说法 41'),'第三页记录');
      check(fixture.requests.some(row=>row.offset===40 && row.query.limit==='20'),'真实第三页请求');
      button('挽回预览').click();
      const dialog=await wait(()=>find('[aria-label="确认质检记录维护"]'),'挽回预览');
      check(dialog.textContent.includes('当前来源') && dialog.textContent.includes('合成会话'),
        '说明可影响的具体来源');
      button('取消').click();
      await wait(()=>!find('[aria-label="确认质检记录维护"]'),'关闭预览');
      const posts=fixture.requests.filter(row=>row.method==='POST' &&
        row.path.includes('/quality/'));
      check(posts.length===1 && posts[0].path.endsWith('/quality/41') &&
        posts[0].body.action==='rescued' && !('version' in posts[0].body),'只发预览不发送确认');
    """,
    )


def test_learning_package_entry_previews_without_writing(browser: Browser) -> None:
    browser.open("memory", 1280, 900)
    _run(
        browser,
        """
      await waitFor(() => find('[data-memory-tab="inspection"]'), '记忆页就绪');
      click('[data-memory-tab="transfer"]');
      await waitFor(() => text('文字记忆包'), '普通记忆导入导出保留');
      check(!button('导入黑话'), '语言包不混入普通记忆导入');
      click('[data-memory-tab="inspection"]');
      check(text('学习语料') && button('只读检修'), '保留原检修和独立语料分区');
      check(find('a[download][href$="/package/jargon"]'), '黑话包导出可用');
      const nativeFetch = window.fetch;
      const calls = [];
      window.fetch = async (url, options) => {
        if (!String(url).startsWith('/api/resources/learning/package/')) {
          return nativeFetch(url, options);
        }
        const path = new URL(url, location.href);
        check(options.method === 'POST' && options.credentials === 'same-origin' &&
          options.headers['Content-Type'] === 'application/json' && options.body instanceof File,
          '同源 JSON 发送原文件');
        const row = {kind:path.pathname.split('/').at(-1),
          confirmed:path.searchParams.get('confirmed'), file:options.body};
        calls.push(row);
        return Response.json(row.confirmed ? {added:1, skipped:1, can_recall:0} :
          {digest:'a'.repeat(64), can_save:2, can_recall:0});
      };
      const dialog = document.querySelector('#editor-dialog');
      const action = label => [...dialog.querySelectorAll('button')]
        .find(item => item.textContent.trim() === label);
      const choose = filename => {
        const field = dialog.querySelector('input[type="file"]');
        const transfer = new DataTransfer();
        transfer.items.add(new File(['{}'], filename, {type:'application/json'}));
        field.files = transfer.files;
        field.dispatchEvent(new Event('change', {bubbles:true}));
      };
      press('导入黑话');
      choose('jargon.json');
      check(action('确认导入').disabled && calls.length === 0, '先预览后确认');
      action('预检').click();
      await waitFor(() => dialog.innerText.includes('可导入保存 2 条，可参与召回 0 条'), '仅预览');
      action('取消').click();
      check(!dialog.open && calls.length === 1 && calls[0].kind === 'jargon' &&
        calls[0].confirmed === null, '黑话取消不发确认请求');
      press('导入表达方式');
      check(dialog.innerText.includes('导入表达方式'), '表达和黑话使用独立入口');
      choose('old.json');
      action('预检').click();
      await waitFor(() => !action('确认导入').disabled, '初始表达预检');
      choose('expression.json');
      check(action('确认导入').disabled, '换文件后旧预检不能确认');
      action('预检').click();
      await waitFor(() => !action('确认导入').disabled, '新表达文件通过预检');
      action('确认导入').click();
      await waitFor(() => dialog.innerText.includes('新增 1 条，跳过 1 条'), '显示确认回执');
      check(calls.length === 4 && calls[2].kind === 'expression' &&
        calls[2].confirmed === null && calls[3].confirmed === 'a'.repeat(64) &&
        calls[3].file === calls[2].file && calls[3].file.name === 'expression.json',
        '仅明确确认才提交同一个已预检文件');
      window.fetch = nativeFetch;
      document.querySelector('#editor-close').click();
    """,
    )


def test_emoji_density_switches_visible_thumbnail_size(browser: Browser) -> None:
    from tests.web.test_workbench_resource_contracts import _many_emoji_fixture
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        """
      await contractTab('表情包');
      const tiles = () => nodes('[data-mobile-emoji-tile]');
      await wait(() => tiles().length >= 4 && tiles().slice(0,4).every(tile =>
        tile.querySelector('img')?.naturalWidth), '四张表情缩略图真正加载');
      const bounds = tiles().slice(0,4).map(tile =>
        tile.querySelector('img').getBoundingClientRect());
      check(bounds.every(box => box.width > 0 && box.right <= innerWidth) &&
        bounds[0].top === bounds[1].top && bounds[1].top === bounds[2].top &&
        bounds[0].left < bounds[1].left && bounds[1].left < bounds[2].left &&
        bounds[3].top > bounds[0].top, '手机首行恰好三张同尺寸缩略图');
      check(bounds.every(box => Math.abs(box.width - bounds[0].width) <= 1), '同列宽均匀');
      check(!find('[aria-label="小卡片"]') && !find('[aria-label="大卡片"]') &&
        !find('[aria-label="新增表达"]') && !find('[aria-label="新增黑话"]'),
        '手机表情仅有适用操作');
      tiles()[0].click();
      const dialog = await wait(() => find('[role=dialog]'), '打开表情详情');
      await wait(() => dialog.querySelector('img')?.naturalWidth &&
        dialog.querySelector('img').src.endsWith('/1/thumbnail?original=true'), '详情显示原图');
      check(dialog.textContent.includes('使用次数') && dialog.textContent.includes('不认识'),
        '表情详情显示当前使用和登记信息');
      button('关闭').click();
      await wait(() => !find('[role=dialog]'), '关闭详情');
      const next = find('[aria-label="下一页"]');
      next.scrollIntoView({block:'nearest'});
      await wait(() => next.getBoundingClientRect().bottom <= innerHeight, '可滚动到分页按钮');
    """,
        _many_emoji_fixture()
        + ";"
        + """(() => {
          const native = window.fetch;
          window.fetch = async (input, options) => {
            const url = new URL(input, location.href);
            if (!url.pathname.endsWith('/thumbnail')) return native(input, options);
            const pixel = atob('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7');
            return new Response(Uint8Array.from(pixel, byte => byte.charCodeAt(0)),
              {headers:{'Content-Type':'image/gif'}});
          };
        })()""",
    )


def test_emoji_filters_sort_and_keep_global_counts_on_narrow_screen(tmp_path: Path) -> None:
    from tests.web.workbench_contracts import run_contract

    clock = ManualClock(START)
    store = EmojiStore(tmp_path / "aureus.db", tmp_path / "media", clock)
    store.open()
    for index in range(49):
        image_format = "GIF" if index < 25 else "PNG"
        with Image.new("RGB", (8, 8), (index * 5, 0, 0)) as image, BytesIO() as stream:
            image.save(stream, format=image_format)
            data = stream.getvalue()
        entry = store.collect(data, description=f"合成 {image_format} {index:02d}", register=True)
        assert entry.is_registered and entry.digest is not None
        if index in (0, 1):
            store.record_use(entry.digest)
            if index == 0:
                store.record_use(entry.digest)
        if index == 2:
            store.collect(data)
        clock.advance(timedelta(seconds=1))

    with _open_emoji_workbench_browser(tmp_path, store) as browser:
        run_contract(
            browser,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          const pager=()=>find('[aria-label="数据分页"]');
          const cards=()=>nodes('[data-mobile-emoji-grid] button[aria-label^="合成 "]');
          const counts=()=>find('[aria-label="表情包状态"]')?.textContent;
          const checkedList=async (sort, format, total, first)=>
            await wait(()=>emojiReads.some(({query,status,body})=>status===200 &&
              query.sort_by===sort && query.sort_order==='desc' && query.format===format &&
              query.page==='1' && body.total===total && body.data[0]?.description===first),
              `已读取 ${sort}/${format} 的第一页，第一张是 ${first}`);
          await checkedList('recent',undefined,49,'合成 PNG 48');
          await wait(()=>pager()?.textContent.includes('49 条 · 第 1/3 页') &&
            counts()?.includes('据为己用 49') && cards()[0]?.ariaLabel==='合成 PNG 48',
            '未筛选分页、默认排序与全库状态');
          const initialCounts=counts();
          const select=async (label,option)=>{
            const trigger=await wait(()=>find(`[aria-label="${label}"]`),label);
            trigger.focus();
            trigger.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
            (await wait(()=>nodes('[role=option]').find(node=>node.textContent.trim()===option),
              option)).click();
            await wait(()=>!find('[role=listbox]'),'选项已应用');
          };
          (await wait(()=>find('[aria-label="筛选与排序"]'),'手机筛选入口')).click();
          await select('格式','GIF (25)');
          await checkedList('recent','gif',25,'合成 GIF 24');
          for(const [label,sort,first] of [['使用次数','most_used','00'],
            ['收集次数','most_collected','02'],['最后使用','last_used','01'],
            ['最近收集','recent','24']]) {
            await select('排序字段',label);
            await checkedList(sort,'gif',25,`合成 GIF ${first}`);
          }
          await select('排序字段','使用次数');
          const beforeAsc=emojiReads.length;
          (await wait(()=>button('倒序'),'改为正序')).click();
          await wait(()=>emojiReads.slice(beforeAsc).some(({query,status,body})=>status===200 &&
            query.sort_by==='most_used' && query.sort_order==='asc' && query.format==='gif' &&
            query.page==='1' && body.total===25 && body.data[0]?.usage_count===0),
            '使用次数正序先显示从未使用的表情');
          (await wait(()=>button('正序'),'改回倒序')).click();
          (await wait(()=>button('完成'),'关闭筛选')).click();
          await wait(()=>pager()?.textContent.includes('25 条 · 第 1/2 页') &&
            cards()[0]?.ariaLabel==='合成 GIF 00','筛选后的页数与使用排序');
          check(cards().length===24 && cards().every(card=>card.ariaLabel.startsWith('合成 GIF')),
            '第一页只展示 GIF');
          check(counts()===initialCounts,'筛选和排序不改变全库统计');
          cards()[0].click();
          await wait(()=>find('[role=dialog]')?.textContent.includes('格式GIF'),'详情显示实际格式');
          (await wait(()=>button('关闭'),'详情关闭按钮')).click();
          await wait(()=>!find('[role=dialog]'),'关闭表情详情');
          const next=await wait(()=>find('[aria-label="下一页"]'),'窄屏仍有下一页');
          next.scrollIntoView({block:'nearest'});
          await wait(()=>next.getBoundingClientRect().bottom<=innerHeight,'分页可滚入视口');
          next.click();
          await wait(()=>pager()?.textContent.includes('25 条 · 第 2/2 页') &&
            cards().length===1 && cards()[0].ariaLabel.startsWith('合成 GIF'),
            '末页只显示剩下的 GIF');
          check(counts()===initialCounts,'翻页不改变全库统计');
        """,
            EMOJI_WORKBENCH_FETCH,
        )


def test_emoji_card_review_keeps_latest_filter_and_reports_failure(tmp_path: Path) -> None:
    from tests.web.workbench_contracts import run_contract

    clock = ManualClock(START)
    store = EmojiStore(tmp_path / "aureus.db", tmp_path / "media", clock)
    store.open()
    descriptions = {0: "旧页表情", 1: "已通过对照", 24: "审批目标"}
    target_key = None
    for index in range(25):
        description = descriptions.get(index, f"表情{index}")
        with Image.new("RGB", (8, 8), (index, 100, 200)) as image, BytesIO() as stream:
            image.save(stream, format="PNG")
            entry = store.collect(stream.getvalue(), description=description, register=True)
        if index == 1:
            assert entry.digest is not None and store.review_catalog(entry.digest, "approved")
        if index == 24:
            target_key = entry.entry_key
        clock.advance(timedelta(seconds=1))
    assert target_key is not None
    writes: list[tuple[str, str, int, dict[str, object]]] = []

    with _open_emoji_workbench_browser(tmp_path, store, writes=writes) as browser:
        run_contract(
            browser,
            """
          const card=label=>find(`[data-mobile-emoji-tile][aria-label="${label}"]`);
          const approval=(status,label)=>find(`[aria-label="表情审批 · ${status} · ${label}"]`);
          const chooseReview=async selection=>{
            (await wait(()=>find('[aria-label="筛选与排序"]'),'手机筛选')).click();
            await contractSelectOption('审批状态',selection);
            (await wait(()=>button('完成'),'关闭筛选')).click();
          };
          const reject=()=>button('拒绝');
          await contractTab('表情包');
          const initial=await wait(()=>approval('未审','审批目标'),'未审核的已登记表情');
          await document.fonts.ready;
          const frame=initial.parentElement.getBoundingClientRect();
          const spot=initial.getBoundingClientRect();
          check(spot.right<=frame.right && frame.right-spot.right<=5 &&
            spot.bottom<=frame.bottom && frame.bottom-spot.bottom<=5 &&
            document.documentElement.scrollWidth<=innerWidth,'窄屏审批在卡片右下角');
          initial.click();
          (await wait(reject,'已有独立审批操作')).click();
          await wait(()=>find('[role=alert]')?.textContent.includes('审批失败：合成审批失败') &&
            approval('未审','审批目标') && reject()?.disabled===false,'失败回滚并允许重试');
          check(!nodes('[role=status]').some(node=>node.textContent.includes('已拒绝')),
            '失败不报告审批成功');

          reject().click();
          await wait(()=>fixture.saveReview && reject()?.disabled,'同一张审批仍在途，不重复提交');
          (await wait(()=>approval('已拒绝','审批目标'),'当前卡先回显审批')).click();
          (await wait(()=>find('[aria-label="第 2 页"]'),'旧条件第二页')).click();
          await wait(()=>fixture.releasePage,'旧页响应在途');
          await chooseReview('已通过');
          await wait(()=>approval('已通过','已通过对照') && !card('审批目标'),
            '当前审批筛选返回已通过表情');
          check(emojiReads.some(({query,body})=>query.review==='approved' && query.page==='1' &&
            query.status==='adopted' && body.total===1),'筛选独立使用 review 条件');
          const beforeSave=emojiReads.length;
          await Promise.all([fixture.saveReview(), fixture.releasePage()]);
          await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
          check(approval('已通过','已通过对照') && !card('审批目标') && !card('旧页表情') &&
            emojiReads.length===beforeSave,'迟到审批和翻页不覆盖筛选或触发列表重查');

          await chooseReview('已拒绝');
          const reviewed=await wait(()=>approval('已拒绝','审批目标'),'拒绝筛选回读已保存结果');
          check(emojiReads.some(({query,body})=>query.review==='rejected' && query.page==='1' &&
            query.status==='adopted' && body.data[0]?.is_registered), '拒绝未改登记');
          await wait(()=>!find('[role=dialog]'),'筛选浮层已关闭');
          reviewed.focus();
          await wait(()=>root().activeElement===reviewed,'审批按钮可以取得键盘焦点');
        """,
            EMOJI_WORKBENCH_FETCH
            + """;(() => {
          const original=window.fetch;
          let attempts=0;
          window.fetch=(input,options)=>{
            const url=new URL(input,location.href);
            if(url.pathname.endsWith('/review') && options?.method==='PATCH'){
              if(JSON.parse(options.body).verdict!=='rejected') throw Error('发送独立审批结论');
              if(++attempts===1) return Promise.resolve(Response.json({detail:'合成审批失败'},
                {status:503}));
              return new Promise(resolve=>{fixture.saveReview=async()=>{
                const response=await original(input,options);
                if(!response.ok) throw Error('真实审批保存失败');
                resolve(response);
              };});
            }
            if(url.pathname==='/api/webui/emoji/list' && url.searchParams.get('page')==='2'){
              const response=window.emojiNativeFetch(input,{...options,signal:undefined});
              return new Promise(resolve=>{fixture.releasePage=async()=>{
                const page=await response;
                const body=await page.clone().json();
                if(body.data[0]?.description!=='旧页表情') throw Error('未读取预期的旧页');
                resolve(page);
              };});
            }
            return original(input,options);
          };
        })()""",
        )
        for event_type in ("rawKeyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event_type,
                key=" ",
                code="Space",
                windowsVirtualKeyCode=32,
                nativeVirtualKeyCode=32,
            )
        assert browser.evaluate(
            """(async () => {
              const shadow=document.getElementById('learning-workbench-host').shadowRoot;
              for(let turn=0;turn<30;turn++) {
                if([...shadow.querySelectorAll('[role=dialog][data-state=open]')].some(node=>
                  node.textContent.includes('审批独立于登记与禁用'))) return true;
                await new Promise(done=>requestAnimationFrame(done));
              }
              return false;
            })()"""
        )

    identifier = store.workbench_ids((target_key,))[target_key]
    assert [(method, path, status) for method, path, status, _ in writes] == [
        ("PATCH", f"/api/webui/emoji/{identifier}/review", 200)
    ]
    saved = store.catalog_entry(target_key)
    assert saved is not None and saved.review == "rejected" and saved.is_registered


def test_emoji_material_preview_and_cancel_on_narrow_screen(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => find('[data-memory-tab="inspection"]'), '记忆页就绪');
      click('[data-memory-tab="inspection"]');
      const original = window.fetch;
      const calls = [];
      window.fetch = async (url, options) => {
        if (!url.startsWith('/api/resources/emoji/materials/import?')) {
          return original(url, options);
        }
        check(options.body instanceof File && await options.body.text() === '{"format":"fixture"}',
          '提交文件原字节');
        check(options.headers['Content-Type'] === 'application/json' &&
          options.method === 'POST' && options.credentials === 'same-origin', '同源 JSON POST');
        calls.push(new URL(url, location.origin).searchParams);
        return new Response(JSON.stringify({digest:'b'.repeat(64), added:1, registered:0, skipped:0,
          capacity_blocked:0, missing_description:0, members:[{description:'合成图片', bytes:1,
            digest:'short', source_license:'测试 CC0'}]}));
      };
      check(text('学习语料') && button('导入素材集'), '检修页的独立素材入口');
      button('导入素材集').click();
      const dialog = document.querySelector('#editor-dialog');
      const dialogButton = label => [...dialog.querySelectorAll('button')]
        .find(item => item.textContent.trim() === label);
      const choose = () => {
        const input = dialog.querySelector('input[type=file]');
        const files = new DataTransfer();
        files.items.add(new File(['{"format":"fixture"}'], 'fixture.json',
          {type:'application/json'}));
        input.files = files.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
      };
      choose();
      check(dialogButton('确认导入').disabled && calls.length === 0, '选择不自动预检或写入');
      dialogButton('预检').click();
      await waitFor(() => !dialogButton('确认导入').disabled &&
        dialog.innerText.includes('合成图片 · 1 字节 · 许可：测试 CC0'), '实际成员和许可');
      check(dialog.getBoundingClientRect().right <= innerWidth, '窄屏弹窗不横向溢出');
      dialog.querySelector('input[type=checkbox]').click();
      check(dialogButton('确认导入').disabled, '登记选项改变后须重新预检');
      dialogButton('取消').click();
      check(calls.length === 1 && calls[0].get('register') === 'false' &&
        !calls[0].has('confirmed') && !dialog.open, '默认不登记，取消不提交');
      button('导入素材集').click();
      choose();
      dialog.querySelector('input[type=checkbox]').click();
      dialogButton('预检').click();
      await waitFor(() => !dialogButton('确认导入').disabled, '明确选择登记后可确认');
      dialogButton('确认导入').click();
      await waitFor(() => dialog.innerText.includes('导入完成：新增 1 张'), '收到素材集导入回执');
      check(calls.length === 3 && calls[1].get('register') === 'true' &&
        !calls[1].has('confirmed') && calls[2].get('register') === 'true' &&
        calls[2].get('confirmed') === 'b'.repeat(64), '导入沿用预检摘要和登记选项');
      document.querySelector('#editor-close').click();
      window.fetch = original;
    """,
    )


def test_emoji_integrity_preview_runs_only_on_click_on_narrow_screen(browser: Browser) -> None:
    init = browser.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="""(() => {
          const original = window.fetch;
          window.integrityRequests = [];
          window.fetch = (url, options) => {
            if (url !== '/api/resources/emoji/integrity-preview') return original(url, options);
            integrityRequests.push(options);
            return new Promise(resolve => { window.finishIntegrity = resolve; });
          };
        })()""",
    )
    try:
        browser.open("memory", 390, 740)
        _run(
            browser,
            """
          await waitFor(() => find('[data-memory-tab="inspection"]'), '记忆页就绪');
          click('[data-memory-tab="inspection"]');
          const preview = () => button('完整性预览');
          await waitFor(() => preview() && !preview().disabled, '完整性预览可用');
          check(integrityRequests.length === 0, '网页挂载及打开检修页不检查');
          preview().click();
          check(preview().disabled, '检查中不重复请求');
          preview().click();
          check(integrityRequests.length === 1 && integrityRequests[0].method === 'POST' &&
            integrityRequests[0].credentials === 'same-origin', '只有一次同源 POST 预览');
          finishIntegrity(Response.json({checked:42, unavailable:1, examples:['合成缺图']}));
          const dialog = document.querySelector('#editor-dialog');
          await waitFor(() => dialog.open && dialog.innerText.includes('合成缺图'), '显示预览结果');
          for (const expected of ['检查 42 条', '原图不可用 1 条', '不修改', '只维护发送候选']) {
            check(dialog.innerText.includes(expected), `应说明：${expected}`);
          }
          check(dialog.getBoundingClientRect().right <= innerWidth, '窄屏弹窗不横向溢出');
          document.querySelector('#editor-close').click();
          check(integrityRequests.length === 1, '关闭不请求');
        """,
        )
    finally:
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=init["identifier"])


@pytest.mark.parametrize("outcome", ["enabled", "disabled", "failed"])
def test_emoji_actions_wait_for_current_list_after_navigation(
    browser: Browser, outcome: str
) -> None:
    from tests.web.workbench_contracts import run_contract

    run_contract(
        browser,
        "const outcome = " + json.dumps(outcome) + ";"
        """
      const card = label => find(`[data-mobile-emoji-tile][aria-label="${label}"]`);
      const approval = () => find('button[aria-label^="表情审批"]');
      const next = () => find('[aria-label="下一页"]:not(:disabled)');
      const text = label => root().getElementById('root').innerText.includes(label);
      await contractTab('表情包');
      await wait(() => card('合成表情 1') && approval() && next(), '已加载旧表情');
      const search = find('[aria-label="搜索表情包"]');
      input(search, '旧搜索');
      const old = await wait(() => fixture.held.get('旧搜索'), '旧查询在途');
      await showPage('memory');
      check(!approval() && !find('[aria-label="新增表情包"]'), '相邻记忆没有表情操作');
      await showPage('learning');
      await wait(() => find('[aria-label="搜索表情包"]'), '回到表情浏览');
      input(find('[aria-label="搜索表情包"]'), '当前搜索');
      const latest = await wait(() => fixture.held.get('当前搜索'), '新查询在途');
      old('迟到的旧查询');
      await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
      check(!card('迟到的旧查询') && !approval() && !next(), '旧响应不能启用当前查询操作');
      if (outcome === 'enabled') {
        latest('当前表情');
        await wait(() => card('当前表情') && approval(), '当前响应恢复卡片审批');
      } else {
        const detail = outcome === 'disabled' ? '表情库当前关闭。' : '合成读取失败';
        latest(detail, outcome === 'disabled' ? 422 : 503);
        await wait(() => text(detail) && button('重试'), '保留当前错误和重试');
        check(!approval() && !next() && !card('合成表情 1'), '关闭或失败时无旧卡片操作');
      }
      check(find('[aria-label="搜索表情包"]').value === '当前搜索' &&
        !card('迟到的旧查询'), '新筛选未被旧结果替换');
    """,
        """(() => {
          const original = window.fetch;
          window.fetch = (input, options) => {
            const url = new URL(input, location.href);
            const search = url.searchParams.get('search');
            if (url.pathname !== '/api/webui/emoji/list' || !search) {
              return original(input, options);
            }
            const row = label => ({id:42, emoji_hash:'fixture', description:label, format:'png',
              is_registered:true, is_banned:false, usage_count:0, query_count:0, status:'adopted',
              review:'unreviewed'});
            return new Promise(resolve => fixture.held.set(search, (label, status) => resolve(
              status ? Response.json({detail:label}, {status}) : Response.json({
                success:true, total:1, page:1, page_size:24, data:[row(label)],
              }))));
          };
        })()""",
    )


def test_emoji_integrity_completion_does_not_enable_actions_during_list_reload(
    browser: Browser,
) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => find('[data-memory-tab="inspection"]'), '记忆页就绪');
      click('[data-memory-tab="inspection"]');
      const preview = () => button('完整性预览');
      await waitFor(() => preview()?.disabled === false, '完整性预览可用');
      const original = window.fetch;
      let finishPreview, finishList;
      window.fetch = (url, options) => {
        const {pathname:path, searchParams} = new URL(url, location.href);
        if (path === '/api/resources/emoji/integrity-preview') {
          return new Promise(resolve => { finishPreview = resolve; });
        }
        if (path === '/api/webui/emoji/list') {
          const result = description => Response.json({success:true, total:1, page:1, page_size:24,
            data:[{id:42, emoji_hash:'fixture', description, format:'png', is_registered:true,
              is_banned:false, usage_count:0, query_count:0, status:'adopted',
              review:'unreviewed'}]});
          if (searchParams.get('search') === '新筛选') {
            return new Promise(resolve => { finishList = () => resolve(result('新筛选表情')); });
          }
          return Promise.resolve(result('旧表情'));
        }
        return original(url, options);
      };
      try {
        preview().click();
        const dialog = document.querySelector('#editor-dialog');
        await waitFor(() => finishPreview && dialog.open, '预览正在检查');
        document.querySelector('#editor-close').click();
        await showPage('learning');
        const workbench = () => document.getElementById('learning-workbench-host')?.shadowRoot;
        const emojiTab = () => [...(workbench()?.querySelectorAll('[role=tab]') || [])]
          .find(tab => tab.textContent.includes('表情'));
        await waitFor(emojiTab, '工作台表情页签');
        emojiTab().dispatchEvent(new MouseEvent('mousedown', {button:0, bubbles:true}));
        const card = label => workbench()
          .querySelector(`[data-mobile-emoji-tile][aria-label="${label}"]`);
        const approval = () => workbench().querySelector('button[aria-label^="表情审批"]');
        await waitFor(() => card('旧表情') && approval(), '旧列表已读取');
        const search = workbench().querySelector('input[aria-label^="搜索"]');
        const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setValue.call(search, '新筛选');
        search.dispatchEvent(new Event('input', {bubbles:true}));
        await waitFor(() => finishList, '拦住新筛选的列表请求');
        const beforeReceipt = [card('旧表情'), approval(), approval()?.disabled];
        finishPreview(Response.json({checked:1, unavailable:0, examples:['已关闭的检查结果']}));
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        check(!dialog.open && !dialog.innerText.includes('已关闭的检查结果') &&
          !card('新筛选表情') && card('旧表情') === beforeReceipt[0] &&
          approval() === beforeReceipt[1] &&
          approval()?.disabled === beforeReceipt[2], '旧检查回执不打开弹窗或改变列表和卡片操作');
        finishList();
        await waitFor(() => card('新筛选表情') && approval(), '仅新列表回执更新卡片');
        await showPage('memory');
        click('[data-memory-tab="query"]');
        click('[data-memory-tab="inspection"]');
        check(!preview().disabled && !dialog.open, '返回检修可以独立再次检查');
      } finally { window.fetch = original; }
    """,
    )


def test_emoji_upload_edit_search_and_status_maintenance(tmp_path: Path) -> None:
    from tests.web.workbench_contracts import run_contract

    with Image.new("RGB", (12, 12), "purple") as image, BytesIO() as stream:
        image.save(stream, format="PNG")
        data = stream.getvalue()
    digest = sha256(data).hexdigest()
    store = EmojiStore(tmp_path / "aureus.db", tmp_path / "media", ManualClock(START))
    store.open()
    writes: list[tuple[str, str, int, dict[str, object]]] = []

    with _open_emoji_workbench_browser(tmp_path, store, writes=writes) as browser:
        run_contract(
            browser,
            """
          const tab=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          tab.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          (await wait(()=>button('上传'),'桌面上传入口')).click();
          const dialog=()=>find('[role=dialog]');
          const inDialog=label=>nodes('[role=dialog] button').find(node=>
            node.textContent.trim()===label);
          const fileInput=await wait(()=>dialog()?.querySelector('input[type=file]'),'选择图片');
          const selection=new DataTransfer();
          const bytes=Uint8Array.from(atob(window.fixtureImage),char=>char.charCodeAt(0));
          selection.items.add(new File([bytes],'fixture.png',{type:'image/png'}));
          fileInput.files=selection.files;
          fileInput.dispatchEvent(new Event('change',{bubbles:true}));
          (await wait(()=>find('.uppy-StatusBar-actionBtn--upload'),'进入编辑')).click();
          const tag=await wait(()=>find('input[placeholder="输入一个标签"]'),'必填标签');
          check(inDialog('上传').disabled,'未填标签时不可上传');
          input(tag,'长'.repeat(41));
          inDialog('上传').click();
          const receipt=()=>find('[role=dialog] [role=status]')?.textContent;
          await wait(()=>receipt()?.includes('每个不超过 40 字'),'显示真实上传错误');
          check(tag.value==='长'.repeat(41),'失败保留标签草稿');
          input(tag,'初始线索');
          (await wait(()=>inDialog('重试失败文件 (1)'),'允许重试原图片')).click();
          await wait(()=>receipt()==='上传成功','收到成功回执');
          inDialog('完成').click();
          const card=description=>find(`button[aria-label="查看表情包：${description}"]`)
            ?.closest('article');
          const search=()=>find('input[placeholder="搜索标签、描述或哈希..."]');
          const action=(description,label)=>card(description)?.querySelector(
            `button[aria-label="${label}"]`);
          const status=(description,label)=>card(description)?.querySelector(
            `[role=img][aria-label="${label}"]`);
          const filter=label=>nodes('[aria-label="表情包状态"] button').find(node=>
            node.textContent.includes(label));
          const empty=()=>root().textContent.includes('暂无数据');
          filter('全部').click();
          await wait(()=>status('初始线索','待审核 · 已识别'),'上传不自动登记或审批');
          input(search(),'庆祝');
          await wait(()=>!card('初始线索') && empty(),'编辑前新标签没有结果');
          input(search(),'初始线索');
          (await wait(()=>action('初始线索','编辑'),'原标签命中')).click();
          const fill=(selector,value)=>{
            const field=find(selector);
            Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')
              .set.call(field,value);
            field.dispatchEvent(new Event('input',{bubbles:true}));
          };
          await wait(()=>find('#emoji-edit-description')?.value==='初始线索','打开编辑与描述');
          fill('#emoji-edit-description','月兔握手');
          fill('#emoji-edit-emotion','握手,庆祝');
          inDialog('保存').click();
          await wait(()=>!dialog() && empty() && !card('初始线索') && !card('月兔握手'),
            '编辑后旧标签不再匹配');
          input(search(),'庆祝');
          const edited='月兔握手';
          await wait(()=>status(edited,'待审核 · 已识别'),'新标签找到新描述且未登记');
          const banAndRestore=async expectedStatus=>{
            (await wait(()=>action(edited,'封禁'),'封禁当前表情')).click();
            await wait(()=>status(edited,'已禁用'),'禁用后列表仍可见');
            check(!action(edited,'注册'),'禁用表情不能以登记代替恢复');
            const beforeFilter=emojiReads.length;
            filter('已禁用').click();
            await wait(()=>emojiReads.slice(beforeFilter).some(({query,status,body})=>
              status===200 && query.status==='discarded' && query.search==='庆祝' &&
              body.data.some(row=>row.description===edited && row.is_banned)),
              '禁用筛选的真实查询包含该表情');
            (await wait(()=>action(edited,'恢复'),'禁用筛选下可恢复')).click();
            await wait(()=>!card(edited) && empty(),'恢复退出禁用筛选');
            filter('全部').click();
            await wait(()=>status(edited,expectedStatus),'恢复保留原登记状态');
          };
          await banAndRestore('待审核 · 已识别');
          (await wait(()=>action(edited,'注册'),'只在主动登记后转换状态')).click();
          await wait(()=>status(edited,'已注册'),'显式登记后刷新状态');
          await banAndRestore('已注册');
          filter('已注册').click();
          (await wait(()=>action(edited,'删除'),'登记筛选包含恢复后的表情')).click();
          await wait(()=>inDialog('取消'),'单卡需确认移除');
          inDialog('取消').click();
          await wait(()=>!dialog() && card(edited),'取消不清除这张表情');
          action(edited,'删除').click();
          (await wait(()=>inDialog('删除'),'确认移除')).click();
          await wait(()=>!dialog() && !card(edited) && empty(),'移除后清除列表里的旧卡片');
        """,
            f"window.fixtureImage={json.dumps(base64.b64encode(data).decode('ascii'))};"
            + EMOJI_WORKBENCH_FETCH,
            width=1280,
        )

    entry_key = f"asset:{digest}"
    identifier = store.workbench_ids((entry_key,))[entry_key]
    endpoint = f"/api/webui/emoji/{identifier}"
    upload = "/api/webui/emoji/upload"
    assert [(method, path, status) for method, path, status, _ in writes] == [
        ("POST", upload, 422),
        ("POST", upload, 200),
        ("PATCH", endpoint, 200),
        ("POST", f"{endpoint}/ban", 200),
        ("PATCH", endpoint, 200),
        ("POST", f"{endpoint}/register", 200),
        ("POST", f"{endpoint}/ban", 200),
        ("PATCH", endpoint, 200),
        ("DELETE", endpoint, 200),
    ]
    assert writes[1][3]["registered"] is False
    states = [cast(dict[str, object], body["data"]) for _, _, _, body in writes[2:-1]]
    assert [(state["is_registered"], state["is_banned"]) for state in states] == [
        (False, False),
        (False, True),
        (False, False),
        (True, False),
        (True, True),
        (True, False),
    ]
    assert all(state["review"] == "unreviewed" for state in states)
    removed = store.catalog_entry(entry_key, removed=True)
    assert removed is not None and removed.is_registered and not removed.is_banned
    assert removed.description == "月兔握手" and removed.tags == ("握手", "庆祝")
    assert store.read_media(digest) == data and store.read_sendable(digest) is None


def test_mobile_emoji_status_actions_accept_touch_and_keyboard(tmp_path: Path) -> None:
    from tests.web.workbench_contracts import run_contract

    store = EmojiStore(tmp_path / "aureus.db", tmp_path / "media", ManualClock(START))
    store.open()
    with Image.new("RGB", (8, 8), "yellow") as image, BytesIO() as stream:
        image.save(stream, format="PNG")
        entry = store.collect(stream.getvalue(), description="触屏合成表情", register=True)
    assert entry.digest is not None
    writes: list[tuple[str, str, int, dict[str, object]]] = []

    def tap(selector: str, label: str = "") -> None:
        coordinates = browser.evaluate(
            f"""(async () => {{
              const root=document.getElementById('learning-workbench-host').shadowRoot;
              for(let turn=0;turn<160;turn++) {{
                const node=[...root.querySelectorAll({json.dumps(selector)})].find(node=>
                  node.getClientRects().length && node.textContent.trim().startsWith(
                    {json.dumps(label)}));
                if(node) {{
                  node.scrollIntoView({{block:'nearest'}});
                  const rect=node.getBoundingClientRect();
                  return [rect.x+rect.width/2,rect.y+rect.height/2];
                }}
                await new Promise(done=>setTimeout(done,20));
              }}
              throw Error('触屏目标没有出现');
            }})()"""
        )
        assert isinstance(coordinates, list)
        horizontal, vertical = coordinates
        browser.command(
            "Input.dispatchTouchEvent",
            type="touchStart",
            touchPoints=[{"x": horizontal, "y": vertical}],
        )
        browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    with _open_emoji_workbench_browser(tmp_path, store, writes=writes) as browser:
        browser.command("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=1)
        run_contract(
            browser,
            """
          const tab=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          tab.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          await wait(()=>find('[aria-label="触屏合成表情"]'),'手机三列表情卡片');
        """,
            EMOJI_WORKBENCH_FETCH,
        )
        tap('[aria-label="触屏合成表情"]')
        tap("[role=dialog] button", "封禁")
        tap('[aria-label="表情包状态"] button', "丢弃")
        tap('[aria-label="触屏合成表情"]', "已禁用")
        assert (
            browser.evaluate(
                """(async () => {
              const root=document.getElementById('learning-workbench-host').shadowRoot;
              for(let turn=0;turn<160;turn++) {
                const buttons=[...root.querySelectorAll('[role=dialog] button')];
                const restore=buttons.find(node=>node.textContent.trim()==='恢复');
                if(restore) {
                  if(buttons.some(node=>node.textContent.trim()==='注册')) {
                    throw Error('禁用不提供注册');
                  }
                  await new Promise(done=>requestAnimationFrame(() => requestAnimationFrame(done)));
                  restore.focus();
                  return root.activeElement===restore;
                }
                await new Promise(done=>setTimeout(done,20));
              }
              throw Error('手机没有可聚焦的恢复按钮');
            })()"""
            )
            is True
        )
        for event_type in ("rawKeyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event_type,
                key=" ",
                code="Space",
                windowsVirtualKeyCode=32,
                nativeVirtualKeyCode=32,
            )
        tap('[aria-label="表情包状态"] button', "据为己用 1")

    assert [status for _, _, status, _ in writes] == [200, 200]
    restored = store.catalog_entry(entry.entry_key)
    assert restored is not None and restored.is_registered and not restored.is_banned
    assert restored.review == "unreviewed"


def test_emoji_single_upload_can_register_on_narrow_screen(
    tmp_path: Path,
) -> None:
    from tests.web.test_learning_workbench_browser import _open_browser
    from tests.web.workbench_contracts import run_contract

    with _open_browser(tmp_path) as workbench:
        run_contract(
            workbench,
            """
          const emoji=nodes('[role=tab]').find(tab=>tab.textContent.includes('表情'));
          emoji.dispatchEvent(new MouseEvent('mousedown',{button:0,bubbles:true}));
          const trigger=await wait(()=>find('button[aria-label="新增表情包"]'),
            '手机新增表情入口');
          check(getComputedStyle(trigger).width==='44px','窄屏新建按钮实际可见且有触控面积');
          trigger.click();
          const dialog=await wait(()=>find('[role=dialog]'),'单图上传弹窗');
          const inputFile=await wait(()=>dialog.querySelector('input[type=file]'),'选择图片');
          const transfer=new DataTransfer();
          const bytes=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ'+
            'AAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=='),ch=>ch.charCodeAt(0));
          transfer.items.add(new File([bytes], 'mobile.png', {type:'image/png'}));
          inputFile.files=transfer.files;
          inputFile.dispatchEvent(new Event('change',{bubbles:true}));
          (await wait(()=>find('.uppy-StatusBar-actionBtn--upload'),'进入单图编辑')).click();
          const label=await wait(()=>find('input[placeholder="输入一个标签"]'),'必填标签');
          const upload=()=>nodes('[role=dialog] button').find(node=>
            node.textContent.trim()==='上传');
          check(!label.disabled && upload().disabled,'手机入口显示单图编辑且未填标签不能提交');
          check(dialog.textContent.includes('上传不会自动登记'),'手机显示上传与登记分离');
          check(dialog.getBoundingClientRect().width<=innerWidth,'手机上传弹窗不超出视口');
          input(label,'窄屏兔子');
          await wait(()=>!upload().disabled,'标签完成后可上传');
          upload().click();
          await wait(()=>find('[role=dialog] [role=status]')?.textContent==='上传成功','单图回执');
          check(JSON.stringify(fixtureUploads)==='[["file","description"]]',
            '上传请求只含原图和标签');
          check(fixture.requests.filter(row=>/register|review/.test(row.path)).length===0,
            '成功上传后未自动登记或审批');
          check(dialog.getBoundingClientRect().width<=innerWidth,'回执状态手机仍可见');
        """,
            """(() => {
          const native=window.fetch;window.fixtureUploads=[];
          window.fetch=(resource,options={})=>{
            const url=new URL(resource,location.href);
            if(url.pathname!=='/api/webui/emoji/upload') return native(resource,options);
            const file=options.body.get('file');
            fixtureUploads.push([...options.body.keys()]);
            return Promise.resolve(Response.json({success:true,digest:'mobile-synthetic',
              created:true,registered:false}));
          };
        })()""",
            width=390,
        )


def test_emoji_batch_upload_cancel_mixed_results_and_filter_persistence(browser: Browser) -> None:
    browser.open("learning", 390, 740)
    with BytesIO() as stream:
        Image.new("RGB", (8, 8), "orange").save(stream, format="PNG")
        image_data = base64.b64encode(stream.getvalue()).decode("ascii")
    _run(
        browser,
        f"""
      await waitFor(() => find('[data-learning-tab="emoji"]'), '学习页可切换到表情');
      click('[data-learning-tab="emoji"]');
      await waitFor(() => button('批量上传') && !button('批量上传').disabled, '表情列表加载');
      const panel = document.querySelector('#learning-panel-emoji');
      const countValue = () => Number(panel.querySelector('#emoji-library-counts')
        ?.innerText.match(/全库 (\\d+) 条/)?.[1]);
      await waitFor(() => Number.isFinite(countValue()), '初始全库统计可见');
      const beforeCount = countValue();
      const search = panel.querySelector('input[type="search"]');
      search.value = '批次筛选'; search.form.requestSubmit();
      await waitFor(() => text('没有符合条件的记录') && !button('批量上传').disabled,
        '筛选完成后可批量上传');
      const nativeFetch = window.fetch;
      const requests = [];
      let release;
      const gate = new Promise(resolve => release = resolve);
      window.fetch = async (url, options) => {{
        if (url === '/api/resources/emoji' && options.method === 'POST') {{
          requests.push(options.body.name);
          if (requests.length === 1) await gate;
          if (options.body.name === 'broken.svg')
            return new Response(JSON.stringify({{detail:'图片格式不支持'}}),
              {{status:422, headers:{{'Content-Type':'application/json'}}}});
        }}
        return nativeFetch(url, options);
      }};
      const image = new File([Uint8Array.from(atob('{image_data}'), byte => byte.charCodeAt(0))],
        'first.png', {{type:'image/png'}});
      const imageBytes = Uint8Array.from(atob('{image_data}'), byte => byte.charCodeAt(0));
      const files = [image, new File([imageBytes], 'again.png', {{type:'image/png'}}),
        new File(['invalid'], 'broken.svg', {{type:'image/svg+xml'}})];
      const choose = () => {{
        const input = document.querySelector('#editor-dialog input[type="file"]');
        const transfer = new DataTransfer(); files.forEach(file => transfer.items.add(file));
        input.files = transfer.files; input.dispatchEvent(new Event('change', {{bubbles:true}}));
      }};
      press('批量上传');
      let dialog = document.querySelector('#editor-dialog');
      const uploadButton = () => [...dialog.querySelectorAll('button')]
        .find(node => node.textContent.trim() === '上传所选图片');
      const enableRegistration = () => {{
        const checkbox = dialog.querySelector('form input[type="checkbox"]');
        check(checkbox && !checkbox.checked, '批次默认不登记');
        checkbox.click();
        dialog.querySelector('form textarea').value = '批次筛选';
      }};
      check(uploadButton().disabled, '尚未选择文件时不可提交');
      choose();
      check(!uploadButton().disabled, '选择文件后可提交');
      const input = dialog.querySelector('input[type="file"]');
      input.value = ''; input.dispatchEvent(new Event('change', {{bubbles:true}}));
      check(uploadButton().disabled, '清空选择后再次不可提交');
      choose();
      check(dialog.innerText.includes('已选择 3 张'), '确认前显示文件数');
      enableRegistration();
      document.querySelector('#editor-close').click();
      check(requests.length === 0, '取消不发上传请求');
      press('批量上传'); choose();
      dialog = document.querySelector('#editor-dialog');
      enableRegistration();
      dialog.querySelector('form').requestSubmit();
      await waitFor(() => requests.length === 1 && dialog.querySelector('fieldset').disabled,
        '第一张上传中禁用操作');
      dialog.querySelector('form').requestSubmit();
      check(requests.length === 1, '重复确认不增加请求');
      release();
      await waitFor(() => dialog.innerText.includes('first.png：已上传并登记') &&
        dialog.innerText.includes('again.png：已存在，保留原有记录') &&
        dialog.innerText.includes('broken.svg：图片格式不支持') &&
        !dialog.querySelector('fieldset').disabled, '逐张保留结果');
      check(requests.length === 3, '每个文件仅上传一次');
      await waitFor(() => countValue() === beforeCount + 1 && button('已登记 · 批次筛选'),
        '刷新全库统计');
      check(search.value === '批次筛选' && button('已登记 · 批次筛选'),
        '筛选保留且登记后匹配批次描述');
      window.fetch = nativeFetch;
    """,
    )


def test_emoji_batch_upload_paginates_per_image_descriptions(browser: Browser) -> None:
    browser.open("learning", 390, 740)
    images = []
    for color in ("green", "red", "blue", "purple"):
        with BytesIO() as stream:
            Image.new("RGB", (8, 8), color).save(stream, format="PNG")
            images.append(base64.b64encode(stream.getvalue()).decode("ascii"))
    _run(
        browser,
        f"""
      await waitFor(() => find('[data-learning-tab="emoji"]'), '可切换到表情');
      click('[data-learning-tab="emoji"]');
      await waitFor(() => button('批量上传') && !button('批量上传').disabled, '表情列表加载');
      press('批量上传');
      const dialog = document.querySelector('#editor-dialog');
      const form = dialog.querySelector('form');
      const input = form.querySelector('input[type="file"]');
      const register = form.querySelector('input[type="checkbox"]');
      const requests = [];
      const nativeFetch = window.fetch;
      window.fetch = async (url, options) => {{
        if (url === '/api/resources/emoji' && options.method === 'POST') {{
          requests.push([options.body.name, decodeURIComponent(new Headers(options.headers)
            .get('X-Emoji-Registration-Description') || '')]);
          if (options.body.name === 'failed.png')
            return new Response(JSON.stringify({{detail:'合成上传失败'}}),
              {{status:422, headers:{{'Content-Type':'application/json'}}}});
        }}
        return nativeFetch(url, options);
      }};
      const transfer = new DataTransfer();
      const names = ['same.png', 'same.png', 'failed.png', 'long-'.repeat(40) + '.png'];
      {json.dumps(images)}.forEach((data, index) => {{
        const bytes = Uint8Array.from(atob(data), byte => byte.charCodeAt(0));
        transfer.items.add(new File([bytes], names[index], {{type:'image/png'}}));
      }});
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {{bubbles:true}}));
      const nav = () => form.querySelector('[aria-label="批量上传分页"]');
      const status = () => nav()?.querySelector('[role="status"]').textContent;
      const dialogButton = label => [...form.querySelectorAll('button')]
        .find(node => node.textContent === label);
      const jump = nav().querySelector('.resource-page-jump');
      const descriptions = () => [...form.querySelectorAll('textarea')].slice(1);
      const fill = (control, text) => {{
        control.value = text;
        control.dispatchEvent(new Event('input', {{bubbles:true}}));
      }};
      check(status() === '第 1 / 2 页' && dialogButton('上一页').disabled, '选择后分页显示总页数');
      check(!register.checked && !descriptions().length, '默认不登记也不显示逐图描述');
      register.click();
      check(descriptions().length === 3, '每页最多编辑三张');
      fill(descriptions()[0], '青兔打招呼 🐰');
      fill(descriptions()[1], '红兔道谢');
      fill(descriptions()[2], '测试失败项');
      form.requestSubmit();
      check(requests.length === 0 && status() === '第 2 / 2 页', '跨页缺描述时定位且零上传');
      check(dialogButton('下一页').disabled && descriptions().length === 1 &&
        form.scrollWidth <= dialog.clientWidth, '窄屏长文件名不撑宽，末页只有一张');
      fill(form.querySelector('textarea'), '共享缺省');
      fill(jump, '1');
      jump.dispatchEvent(new KeyboardEvent('keydown', {{key:'Enter', cancelable:true}}));
      check(descriptions()[0].value === '青兔打招呼 🐰' && descriptions()[1].value === '红兔道谢',
        '跳页不提交上传表单，保留重名文件各自的草稿');
      check(requests.length === 0, '跳页不上传任何图片');
      register.click();
      check(!descriptions().length && !form.querySelector('textarea').getClientRects().length,
        '取消勾选完全隐藏输入');
      register.click();
      check(descriptions()[0].value === '青兔打招呼 🐰', '再勾选恢复草稿');
      form.requestSubmit();
      await waitFor(() => !form.querySelector('fieldset').disabled &&
        dialog.innerText.includes('合成上传失败'), '逐图显示失败原因');
      check(JSON.stringify(requests) === JSON.stringify([
        [names[0], '青兔打招呼 🐰'], [names[1], '红兔道谢'],
        [names[2], '测试失败项'], [names[3], '共享缺省'],
      ]), '描述按文件位置发送，失败不阻断后一张');
      check(dialog.innerText.includes('成功 3') && dialog.innerText.includes('失败 1'),
        '批次显示全局汇总');
      dialogButton('下一页').click();
      check(status() === '第 2 / 2 页' && dialog.innerText.includes('已上传并登记') &&
        !dialog.innerText.includes('合成上传失败'), '结果也分页显示');
      window.fetch = nativeFetch;
    """,
    )


def test_memory_pagination_details_and_button_states(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000') && button('下一页'), '文字记忆有查询结果');
      const expected = Math.ceil(320 / find('#memory-result').childElementCount);
      check(button('上一页').disabled && !button('下一页').disabled, '记忆首页的按钮状态');
      const card = [...find('#memory-result').querySelectorAll('.memory-card')]
        .find(node => node.querySelector('.memory-card-summary')?.textContent === '合成记忆000');
      const title = card?.querySelector('button.memory-card-title');
      check(visible(title), '从匹配正文的卡片标题打开详情');
      title.click();
      const dialog = document.querySelector('#editor-dialog');
      check(dialog.open && dialog.innerText.includes('合成原件'), '文字记录细节显示原件');
      document.querySelector('#editor-close').click();
      check(find('#memory-correct').disabled, '未勾选不可修正');
      click('#memory-select-all');
      check(!find('#memory-correct').disabled, '选中文字记忆可以修正');
      press('下一页');
      await waitFor(() => page() === `第 2 / ${expected} 页` && text('合成记忆') &&
        !text('合成记忆000'), '文字记忆翻页替换列表');
      check(find('#memory-correct').disabled, '换页不带入上一页选中项');
      click('[data-memory-query="profiles"]');
      await waitFor(() => text('合成人物000') && !text('合成记忆000'), '人物画像独立显示');
      check(button('上一页').disabled && !visible(find('#memory-correct')), '画像无文字维护按钮');
      click('[data-memory-tab="images"]');
      await waitFor(() => text('合成图片000') && !text('合成人物000'), '图片记忆切换迁入素材');
      const next = button('下一页');
      next.scrollIntoView({block:'end',behavior:'instant'});
      next.focus();
      const footer = next.getBoundingClientRect();
      check(footer.top >= 0 && footer.bottom <= innerHeight && document.activeElement === next,
        '图片分页器可滚入视口并获键盘焦点');
      const scroll = root().scrollTop;
      next.click();
      await waitFor(() => page().startsWith('第 2 /') && !text('合成图片000'), '图片换到第二页');
      check(Math.abs(root().scrollTop - scroll) <= 1
        && next.getBoundingClientRect().bottom <= innerHeight,
        '图片翻页保留滚动位置');
    """,
    )


def _open_uncached_memory(browser: Browser, width: int, height: int) -> None:
    script = browser.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="""
      Object.defineProperty(navigator, 'connection', {value:{saveData:true},configurable:true});
    """,
    )
    try:
        browser.open("memory", width, height)
        browser.evaluate("navigator.connection.saveData")
    finally:
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])


def test_resource_pagination_applies_latest_navigation_intent(browser: Browser) -> None:
    _open_uncached_memory(browser, 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000') && !button('下一页')?.disabled, '文字记忆首页');
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      await waitFor(() => text('合成记忆000') && !button('下一页')?.disabled,
        '尺寸确定后的文字记忆首页');
      const jump = find('.resource-page-jump');
      const list = find('#memory-result');
      const next = () => button('下一页');
      const previous = () => button('上一页');
      const totalPages = Number(page().match(/\/ (\d+)/)[1]);
      const pageHeight = list.clientHeight;
      const queue = [];
      const original = window.fetch;
      window.fetch = (url, options) => {
        const path = new URL(url, location.href);
        if (path.pathname !== '/api/resources/memory' || options.method !== 'GET')
          return original(url, options);
        return new Promise(resolve => {
          queue.push({params:path.searchParams, signal:options.signal, resolve});
        });
      };
      const send = (index, title, total = 320) => queue[index].resolve(Response.json({
        enabled:true, total, counts:{paragraphs:total},
        items:title ? [{text:title, is_recallable:true}] : [],
      }));
      const fail = (index, detail) => queue[index].resolve(Response.json({detail}, {status:503}));
      const settle = () => new Promise(resolve => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
      });
      const submitJump = value => {
        jump.value = String(value);
        jump.dispatchEvent(new Event('input', {bubbles:true}));
        jump.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', cancelable:true}));
      };
      const target = index => {
        const params = queue[index].params;
        return Number(params.get('offset')) / Number(params.get('limit')) + 1;
      };
      try {
        check(jump.getAttribute('aria-label')?.includes('跳转页码') && !jump.disabled,
          '有名称的可用跳页输入');
        jump.focus();
        check(document.activeElement === jump, '可以键盘聚焦');
        submitJump(totalPages + 1);
        submitJump('1.5');
        check(queue.length === 0 && !jump.validity.valid, '拒绝越界和小数页码');
        click('#memory-select-all');
        check(!find('#memory-correct').disabled, '当前页原本有选中项');
        press('下一页');
        check(target(0) === 2 && !next().disabled && !previous().disabled && !jump.disabled &&
          list.getAttribute('aria-busy') === 'true', '首个翻页开始后仍可选择下一页');
        check(find('#memory-correct').disabled && find('#memory-select-all').disabled,
          '发出新翻页意图立即撤销旧批量选择');
        press('下一页');
        check(target(1) === 3 && queue[0].signal.aborted, '第二次下一页以目标第二页为基准');
        submitJump(totalPages);
        check(target(2) === totalPages && next().disabled && !previous().disabled,
          '读取中直接跳到末页，立即应用边界');
        check(list.clientHeight === pageHeight, '读取中清除旧计数但保留列表高度');
        send(2, '最新末页');
        await waitFor(() => text('最新末页') && page() === `第 ${totalPages} / ${totalPages} 页`,
          '末页完成');
        send(0, '迟到的第二页');
        fail(1, '迟到的第三页错误');
        await settle();
        check(text('最新末页') && !text('迟到的第二页') && !text('读取失败') &&
          !document.querySelector('#toasts').textContent.includes('迟到的第三页错误'),
          '迟到成功或失败都不污染新页');
        check(!find('#memory-select-all').checked && find('#memory-correct').disabled,
          '新页不会继承批量选择');

        press('上一页');
        clearPageCache('memory:');
        submitJump(1);
        check(target(3) === totalPages - 1 && target(4) === 1 && previous().disabled,
          '反向翻页后可跳回首页且不能越界');
        fail(4, '当前首页失败');
        await waitFor(() => button('重试') && text('读取失败'), '最新失败显示重试');
        send(3, '迟到的上一页');
        await settle();
        check(!text('迟到的上一页') && button('重试') && !jump.disabled,
          '迟到成功不遮盖最新失败，分页仍可用');
        press('重试');
        check(target(5) === 1, '重试最新失败的目标页');
        send(5, '恢复的首页');
        await waitFor(() => text('恢复的首页'), '重试首页完成');

        clearPageCache('memory:');
        submitJump(totalPages);
        send(6, null, 1);
        await waitFor(() => queue[7], '资料缩减重新读取最后一个有效页');
        check(target(7) === 1, '资料缩减不留在越界页');
        send(7, '缩减后的唯一资料', 1);
        await waitFor(() => page() === '第 1 / 1 页' && text('缩减后的唯一资料'),
          '新总数与有效页相符');
        check(previous().disabled && next().disabled && jump.disabled &&
          document.documentElement.scrollWidth <= document.documentElement.clientWidth,
          '单页禁用导航且窄屏不溢出');
      } finally { window.fetch = original; }
    """,
    )


@pytest.mark.parametrize(
    ("route", "endpoint", "label"),
    [("memory", "/api/resources/memory", "记忆"), ("learning", "/api/resources/media", "表情")],
)
def test_resource_pagination_clears_failed_reload_and_retries_same_page(
    browser: Browser, route: str, endpoint: str, label: str
) -> None:
    browser.open(route, 390, 740)
    args = json.dumps({"route": route, "endpoint": endpoint, "prefix": f"合成{label}"})
    _run(
        browser,
        "const {route, endpoint, prefix} = " + args + ";"
        """
      const next = () => button('下一页');
      const input = () => find('input[type=search]');
      const go = name => document.querySelector(`.nav-item[data-page="${name}"]`).click();
      const applied = prefix + '0';
      const draft = '合成草稿尚未提交';
      if (route === 'learning') {
        await waitFor(() => find('[data-learning-tab="emoji"]'), '学习页已打开');
        click('[data-learning-tab="emoji"]');
      }
      await waitFor(() => innerWidth === 390 && innerHeight === 740 && next()?.disabled === false,
        '窄屏列表加载');
      input().value = applied;
      input().form.requestSubmit();
      await waitFor(() => text(prefix + '000') && next()?.disabled === false, '已提交筛选');
      press('下一页');
      await waitFor(() => page()?.startsWith('第 2 /') && next()?.disabled === false,
        '非末尾第二页');
      input().value = draft;
      const original = window.fetch;
      const pending = [];
      window.fetch = (url, options) => {
        const parsed = new URL(url, location.href);
        if (parsed.pathname !== endpoint) return original(url, options);
        if (route === 'memory' && parsed.searchParams.get('q') === applied &&
          parsed.searchParams.get('offset') !== parsed.searchParams.get('limit')) {
          return original(url, options);
        }
        return new Promise(resolve => pending.push({params:parsed.searchParams,
          respond:response => resolve(response ?? original(url, options))}));
      };
      const reload = async index => {
        go(route === 'memory' ? 'learning' : 'memory');
        if (route === 'memory') clearPageCache('memory:');
        go(route);
        await waitFor(() => pending[index], '返回后重新查询');
        check(page() === '读取中…' && next().disabled && button('上一页').disabled,
          '等待时禁用分页');
        const request = pending[index];
        check(request.params.get('q') === applied && Number(request.params.get('offset')) > 0,
          '返回读取已提交筛选的第二页');
        const status = route === 'memory' && index > 0 ? 403 : 503;
        request.respond(Response.json({detail:'合成列表错误'}, {status}));
        await waitFor(() => button('重试') && text('读取失败'), '明确显示读取失败和重试');
        const pager = root().querySelector('.resource-pagination');
        check(!page() && [...pager.querySelectorAll('button')].every(control => control.disabled),
          '失败后不得展示旧总页数或启用翻页');
        check(!text(prefix) && !text('没有符合条件的记录') && input().value === draft,
          '失败不装作空结果，也不改草稿');
        press('重试');
        await waitFor(() => pending[index + 1], '重试发出同一页读取');
        const retry = pending[index + 1];
        check(retry.params.toString() === request.params.toString(), '重试沿用页码及已提交筛选');
        return retry;
      };
      try {
        const retry = await reload(0);
        retry.respond();
        const expected = Math.ceil(100 / Number(retry.params.get('limit')));
        await waitFor(() => page() === `第 2 / ${expected} 页` && text(prefix) &&
          !button('上一页').disabled && !next().disabled, '重试后恢复第二页及正确总数');
        check(input().value === draft, '重试成功不改草稿');

        const late = await reload(2);
        input().value = prefix + '002';
        input().form.requestSubmit();
        await waitFor(() => pending[4], '新筛选提交后重新读取');
        check(pending[4].params.get('offset') === '0', '新筛选从第一页查询');
        input().value = '另一段合成草稿';
        pending[4].respond();
        await waitFor(() => page() === '第 1 / 1 页' && text(prefix + '002'), '新筛选的一条结果');
        late.respond(Response.json({enabled:true,total:320,items:[{
          entry_id:'old-page', text:'迟到的旧页', media_kind:'emoji', is_registered:true,
        }],next_offset:100}));
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        check(page() === '第 1 / 1 页' && text(prefix + '002') && !text('迟到的旧页') &&
          input().value === '另一段合成草稿',
          '晚到的旧页不改变当前页、资料或草稿');
      } finally { window.fetch = original; }
    """,
    )


def test_memory_fact_identifiers_only_in_detail(browser: Browser) -> None:
    browser.open("memory", 1280, 900)
    _run(
        browser,
        """
      await waitFor(() => find('#memory-result .memory-card'), '合成长期记忆已加载');
      const hash = 'A3f1'.repeat(16);
      const original = window.fetch;
      const names = [hash, 'a'.repeat(31), 'g'.repeat(32), '合成发送者', ''];
      const form = document.querySelector('#memory-search');
      const source = {instance:'fixture', role:'memory', table:'fact_claims', key:'one'};
      let row;
      window.fetch = (url, options) => {
        const path = new URL(url, location.href).pathname;
        if (path === '/api/resources/memory') {
          return Promise.resolve(Response.json({enabled:true, total:1, items:[row]}));
        }
        if (path === '/api/resources/memory/facts/detail') {
          return Promise.resolve(Response.json({text:row.text, status:'active', source}));
        }
        return original(url, options);
      };
      const show = async (kind, table, actor, number) => {
        row = {kind, labels:[table], source:{...source, table}, actor_label:actor,
          record_id:number, text:number === 2 ? hash : '正文保留 ' + hash, status:'active'};
        form.elements.q.value = '合成查询' + number;
        form.requestSubmit();
        const summary = number === 2 ? '没有证据的事实' : row.text;
        await waitFor(() => find('.memory-card-summary')?.textContent === summary &&
          find('#memory-result').getAttribute('aria-busy') === 'false', '新事实已加载');
        const title = find('.memory-card-title');
        check(title.textContent === (actor === hash || !actor ? '事实' : actor), '标题范围');
        title.click();
        const dialog = document.querySelector('#editor-dialog');
        await waitFor(() => dialog.open && dialog.querySelector('.memory-detail'), '详情已就绪');
        const identifier = [...dialog.querySelectorAll('p')]
          .find(field => field.querySelector('strong')?.textContent === '事实标识：');
        if (table === 'paragraphs') check(!identifier, '段落没有事实标识');
        else check(identifier?.textContent === '事实标识：' + (actor === hash ? hash + ' · ' : '') +
          '#' + number, '保留隐藏的完整哈希和记录编号');
        dialog.close();
      };
      try {
        for (const [index, actor] of names.entries()) {
          await show(index === 0 ? 'summary' : 'history', 'fact_claims', actor, index + 1);
        }
        await show('history', 'paragraphs', '合成段落', 10);
      } finally { window.fetch = original; }
    """,
    )


@pytest.mark.parametrize(("width", "height"), [(375, 812), (1280, 900)])
@pytest.mark.parametrize(("theme", "motion"), [("dark", "reduce"), ("light", "no-preference")])
def test_memory_paging_preserves_visible_records_and_geometry(
    browser: Browser, width: int, height: int, theme: str, motion: str
) -> None:
    _open_uncached_memory(browser, width, height)
    browser.command(
        "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": motion}]
    )
    _run(
        browser,
        f"document.documentElement.dataset.theme = '{theme}';"
        """
      await waitFor(() => find('#memory-result .memory-card'), '合成文字记录已加载');
      await document.fonts.ready;
      await Promise.all(root().getAnimations().map(animation => animation.finished));
      const frames = () => new Promise(done =>
        requestAnimationFrame(() => requestAnimationFrame(done)));
      await frames();
      const list = find('#memory-result');
      const outer = root(), pager = find('.resource-pagination');
      outer.scrollTop = 120;
      const geometry = () => [list.offsetHeight, pager.getBoundingClientRect().top,
        outer.scrollTop];
      const initial = geometry();
      check(initial[2] === Math.min(120, outer.scrollHeight - outer.clientHeight) &&
        (innerWidth > 820 || initial[2] > 0), '桌面原位，窄屏有非零外层滚动位置');
      const stable = () => check(geometry().every((value, index) =>
        Math.abs(value - initial[index]) < 1),
        `列表高度/分页条/外层滚动：${geometry()} 原值：${initial}`);
      const original = window.fetch, requests = [];
      window.fetch = (url, options) => {
        const path = new URL(url, location.href);
        if (path.pathname !== '/api/resources/memory') return original(url, options);
        return new Promise(resolve => requests.push({params:path.searchParams, resolve}));
      };
      try {
        const first = list.firstElementChild;
        const answer = (index, text) => requests[index].resolve(Response.json({
          enabled:true, total:100,
          counts:{paragraphs:100}, items:[{text, source:{table:'paragraphs'}}]}));
        press('下一页');
        check(list.inert && list.getAttribute('aria-busy') === 'true' &&
          first.parentElement === list &&
          !button('上一页').disabled && !button('下一页').disabled, '留旧记录、锁列表、不锁分页');
        stable();
        const jump = pager.querySelector('input');
        const go = value => {
          jump.value = value;
          jump.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', cancelable:true}));
        };
        go('4');
        const params = requests[1].params;
        check(Number(params.get('offset')) === 3 * Number(params.get('limit')),
          '乱序跳页的最新意图');
        requests[1].resolve(Response.json({detail:'合成暂时失败'}, {status:503}));
        await waitFor(() => button('重试'), '失败提示可重试');
        answer(0, '迟到的第二页'); await frames();
        check(first.parentElement === list && first.inert && text('第 4 页读取失败') &&
          !text('迟到的第二页') && !jump.disabled, '失败保留原记录，乱序返回不覆盖');
        stable();
        press('重试');
        check(requests[1].params.toString() === requests[2].params.toString(), '只重试失败页');
        answer(2, '合成第四页');
        await waitFor(() => text('合成第四页'), '恢复正确记录'); await frames();
        check(!first.isConnected && !list.inert && !list.scrollTop && !button('重试') &&
          !list.getAnimations({subtree:true}).length && !root().getAnimations().length,
          '完成后恢复交互和内层滚动，无列表或页面入场动画');
        stable();
        go('1');
        check(requests.length === 3 && !list.inert && text('合成记忆000'), '第一页缓存立即渲染');
        stable();
        const form = document.querySelector('#memory-search');
        const counts = document.querySelector('#memory-counts');
        form.elements.q.value = '合成新搜索'; form.elements.type.value = 'paragraphs';
        form.requestSubmit();
        check(!text('合成记忆000') && requests[3].params.get('q') === '合成新搜索' &&
          requests[3].params.get('category') === 'paragraphs' && !counts.textContent,
          '新查询不暴露前一个来源或其计数');
        answer(3, '新搜索的结果'); await waitFor(() => text('新搜索的结果'), '新筛选已加载');
        stable();
        press('下一页');
        check(counts.textContent === '段落 100', '同源翻页保留计数');
        requests[4].resolve(Response.json({detail:'合成失权'}, {status:403}));
        await waitFor(() => button('重试') && !text('新搜索的结果'), '授权失效时清除旧内容');
        check(!counts.textContent, '失权后也清除旧计数');
        form.requestSubmit();
        check(requests.length === 6 && !text('新搜索的结果'), '授权失败不能再次命中旧首页缓存');
        answer(5, '重新授权的第一页'); await waitFor(() => text('重新授权的第一页'), '权限恢复');
      } finally { window.fetch = original; }
    """,
    )


def test_profile_pager_remeasures_without_clearing_previous_records(browser: Browser) -> None:
    browser.open("memory", 375, 812)
    _run(
        browser,
        """
      await waitFor(() => find('#memory-result .memory-card'), '首次合成查询就绪');
      click('[data-memory-query=profiles]');
      const list = find('#profiles-result');
      await waitFor(() => list.children.length && !list.inert, '合成人物画像已加载');
      const original = window.fetch, requests = [];
      window.fetch = (url, options) => {
        const path = new URL(url, location.href);
        if (path.pathname !== '/api/resources/profiles') return original(url, options);
        return new Promise(resolve => requests.push({params:path.searchParams, resolve}));
      };
      try {
        const first = list.firstElementChild;
        list.style.height = '104px';
        await waitFor(() => requests.length === 1, '容量变化时触发一次重查');
        check(list.inert && first.isConnected && requests[0].params.get('limit') === '1' &&
          requests[0].params.get('offset') === '0', '容量变化保留旧记录，重新读取第一页');
        requests[0].resolve(Response.json({enabled:true, total:10, items:[{
          record:{name:'容量调整后的画像', instance:'browser-fixture'}, person_id:1}]}));
        await waitFor(() => list.textContent.includes('容量调整后的画像') && !list.inert,
          '新容量生效');
        check(!first.isConnected && page() === '第 1 / 10 页', '替换旧节点并更新页数');
      } finally { window.fetch = original; }
    """,
    )


def test_memory_inspection_shows_counts_and_limits(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '文字记忆有查询结果');
      press('记忆检修');
      press('只读检修');
      const dialog = document.querySelector('#editor-dialog');
      await waitFor(() => dialog.open && dialog.innerText.includes('维护停用：1 条'), '检修分项');
      check(dialog.innerText.includes('已检查 3 条') && dialog.innerText.includes('已移除：0 条') &&
        dialog.innerText.includes('可见标签不一致：1 条'), '显示已检查与各项计数');
      check(dialog.innerText.includes('原件缺失未检查') &&
        dialog.innerText.includes('零异常不代表全库完整'), '显示报告边界');
      check(!dialog.innerText.includes('合成记忆000'), '报告不显示原件正文');
      document.querySelector('#editor-close').click();
      check(!dialog.open && button('维护文字记录'), '关闭报告仍在记忆检修');
      press('维护文字记录');
      await waitFor(() => text('合成记忆000'), '返回原文字查询');
    """,
    )


def test_memory_workbench_preserves_query_page_and_drafts_on_narrow_screen(
    browser: Browser,
) -> None:
    _open_uncached_memory(browser, 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '记忆查询就绪');
      const tabs = find('[aria-label="长期记忆工作台"]');
      const names = nodes => [...nodes].map(node => node.textContent).join('|');
      check(names(tabs.querySelectorAll(':scope > button')) === '记忆查询|图片记忆|记忆流|导入导出',
        '工作台导航顺序');
      check(names(tabs.querySelectorAll('[aria-label="记忆维护"] button')) === '记忆检修|记忆移除',
        '维护操作独立分组');
      check(find('#memory-open-graph').closest('.memory-query-head'),
        '关系图只在查询中');
      check(!find('#memory-search select').querySelector('[value="messages"]'),
        '查询不提供原始消息类别');
      check(!button('只读检修'), '查询不混放检修');
      const search = find('#memory-search [name="q"]');
      const requests = [];
      const fetchOriginal = window.fetch;
      window.fetch = (url, options) => {
        const path = new URL(url, location.origin);
        if (path.pathname === '/api/resources/memory' && options.method === 'GET') {
          requests.push(path.searchParams);
        }
        return fetchOriginal(url, options);
      };
      press('下一页');
      await waitFor(() => page().startsWith('第 2 /') && text('合成记忆') && !text('合成记忆000'),
        '查询第二页就绪');
      const offset = requests.at(-1).get('offset');
      search.value = '未提交的查询草稿';
      press('记忆移除');
      check(text('不永久删除原件') && text('操作记录') && !button('清空'), '明确可逆边界');
      press('选择文字记忆');
      check(document.activeElement === search && search.value === '未提交的查询草稿',
        '快捷入口恢复焦点与草稿');
      await waitFor(() => page().startsWith('第 2 /') && text('合成记忆'), '返回原来的列表页');
      check(requests.at(-1).get('offset') === offset && requests.at(-1).get('q') === '',
        '不应用搜索草稿');
      press('记忆检修');
      press('维护人物画像');
      await waitFor(() => text('合成人物000'), '别名入口通往真实人物记录');
      check(document.activeElement === find('#memory-query-profiles input[type="search"]'),
        '焦点进入人物查询');
      check(root().scrollWidth <= innerWidth, '窄屏不横向溢出');
      press('记忆检修');
      click('a[href="#inbox"]');
      await waitFor(() => root()?.id === 'page-inbox', '原始聊天入口交给平台');
    """,
    )


def test_memory_package_preview_requires_current_file_confirmation_at_390px(
    browser: Browser,
) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        """
      const transferPath = '/api/resources/memory/transfer';
      const requests = [];
      const imports = [];
      const upstreamFetch = window.fetch;
      window.fetch = async (path, options) => {
        if (path === transferPath + '/preview') {
          return new Promise(resolve => requests.push({file:options.body, resolve}));
        }
        if (path === transferPath) {
          imports.push(options.body);
          return Response.json({added:1, skipped:1});
        }
        return upstreamFetch(path, options);
      };
      const summary = (total, counts = {}) => Response.json({version:1, total, counts});
      await waitFor(() => find('[data-memory-tab="transfer"]'), '长期记忆页就绪');
      click('[data-memory-tab="transfer"]');
      const input = find('input[type="file"]');
      const confirm = () => button('确认追加导入');
      const select = (name, body) => {
        const selection = new DataTransfer();
        selection.items.add(new File([body], name));
        input.files = selection.files;
        input.dispatchEvent(new Event('change', {bubbles:true}));
      };
      select('原来的包.jsonl', '第一份文件');
      await waitFor(() => requests.length === 1 && text('正在检视'), '选文件后开始检视');
      check(confirm().disabled && !imports.length, '等待检视时不可导入');
      press('取消');
      requests[0].resolve(summary(99));
      await waitFor(() => text('已取消'), '取消可见');
      check(!input.files.length && confirm().disabled, '取消后清空选件');

      select('拖延的包.jsonl', '第二份文件');
      await waitFor(() => requests.length === 2, '第二份检视开始');
      select('有坏尾的包.jsonl', '第三份文件');
      await waitFor(() => requests.length === 3, '更换文件重新检视');
      requests[2].resolve(Response.json({detail:'记忆包记录数或结束行有误。'}, {status:422}));
      await waitFor(() => text('结束行有误'), '坏包提示');
      requests[1].resolve(summary(77));
      await new Promise(resolve => setTimeout(resolve, 30));
      check(!text('77 条') && !text('99 条') && confirm().disabled, '迟到结果不能覆盖取消或坏包');
      check(imports.length === 0, '没有写请求');

      select('完整的包.jsonl', '确认后必须导入这份文件');
      await waitFor(() => requests.length === 4, '完整包检视开始');
      requests[3].resolve(summary(2, {messages:1, paragraphs:1}));
      await waitFor(() => !confirm().disabled, '检视完成才可确认');
      check(!text('版本 1') && text('文字包共 2 条') && text('不是预计新增') &&
        text('消息 1 条') && text('段落 1 条'), '不显示内部版本，保留分类与计数边界');
      check(document.documentElement.scrollWidth === 390 && !button('下一页'),
        '390 px 无横向溢出或长列表分页');
      check(imports.length === 0, '检视成功也不自动导入');

      select('实际要导入的包.jsonl', '确认使用这一份');
      await waitFor(() => requests.length === 5, '换文件清除已通过的报告');
      check(!text('包内共 2 条') && confirm().disabled, '旧报告不能确认新文件');
      requests[4].resolve(summary(2, {messages:2}));
      await waitFor(() => !confirm().disabled, '新报告可以取消');
      input.dispatchEvent(new Event('cancel'));
      check(confirm().disabled && !input.files.length && !imports.length, '取消文件选择清空确认');

      select('实际要导入的包.jsonl', '确认使用这一份');
      await waitFor(() => requests.length === 6, '再次选择需要重新检视');
      requests[5].resolve(summary(2, {messages:2}));
      await waitFor(() => !confirm().disabled, '确认当前包');
      press('确认追加导入');
      await waitFor(() => text('新增 1 条，跳过相同记录 1 条'), '实际结果与检视计数分开');
      check(imports.length === 1 && imports[0] === requests[5].file &&
        await imports[0].text() === '确认使用这一份', '只上传刚通过检视的文件');
      check(confirm().disabled && !input.files.length, '成功后不能再次确认旧包');
    """,
    )


@pytest.mark.browser
def test_memory_package_browser_confirm_uses_real_transfer(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    source = MemoryIndex(tmp_path / "source.db", rig.timeline, rig.clock)
    target = MemoryIndex(tmp_path / "aureus.db", rig.timeline, rig.clock)
    original = HistoricalMemory(MemorySource("test", "memory", "episodes", (1,)), "合成原件")
    source.open()
    target.open()
    try:
        set_password(rig)
        source.publish([original])
        package = BytesIO()
        source.export_archive(package)
        payload = json.dumps(package.getvalue().decode("utf-8"))
        app = create_app(
            config=rig.config,
            auth=rig.auth,
            sessions=rig.sessions,
            channel=WebChannel(FakeHeartbeat()),
            timeline=rig.timeline,
            resource_memory=target,
        )
        with (
            TestClient(app) as client,
            TemporaryDirectory(prefix="aureus-package-chrome-") as directory,
            _open_browser(Path(directory), client) as browser_instance,
        ):
            client.cookies.set(SESSION_COOKIE, rig.sessions.create())
            browser_instance.open("memory", 390, 740)
            _run(
                browser_instance,
                f"""
              await waitFor(() => find('[data-memory-tab="transfer"]'), '长期记忆页');
              click('[data-memory-tab="transfer"]');
              const input = find('input[type="file"]');
              const selection = new DataTransfer();
              selection.items.add(new File([{payload}], '合成记忆包.jsonl'));
              input.files = selection.files;
              input.dispatchEvent(new Event('change', {{bubbles:true}}));
              await waitFor(() => text('情景记忆 1 条'), '真实检视接口回报');
              check(!text('合成原件'), '不回显正文');
            """,
            )
            assert target.get_history(original.source) is None
            _run(
                browser_instance,
                """
              press('确认追加导入');
              await waitFor(() => text('新增 1 条，跳过相同记录 0 条'), '真实导入结果');
            """,
            )
            assert target.get_history(original.source) == original
    finally:
        target.close()
        source.close()
        rig.close()


def test_memory_batch_remove_and_restore(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      const list = () => find('#memory-result');
      const boxes = () => [...list().querySelectorAll('input[type="checkbox"]')];
      const toggle = () => find('#memory-toggle-removed');
      const writes = [];
      const fetchOriginal = window.fetch;
      window.fetch = (url, options) => {
        if (url === '/api/resources/memory/batch' && options?.method === 'PATCH') {
          writes.push(JSON.parse(options.body));
        }
        return fetchOriginal(url, options);
      };
      await waitFor(() => text('合成记忆000'), '文字记忆初始查询');
      const dialog = document.querySelector('#editor-dialog');
      const dialogButton = label => [...dialog.querySelectorAll('button')]
        .find(node => node.textContent.trim() === label);
      find('#memory-search [name="q"]').value = '合成批量';
      click('#memory-search [name="disabled"]');
      await waitFor(() => text('合成批量000') && !button('下一页').disabled, '筛出多页的批量用例');
      const pages = Number(page().match(/\/ (\d+)/)[1]);
      check(pages > 1, '批量场景有多页');
      boxes()[0].click();
      check(!toggle().disabled, '本页勾选后可批量移除');
      for (let target = 2; target <= pages; target++) {
        press('下一页');
        await waitFor(() => page() === `第 ${target} / ${pages} 页`, '到达下一页');
        check(toggle().disabled && boxes().every(box => !box.checked), '翻页清空上一页的选择');
      }
      const selected = boxes().map(box => box.closest('.memory-card')
        .querySelector('.memory-card-summary').textContent.trim());
      const targets = selected.map(title => {
        const number = Number(title.slice(-3));
        return {kind: number % 2 ? 'history' : 'live', entry_id: Math.floor(number / 2) + 1};
      });
      click('#memory-select-all');
      toggle().click();
      check(dialog.open && dialog.innerText.includes(`本页选中的 ${selected.length} 条文字记忆`),
        '二次确认展示本页影响范围和实际条数');
      dialogButton('取消').click();
      check(!dialog.open && writes.length === 0 && boxes().every(box => box.checked), '取消不写入');
      toggle().click();
      dialogButton('确认移除').click();
      await waitFor(() => page() === `第 ${pages - 1} / ${pages - 1} 页` && !dialog.open,
        '整个末页被移除，退回新末页、重新计算页数');
      check(JSON.stringify(writes) === JSON.stringify([{removed:true, targets}]),
        '仅提交本页选中类型及编号');
      check(!selected.some(title => text(title)), '移除记录不在普通文字列表');
      click('#memory-search [name="removed"]');
      await waitFor(() => [...list().querySelectorAll('.memory-card.is-removed')].some(card =>
        card.querySelector('.memory-card-summary').textContent === '合成批量014' &&
        card.querySelector('.memory-card-status').textContent === '已移除') &&
        page() === '第 1 / 1 页', '查看已移除');
      check(boxes().length === selected.length && find('#memory-correct').disabled,
        '只显示移除的记录');
      click('#memory-select-all');
      toggle().click();
      check(dialog.innerText.includes('不会启用原已停用'), '恢复确认说明原停用状态不变');
      dialogButton('确认恢复').click();
      await waitFor(() => page() === '第 0 / 0 页' && !dialog.open, '回收列表清空');
      check(JSON.stringify(writes[1]) === JSON.stringify({removed:false, targets}),
        '恢复同一批原件');
      click('#memory-search [name="removed"]');
      await waitFor(() => page() === `第 1 / ${pages} 页`, '恢复后总页数还原');
      for (let target = 2; target <= pages; target++) {
        press('下一页');
        await waitFor(() => page() === `第 ${target} / ${pages} 页`, '返回恢复过的末页');
      }
      const restored = [...list().querySelectorAll('.memory-card')].find(card =>
        card.querySelector('.memory-card-summary').textContent === '合成批量014');
      check(restored.querySelector('.memory-card-status').textContent === '未参与召回',
        '移除后恢复仍保留原召回状态');
      restored.querySelector('.memory-card-title').click();
      check(dialog.open && dialog.innerText.includes('恢复召回'), '恢复移除不启用原停用记录');
    """,
    )


def test_memory_operations_show_states_and_paginate_at_390px(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '文字记忆初始查询');
      let mode = 'empty', pageSize = 0;
      const realFetch = window.fetch;
      window.fetch = (resource, options) => {
        const url = new URL(resource, location.origin);
        if (url.pathname !== '/api/resources/memory/operations') {
          return realFetch(resource, options);
        }
        const offset = Number(url.searchParams.get('offset'));
        const limit = Number(url.searchParams.get('limit'));
        if (mode === 'error') {
          return Promise.resolve(Response.json({detail:'暂时无法读取'}, {status:503}));
        }
        const total = mode === 'records' ? limit * 2 + 1 : 0;
        pageSize = limit;
        const length = Math.min(limit, Math.max(0, total - offset));
        const items = Array.from({length}, (_, index) => ({
          kind:(offset + index) % 2 ? 'remove' : 'restore', changed:offset + index + 1,
          occurred_at:'2026-11-23T00:00:00Z',
        }));
        return Promise.resolve(Response.json({enabled:mode !== 'disabled', total, items,
          next_offset:offset + limit < total ? offset + limit : null}));
      };
      press('记忆移除');
      await waitFor(() => text('没有可见的移除或恢复记录') && page() === '第 0 / 0 页', '空态');
      press('记忆查询');
      mode = 'disabled';
      clearPageCache('memory-operations:');
      press('记忆移除');
      await waitFor(() => text('此功能当前关闭'), '关闭状态');
      press('记忆查询');
      mode = 'error';
      clearPageCache('memory-operations:');
      press('记忆移除');
      await waitFor(() => text('读取失败') && button('重试'), '读取失败不伪装成空态');
      mode = 'records';
      press('重试');
      await waitFor(() => page() === '第 1 / 3 页' && text('恢复 1 条') && text('移除 2 条'),
        '展示操作和总页数');
      const time = find('#memory-operations-result time');
      check(time.dateTime === '2026-11-23T00:00:00Z' && time.textContent.includes('2026年'),
        '显示实际时间');
      check(root().scrollWidth <= innerWidth && innerWidth === 390, '窄屏不横向溢出');
      press('下一页');
      await waitFor(() => page() === '第 2 / 3 页', '第二页');
      press('下一页');
      await waitFor(() => page() === '第 3 / 3 页' && text(`恢复 ${pageSize * 2 + 1} 条`),
        '末页实际条数');
      check(button('下一页').disabled && !button('上一页').disabled, '末页按钮状态');
      press('上一页');
      await waitFor(() => page() === '第 2 / 3 页', '返回上一页');
    """,
    )


def test_memory_graph_pages_and_discards_stale_results_at_390px(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '文字记忆初始查询');
      const path = '/api/resources/memory/graph';
      const entity = index => ({kind:'entity', source:`["合成","memory","entities",[${index}]]`,
        name:`合成图谱实体${index}`, evidence:[]});
      const sameName = {...entity(2), name:entity(1).name};
      const link = (index, predicate, subject, object) => ({kind:'relation',
        source:`["合成","memory","relations",[${index}]]`, subject, object, predicate,
        confidence:0.7, evidence:[]});
      const relation = link(1, '观察', entity(0), entity(1));
      const parallel = link(2, '<b>帮助</b>', entity(0), entity(1));
      const loop = link(3, '复盘', entity(1), entity(1));
      const records = [entity(0), entity(1), sameName, relation, parallel, loop];
      let granted = true, size = 0, delay = '', resume;
      const realFetch = window.fetch;
      window.fetch = (resource, options) => {
        const url = new URL(resource, location.origin);
        if (![path, path + '/access', path + '/detail'].includes(url.pathname)) {
          return realFetch(resource, options);
        }
        const params = url.searchParams;
        let result, status = 200;
        if (url.pathname.endsWith('/access')) {
          result = {};
        } else if (url.pathname.endsWith('/detail')) {
          const item = granted && records.find(item => item.source === params.get('source'));
          result = item || {detail:'找不到这条图谱资料。'};
          status = item ? 200 : 404;
        } else {
          const offset = Number(params.get('offset'));
          size = Number(params.get('limit'));
          const neighbor = params.has('neighbor_of');
          const total = !granted || params.get('q') ? 0 : neighbor ? 1 : size * 2 + 1;
          result = {covered:granted, total,
            next_offset:offset + size < total ? offset + size : null,
            items:Array.from({length:Math.max(0, Math.min(size, total - offset))},
              (_, index) => neighbor ? relation : records[offset + index] ?? entity(offset + index)
            )};
        }
        const response = Response.json(result, {
          status, headers:{'X-Aureus-Graph-Revision':granted ? 'open' : 'closed'},
        });
        if (delay === url.pathname) {
          delay = '';
          return new Promise(resolve => { resume = () => resolve(response); });
        }
        return Promise.resolve(response);
      };
      await waitFor(() => button('关系图'), '记忆查询入口就绪');
      press('关系图');
      await waitFor(() => page() === '第 1 / 3 页' && text('合成图谱实体0'), '首屏图谱');
      check(text(`共 ${size * 2 + 1} 项可见资料`), '只显示可见总数');
      const panel = find('#memory-panel-graph');
      check(innerWidth === 390 && root().scrollWidth <= innerWidth, '窄屏不横向溢出');
      const canvas = panel.querySelector('.memory-graph-viewport svg');
      const graphNodes = [...canvas.querySelectorAll('.memory-graph-node')];
      const graphEdges = [...canvas.querySelectorAll('.memory-graph-edge')];
      check(graphNodes.length === size - 3 && graphEdges.length === 3, '保留孤点、自环和不同谓词');
      const identities = graphNodes.filter(node =>
        node.getAttribute('aria-label').includes('合成图谱实体1（'));
      check(identities.length === 2 && identities.every(node => node.tabIndex === 0),
        '同名实体分别可定位');
      check(new Set(graphEdges.map(edge =>
        edge.querySelector('path').getAttribute('d'))).size === 3,
        '平行边和自环路径不同');
      check(graphEdges.every(edge => edge.querySelector('path').hasAttribute('marker-end')),
        '每条边标出方向');
      identities[0].focus();
      check(graphEdges.some(edge => edge.classList.contains('is-neighbor'))
        && graphNodes.some(node => node.classList.contains('is-muted')), '键盘定位会突出邻接');
      const helping = graphEdges.find(edge =>
        edge.getAttribute('aria-label').includes('<b>帮助</b>'));
      helping.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'}));
      await waitFor(() => document.querySelector('#editor-dialog').open, '键盘打开具体关系详情');
      check(document.querySelector('[data-graph-detail]').textContent.includes('<b>帮助</b>')
        && !document.querySelector('[data-graph-detail] b'), '关系谓词按文本显示');
      document.querySelector('#editor-dialog').close();
      const originalWidth = canvas.style.width;
      press('放大');
      check(canvas.style.width !== originalWidth, '可缩放');
      press('复位');
      check(canvas.style.width === originalWidth, '可复位');
      press('隐藏关系图');
      check(!canvas.getClientRects().length && panel.querySelector('.resource-record'),
        '不用图也能浏览');
      press('显示关系图');
      const height = panel.scrollHeight;
      delay = path;
      press('下一页');
      await waitFor(() => resume, '延迟第二页');
      const oldPage = resume;
      resume = null;
      const jump = panel.querySelector('.resource-page-jump');
      jump.value = '3';
      jump.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'}));
      await waitFor(() => page() === '第 3 / 3 页', '末页');
      check(button('下一页').disabled && panel.scrollHeight <= height + 1, '末页不接成长列表');
      oldPage();
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      check(page() === '第 3 / 3 页' && !text(`合成图谱实体${size}`), '较早页不得覆盖跳页结果');
      press('刷新');
      await waitFor(() => text('合成图谱实体0'), '刷新回到第一页');
      click('button[aria-label^="实体 · 合成图谱实体0 · 来源："]');
      await waitFor(() => document.querySelector('#editor-dialog').open, '显示获准详情');
      document.querySelector('[data-graph-detail] button').click();
      await waitFor(() => text('合成图谱实体0 → 观察 → 合成图谱实体1'), '单跳保留方向');
      press('返回全部图谱');
      await waitFor(() => text('合成图谱实体0'), '返回实体列表');
      find('#memory-panel-graph input[type=search]').value = '没有命中';
      press('查询');
      await waitFor(() => text('没有符合条件的图谱资料') && page() === '第 0 / 0 页',
        '有覆盖零命中');
      find('#memory-panel-graph input[type=search]').value = '';
      press('查询');
      await waitFor(() => text('合成图谱实体0'), '恢复全量浏览');
      delay = path + '/detail';
      click('button[aria-label^="实体 · 合成图谱实体0 · 来源："]');
      await waitFor(() => resume, '详情正在返回');
      const oldDetail = resume;
      resume = null;
      delay = path;
      press('刷新');
      await waitFor(() => resume, '列表正在返回');
      const oldList = resume;
      granted = false;
      press('文字记录');
      await waitFor(() => text('合成记忆000'), '离开图谱');
      press('关系图');
      await waitFor(() => text('当前没有获准的图谱资料'), '撤权后无覆盖');
      oldDetail();
      oldList();
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      check(!panel.textContent.includes('合成图谱实体'), '迟到列表不得重现旧资料');
      check(!document.querySelector('#editor-dialog').open, '迟到详情不得重开对话框');
      check(text('当前没有获准的图谱资料') && page() === '第 0 / 0 页', '撤权后保留正确空态');
      check(!canvas.childElementCount, '撤权清除 SVG 节点和边');
      granted = true;
      press('刷新');
      await waitFor(() => canvas.querySelector('.memory-graph-node'), '重新查询获准图谱');
      click('button[aria-label^="实体 · 合成图谱实体0 · 来源："]');
      await waitFor(() => document.querySelector('#editor-dialog').open, '撤权前已有详情');
      granted = false;
      window.dispatchEvent(new Event('focus'));
      await waitFor(() => text('当前没有获准的图谱资料'), '活动图谱遇到授权变化');
      check(!canvas.childElementCount && !document.querySelector('#editor-dialog').open,
        '撤权清除当前画布和详情');
    """,
    )


def test_memory_graph_drag_selects_node_and_opens_its_detail_at_390px(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '文字记忆初始查询');
      const path = '/api/resources/memory/graph';
      const entity = index => ({kind:'entity', source:`["合成","memory","entities",[${index}]]`,
        name:'同名拖动实体', evidence:[]});
      const link = (index, predicate) => ({kind:'relation',
        source:`["合成","memory","relations",[${index}]]`, subject:entity(0), object:entity(1),
        predicate, confidence:0.5, evidence:[]});
      const records = [entity(0), entity(1), link(1, '合成谓词甲'), link(2, '合成谓词乙')];
      window.graphDetails = [];
      const realFetch = window.fetch;
      window.fetch = (resource, options) => {
        const url = new URL(resource, location.origin);
        const headers = {'X-Aureus-Graph-Revision':'open'};
        if (url.pathname === path + '/access') return Promise.resolve(Response.json({}, {headers}));
        if (url.pathname === path + '/detail') {
          const source = url.searchParams.get('source');
          window.graphDetails.push(source);
          const item = records.find(item => item.source === source);
          return Promise.resolve(Response.json(item, {headers}));
        }
        if (url.pathname === path) {
          return Promise.resolve(Response.json({covered:true, items:records,
            total:records.length, next_offset:null}, {headers}));
        }
        return realFetch(resource, options);
      };
      press('关系图');
      await waitFor(() => find('.memory-graph-node'), '图谱绘出');
      const canvas = find('#memory-panel-graph .memory-graph-viewport svg');
      const edges = [...canvas.querySelectorAll('.memory-graph-edge')];
      for (const predicate of ['合成谓词甲', '合成谓词乙']) {
        edges.find(edge => edge.getAttribute('aria-label').includes(predicate))
          .dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'}));
        await waitFor(() => document.querySelector('[data-graph-detail]')?.textContent
          .includes(predicate), '同一有向端点的每个谓词都能单独打开');
        document.querySelector('#editor-dialog').close();
      }
      const target = canvas.querySelectorAll('.memory-graph-node')[1];
      target.scrollIntoView({block:'center', inline:'center'});
      window.graphDrag = {before:target.getAttribute('transform')};
    """,
    )
    box = browser.evaluate(
        "(() => { const rect = document.querySelectorAll('.page.active .memory-graph-node')[1]"
        ".querySelector('circle').getBoundingClientRect();"
        " return [rect.x + rect.width / 2, rect.y + rect.height / 2]; })()"
    )
    assert isinstance(box, list)
    x, y = box
    for event_type, offset in (("mousePressed", 0), ("mouseMoved", 30), ("mouseReleased", 30)):
        browser.command(
            "Input.dispatchMouseEvent",
            type=event_type,
            x=x + offset,
            y=y + offset,
            button="left",
            buttons=0 if event_type == "mouseReleased" else 1,
            clickCount=1,
        )
    _run(
        browser,
        r"""
      const nodes = [...find('#memory-panel-graph svg').querySelectorAll('.memory-graph-node')];
      const target = nodes[1];
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      check(target.getAttribute('transform') !== window.graphDrag.before, '拖动改变节点位置');
      check(document.activeElement === target && target.classList.contains('is-selected'),
        '拖动结束选中并聚焦该节点');
      check(!document.querySelector('#editor-dialog').open && window.graphDetails.length === 2,
        '拖动本身不误开详情');
      target.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter'}));
      await waitFor(() => document.querySelector('#editor-dialog').open, '拖选后打开详情');
      check(window.graphDetails.at(-1) === '["合成","memory","entities",[1]]',
        '同名实体中打开的正是被拖选的那个');
      document.querySelector('#editor-dialog').close();
      press('复位');
      check(target.getAttribute('transform') === window.graphDrag.before
        && !nodes.some(node => node.classList.contains('is-selected')), '复位回到全图初始布局');
    """,
    )


def test_memory_graph_grant_editor_and_late_response_at_390px(browser: Browser) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('合成记忆000'), '记忆初始查询');
      const path = '/api/resources/memory/graph';
      const endpoint = path + '/grants';
      const source = '["合成","memory","entities",[1]]';
      const item = {kind:'entity', source, name:'获准合成节点', evidence:[]};
      const realFetch = window.fetch;
      let categories = [], generation = 0, pauseDetail = false, releaseDetail, releaseRevoke;
      let pausePage = false, releasePage;
      window.fetch = (resource, options) => {
        const {pathname} = new URL(resource, location.origin);
        if (pathname === endpoint) {
          const batch = {batch_id:'batch', instance:'<b>合成批次</b>', categories};
          return Promise.resolve(Response.json({enabled:true, items:[batch]}));
        }
        if (pathname === endpoint + '/batch') {
          const body = JSON.parse(options.body);
          check(body.password === 'synthetic', '写操作提交复验密码');
          check(Object.keys(body).length === 2, '不提交节点或名称');
          const apply = () => {
            categories = body.categories;
            generation++;
            return Response.json({});
          };
          if (body.categories.length) return Promise.resolve(apply());
          return new Promise(resolve => { releaseRevoke = () => resolve(apply()); });
        }
        const headers = {'X-Aureus-Graph-Revision':String(generation)};
        const covered = categories.includes('entities');
        if (pathname === path) {
          const result = {
            covered, items:covered ? [item] : [], total:Number(covered), next_offset:null,
          };
          const response = Response.json(result, {headers});
          if (pausePage) return new Promise(resolve => { releasePage = () => resolve(response); });
          return Promise.resolve(response);
        }
        if (pathname === path + '/access') return Promise.resolve(Response.json({}, {headers}));
        if (pathname === path + '/detail') {
          const response = Response.json(item, {headers});
          if (pauseDetail) {
            return new Promise(resolve => { releaseDetail = () => resolve(response); });
          }
          return Promise.resolve(response);
        }
        return realFetch(resource, options);
      };
      await waitFor(() => button('关系图'), '记忆查询入口就绪');
      press('关系图');
      await waitFor(() => text('当前没有获准的图谱资料'), '关闭态不显示图');
      const panel = find('#memory-panel-graph');
      check(!panel.querySelector('.memory-graph-node, .memory-graph-edge'), '空授权不绘制任何节点');
      panel.querySelector('summary').click();
      await waitFor(() => button('保存展示授权'), '真实管理表单');
      const legend = panel.querySelector('legend');
      check(legend.textContent === '<b>合成批次</b>' && !legend.querySelector('b'),
        '批次名是纯文本');
      check(!panel.querySelector('input[type=checkbox]:checked'), '各类授权默认不勾选');
      panel.querySelector('input[value=entities]').click();
      panel.querySelector('input[type=password]').value = 'synthetic';
      press('保存展示授权');
      const canRevoke = () => button('撤回本批授权') && !button('撤回本批授权').disabled;
      await waitFor(() => text('获准合成节点') && canRevoke(), '保存后查询新的范围');
      check(!panel.querySelector('input[type=password]').value, '成功后清除密码');
      check(root().scrollWidth <= innerWidth, '展开管理操作后窄屏不溢出');

      pauseDetail = true;
      click('button[aria-label^="实体 · 获准合成节点 · 来源："]');
      await waitFor(() => releaseDetail, '旧详情尚在途中');
      panel.querySelector('input[type=password]').value = 'synthetic';
      press('撤回本批授权');
      await waitFor(() => releaseRevoke, '撤权请求在途');
      check(!text('获准合成节点') && !panel.querySelector('.memory-graph-node'),
        '撤回开始即移除旧图');
      releaseDetail();
      releaseRevoke();
      await waitFor(() => text('当前没有获准的图谱资料'), '撤回后不显示旧图');
      check(!document.querySelector('#editor-dialog').open && !text('获准合成节点'),
        '迟到详情不能重开');

      categories = ['entities'];
      generation++;
      pausePage = true;
      press('刷新');
      await waitFor(() => releasePage, '另一会话撤回前，旧列表已从服务端返回');
      categories = [];
      generation++;
      pausePage = false;
      releasePage();
      await waitFor(() => text('读取失败'), '活动页复核后丢弃旧列表');
      check(!text('获准合成节点') && !panel.querySelector('.memory-graph-node'),
        '不得渲染失效范围');
    """,
    )


CLUSTER_WORKBENCH = r"""
      await waitFor(() => root()?.id === 'page-learning' &&
        document.querySelector('#learning-workbench-host')?.shadowRoot, '内联学习页就绪');
      const shadow = document.querySelector('#learning-workbench-host').shadowRoot;
      const workbench = shadow.getElementById('root');
      const within = (selector, parent = shadow) =>
        [...(parent?.querySelectorAll(selector) ?? [])].filter(visible);
      const named = (label, parent = shadow) => within('button', parent)
        .find(node => (node.getAttribute('aria-label') || node.textContent.trim()) === label);
      const activateTab = async label => {
        const tab = within('[role=tab]').find(node => node.textContent.trim() === label);
        check(tab, `找不到${label}页签`);
        tab.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
        await waitFor(() => tab.getAttribute('aria-selected') === 'true', `${label}没有激活`);
      };
      const openClusters = async () => {
        await waitFor(() => named('更多操作'), '表达页缺少更多操作');
        named('更多操作').dispatchEvent(new PointerEvent('pointerdown', {bubbles:true, button:0}));
        const option = () => within('[role=menuitem]')
          .find(node => node.textContent.trim() === '聚类');
        await waitFor(option, '表达页缺少聚类入口');
        option().click();
        await waitFor(() => within('input[placeholder="搜索表达簇"]').length === 1, '聚类页未打开');
      };
      const pagination = () => within('nav[aria-label="数据分页"]');
      const listNav = () => pagination()[0];
      const detailNav = () => pagination()[1];
      const listPanel = () => listNav()?.parentElement;
      const detailPanel = () => listPanel()?.nextElementSibling;
      const hasMember = label => within('[title]', detailPanel())
        .some(node => node.title === label);
      const cluster = id => within('button', listPanel()).find(node =>
        [...node.querySelectorAll('span')].some(span => span.textContent.trim() === String(id)));
      const status = nav => nav?.querySelector('[aria-live="polite"]')?.textContent.trim();
      const setSearch = value => {
        const input = within('input[placeholder="搜索表达簇"]')[0];
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
        input.dispatchEvent(new Event('input', {bubbles:true}));
      };
      const frames = () => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const path = '/api/webui/expression/clusters';
      const realFetch = window.fetch;
      const sample = (id, situation, style = '合成表达方式') => ({
        id, situation, style, count:1, chat_id:null, chat_name:null, checked:false, modified_by:null
      });
      const mockClusters = groups => {
        const requests = [];
        const held = new Map();
        const state = {groups, hold:new Set(), requests, held};
        window.fetch = async (resource, options) => {
          const url = new URL(resource, location.origin);
          const endpoint = url.pathname;
          if (endpoint === '/api/webui/expression/stats/summary') {
            return Response.json({success:true, data:{
              total:0,recent_7days:0,chat_count:0,top_chats:{}}});
          }
          if (endpoint === '/api/webui/expression/list' || endpoint === '/api/webui/jargon/list') {
            return Response.json({success:true, data:[], total:0, page:1, page_size:20});
          }
          const match = endpoint.match(/^\/api\/webui\/expression\/clusters\/(\d+)\/members$/);
          if (endpoint !== path && !match) return realFetch(resource, options);
          check(url.origin === location.origin && (!options?.method || options.method === 'GET'),
            '表达簇只发同源读请求');
          const offset = Number(url.searchParams.get('offset'));
          const limit = Number(url.searchParams.get('limit'));
          const search = url.searchParams.get('search') ?? '';
          const marker = url.searchParams.get('profile_marker');
          const id = match ? Number(match[1]) : null;
          check(url.searchParams.has('offset') && offset >= 0 && limit === (match ? 100 : 50),
            `表达簇分页参数不符：${url.search}`);
          const request = {id, offset, limit, search, marker, read:false};
          requests.push(request);
          const summary = ({id, marker, members}) => ({
            cluster_id:id, embedding_profile_marker:marker, size:members.length, members:[]
          });
          const next = total => offset + limit < total ? offset + limit : null;
          let response;
          if (match) {
            const group = state.groups.find(group => group.id === id && group.marker === marker);
            if (group) {
              const data = group.members.slice(offset, offset + limit);
              response = Response.json({success:true, cluster:{...summary(group), members:data},
                data, total_members:group.members.length, offset, limit,
                next_offset:next(group.members.length)});
            } else {
              response = Response.json({detail:'找不到这个表达簇。'}, {status:404});
            }
          } else {
            const filtered = state.groups.filter(group => !search
              || String(group.id).includes(search)
              || group.members.some(member => [member.situation, member.style]
                .some(value => value.includes(search))));
            response = Response.json({success:true, index_exists:state.groups.length > 0,
              clusters:filtered.slice(offset, offset + limit).map(summary),
              sample_count:filtered.reduce((total, group) => total + group.members.length, 0),
              total_clusters:filtered.length, offset, limit, next_offset:next(filtered.length)});
          }
          request.status = response.status;
          const key = id === null ? `list:${search}:${offset}` : `members:${id}:${offset}`;
          if (state.hold.delete(key)) {
            const read = response.text.bind(response);
            response.text = async () => {
              const body = await read();
              request.read = true;
              return body;
            };
            await new Promise(resolve => held.set(key, resolve));
          }
          return response;
        };
        return state;
      };
      const release = async (fixture, key, request) => {
        fixture.held.get(key)();
        fixture.held.delete(key);
        await waitFor(() => request.read, '迟到响应未被实际读取');
        await frames();
      };
"""


def test_expression_clusters_paginate_and_discard_stale_results_at_390px(browser: Browser) -> None:
    browser.open("learning", 390, 740)
    _run(
        browser,
        CLUSTER_WORKBENCH
        + r"""
      const longStyle = '合成成员' + '长'.repeat(80);
      const marker = 'a'.repeat(64);
      const fixture = mockClusters(Array.from({length:101}, (_, index) => ({
        id:1000 + index, marker, members:[sample(index + 1, `合成成员情景 ${index}`, longStyle)]
      })));
      await openClusters();
      await waitFor(() => status(listNav()) === '101 条 · 第 1/3 页' && cluster(1000),
        '首屏表达簇');
      check(!cluster(1050) && named('上一页', listNav()).disabled, '组列表首页有界');
      check(innerWidth === 390 && root().scrollWidth <= root().clientWidth + 1 &&
        workbench.scrollWidth <= workbench.clientWidth + 1 &&
        listPanel().scrollWidth <= listPanel().clientWidth + 1, '窄屏簇列表不横向溢出');
      named('下一页', listNav()).click();
      await waitFor(() => status(listNav()) === '101 条 · 第 2/3 页' && cluster(1050), '第二页');
      check(!cluster(1000) && !cluster(1100), '组列表第二页仅显示当前范围');
      named('下一页', listNav()).click();
      await waitFor(() => status(listNav()) === '101 条 · 第 3/3 页' && cluster(1100) &&
        named('下一页', listNav()).disabled && hasMember('合成成员情景 100'), '末页和对应详情');
      check(!cluster(1050) && !named('上一页', listNav()).disabled, '组列表末页有界');
      check(fixture.requests.filter(request => request.id === null).map(request => request.offset)
        .join(',') === '0,50,100', '三个组页分别发出有界服务端请求');
      const style = within('[title]', detailPanel()).find(node => node.title === longStyle);
      check(style.clientWidth > 0 && style.scrollWidth <= style.clientWidth + 1,
        '长成员文本可换行而不横向溢出');

      fixture.hold.add('list::100');
      fixture.hold.add('members:1100:0');
      named('刷新').click();
      await waitFor(() => fixture.held.has('list::100') && fixture.held.has('members:1100:0'),
        '手动刷新重读当前组页及其成员');
      const oldList = fixture.requests.filter(request => request.id === null).at(-1);
      const oldDetail = fixture.requests.filter(request => request.id === 1100).at(-1);
      setSearch('合成成员情景 100');
      await waitFor(() => status(listNav()) === '1 条 · 第 1/1 页' && cluster(1100),
        '查找成员情景，按筛选后总数回到组列表首页');
      check(fixture.requests.some(request =>
        request.search === '合成成员情景 100' && request.offset === 0),
        '搜索由服务端在第一页应用');
      fixture.groups = [];
      setSearch('合成无匹配表达');
      const empty = () => status(listNav()) === '0 条 · 第 0/0 页' &&
        listPanel().textContent.includes('暂无向量索引') &&
        detailPanel().textContent.includes('未选择聚类');
      await waitFor(empty, '撤权后列表及详情清空');
      check(!detailNav() && !hasMember(longStyle) && !cluster(1100) &&
        named('上一页', listNav()).disabled && named('下一页', listNav()).disabled,
        '撤权不保留旧操作');
      await release(fixture, 'members:1100:0', oldDetail);
      await release(fixture, 'list::100', oldList);
      check(empty() && !detailNav() && !hasMember(longStyle) && !cluster(1100),
        '迟到的旧列表和详情未复活');
      await activateTab('黑话');
      check(!within('input[placeholder="搜索表达簇"]').length && !named('返回表达') &&
        !within('[role=menuitem]').some(node => node.textContent.trim() === '聚类'),
        '黑话没有表达簇子页及详情操作');
      await activateTab('表达方式');
      await openClusters();
      await waitFor(empty, '切回表达簇仍为撤权空态');
      check(!detailNav() && !hasMember(longStyle) && !cluster(1100), '切回未恢复旧快照');
    """,
    )


def test_expression_cluster_members_paginate_at_390px(browser: Browser) -> None:
    browser.open("learning", 390, 740)
    _run(
        browser,
        CLUSTER_WORKBENCH
        + r"""
      const first = {id:1000, marker:'a'.repeat(64), members:Array.from({length:201}, (_, index) =>
        sample(index + 1, `合成分页成员 ${index}`))};
      const other = {id:1001, marker:'b'.repeat(64), members:[sample(202, '另一簇成员')]};
      const fixture = mockClusters([first, other]);
      const nav = label => named(label, detailNav());
      const memberCount = () => within('[aria-label="查看表达"]', detailPanel()).length;
      await openClusters();
      await waitFor(() => hasMember('合成分页成员 0') && memberCount() === 100, '簇成员首页');
      check(status(detailNav()) === '201 条 · 第 1/3 页' && nav('上一页').disabled &&
        !hasMember('合成分页成员 100'), '首页有界且显示当前页及总页数');
      const viewport = within('[data-dashboard-scrollbar-viewport]', detailPanel())[0];
      check(innerWidth === 390 && viewport.scrollWidth <= viewport.clientWidth + 1 &&
        detailNav().scrollWidth <= detailNav().clientWidth + 1, '成员和分页不横向溢出');
      nav('下一页').scrollIntoView({block:'nearest'});
      const bounds = nav('下一页').getBoundingClientRect();
      check(bounds.bottom > 0 && bounds.top < innerHeight && bounds.right <= innerWidth,
        '成员列表外可滚动到达详情分页');
      fixture.hold.add('members:1000:100');
      nav('下一页').click();
      await waitFor(() => fixture.held.has('members:1000:100') && memberCount() === 0,
        '第二页请求已发出');
      check(status(detailNav()) === '201 条 · 第 2/3 页' &&
        !nav('上一页').disabled && !nav('下一页').disabled && !hasMember('合成分页成员 0'),
        '成员加载期间清除旧成员，但仍可翻页');
      const delayedSecond = fixture.requests.at(-1);
      const jump = detailNav().querySelector('input[aria-label="跳转页码"]');
      jump.value = '3';
      jump.form.requestSubmit();
      await waitFor(() => status(detailNav()) === '201 条 · 第 3/3 页' &&
        hasMember('合成分页成员 200'), '详情末页');
      await release(fixture, 'members:1000:100', delayedSecond);
      check(memberCount() === 1 && nav('下一页').disabled && !nav('上一页').disabled &&
        !hasMember('合成分页成员 100'), '末页有界，迟到第二页不能覆盖');
      check(fixture.requests.filter(request => request.id === first.id)
        .map(request => `${request.marker}:${request.offset}`).join(',') ===
        [0,100,200].map(offset => `${first.marker}:${offset}`).join(','),
        '成员按快照标记服务端分页');

      fixture.hold.add('members:1000:100');
      nav('上一页').click();
      await waitFor(() => fixture.held.has('members:1000:100'), '换簇前有旧成员页在途');
      const old = fixture.requests.at(-1);
      cluster(other.id).click();
      await waitFor(() => hasMember('另一簇成员'), '切换簇后显示新簇首页');
      await release(fixture, 'members:1000:100', old);
      check(status(detailNav()) === '1 条 · 第 1/1 页' && memberCount() === 1 &&
        hasMember('另一簇成员') && !hasMember('合成分页成员 100'), '旧成员页不覆盖新簇');
      check(fixture.requests.some(request => request.id === other.id &&
        request.marker === other.marker && request.offset === 0), '换簇按新标记重置成员页');

      cluster(first.id).click();
      await waitFor(() => hasMember('合成分页成员 100'), '换回时显示旧快照当前页');
      nav('上一页').click();
      await waitFor(() => hasMember('合成分页成员 0'), '再次进入旧快照首页');
      fixture.groups = [other];
      nav('下一页').click();
      await waitFor(() => fixture.requests.some(request =>
        request.id === first.id && request.status === 404),
        '原快照成员请求返回 404');
      await waitFor(() => !detailNav() && detailPanel().textContent.includes('未选择聚类'),
        '404 清除已失效簇详情与分页');
      check(!detailPanel().textContent.includes('聚类 1000') &&
        !detailPanel().textContent.includes('201') && memberCount() === 0 &&
        !hasMember('合成分页成员 0') && !hasMember('合成分页成员 100'),
        '404 移除已失效簇的标题、大小和成员');
    """,
    )


def test_image_prompt_preview_displays_text_then_attachment(browser: Browser) -> None:
    browser.open("timeline", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => typeof openPromptPreview === 'function' && state.loggedIn &&
        root()?.id === 'page-timeline' && visible(document.querySelector('#app')),
        '登录完成且时间线已打开');
      await openPromptPreview('vlm');
      const dialog = document.querySelector('#prompt-preview');
      check(dialog.open && visible(dialog), '显示提示词对话框');
      check(dialog.querySelector('option').textContent === '普通图片描述', '显示专用场景');
      check(dialog.innerText.includes('预览不读取或发送图片'), '说明预览没有读取图片');
      const [system, user] = dialog.querySelectorAll('#prompt-preview-body section');
      check(system.querySelector('h4').textContent === 'system', '显示 system 角色');
      check(system.querySelector('pre').textContent === '合成系统提示', '文本消息仍可阅读');
      const [role, textPart, imagePart] = user.children;
      check(role.textContent === 'user', '显示 user 角色');
      check(textPart.tagName === 'PRE' && textPart.textContent === '合成图片描述指令\n只返回文字',
        '先呈现完整的多行文字');
      check(imagePart.textContent === '〔来信图片〕' && visible(imagePart), '次序之后显示图片占位');
      check(!dialog.querySelector('img') && !dialog.innerText.includes('[object Object]'),
        '不加载图片，也不把图文数组显示为对象字符串');
      const select = dialog.querySelector('select');
      check(select.options[1].textContent === 'GIF QQ 表情识别', '表情和普通图片场景分开');
      select.value = 'emoji_gif';
      select.dispatchEvent(new Event('change'));
      const emojiUser = dialog.querySelectorAll('#prompt-preview-body section')[1];
      check(emojiUser.querySelector('pre').textContent === '输入类型：GIF\n返回表情标签',
        '切换后显示表情指令');
      check(emojiUser.querySelector('p').textContent === '〔GIF 表情拼图〕', '显示专用拼图占位');
      check(!dialog.querySelector('img'), '表情拼图仍为纯文字占位');
    """,
    )


def test_timeline_recall_feedback_controls(browser: Browser) -> None:
    browser.open("timeline", 390, 740)
    _run(
        browser,
        r"""
      await waitFor(() => text('没有依据的旧回复') && text('可评价的合成回复'), '显示两条回复');
      const summaries = [...root().querySelectorAll('summary')]
        .filter(node => node.textContent === '评价召回依据');
      check(summaries.length === 1, '旧回复不出现评价按钮');
      summaries[0].click();
      await waitFor(() => text('时间线记录 #40') && text('未评价'), '加载该回复的依据');
      check(button('撤销评价').disabled, '未评价时不可撤销');
      press('有用');
      await waitFor(() => text('已标有用') && button('有用').disabled, '可标为有用');
      press('无用');
      await waitFor(() => text('已标无用') && button('无用').disabled, '可改标无用');
      press('撤销评价');
      await waitFor(() => text('未评价') && button('撤销评价').disabled, '可撤销至未评价');
    """,
    )


def test_learning_reflows_when_the_available_height_changes(browser: Browser) -> None:
    from tests.web.test_workbench_resource_contracts import check_mobile_emoji_resize

    check_mobile_emoji_resize(browser, before=740, after=630)


@pytest.mark.parametrize("edited_field", ["start", "end"])
def test_memory_flow_keeps_date_draft_during_shortcut(browser: Browser, edited_field: str) -> None:
    browser.open("memory", 390, 740)
    _run(
        browser,
        f"const editedField = {json.dumps(edited_field)};\n"
        """
      await waitFor(() => button('记忆流'), '长期记忆页已打开');
      click('[data-memory-tab="flow"]');
      await waitFor(() => text('合成事件000') && !button('下一页').disabled, '记忆流首页');
      const panel = find('#memory-panel-flow');
      const [start, end] = panel.querySelectorAll('input[type="datetime-local"]');
      const localTime = value => {
        const date = new Date(value);
        return new Date(+date - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
      };
      const requests = [];
      const original = window.fetch;
      window.fetch = (url, options) => {
        const path = new URL(url, location.href);
        if (path.pathname !== '/api/resources/memory/flow') return original(url, options);
        return new Promise(resolve => requests.push({params:path.searchParams, resolve}));
      };
      const respond = (index, range, summary) => {
        requests[index].resolve({ok:true, status:200, headers:new Headers(), json:async () => ({
          enabled:true, total:99, next_offset:3, conversations:[], ...range,
          items:[{event_type:'profile_created', recorded_at:range.start,
            summary, conversations:[]}],
        })});
        return new Promise(resolve => setTimeout(resolve, 0));
      };
      const oldRange = {start:'2026-01-01T00:00:01.000Z', end:'2026-01-02T00:00:01.000Z'};
      const currentRange = {start:'2026-02-01T00:00:02.000Z', end:'2026-02-08T00:00:02.000Z'};
      const newestRange = {start:'2026-03-01T00:00:03.000Z', end:'2026-03-31T00:00:03.000Z'};
      try {
        press('最近24小时');
        press('最近7天');
        check(requests[0].params.get('hours') === '24' &&
          requests[1].params.get('hours') === '168', '两次快捷查询都已发出');
        check(button('下一页').disabled, '读取中不可翻页');
        const edited = editedField === 'start' ? start : end;
        check(!edited.matches(':disabled'), '读取中可编辑日期');
        edited.value = '2025-06-01T12:15:10';
        edited.dispatchEvent(new Event('input', {bubbles:true}));
        const draft = [start.value, end.value];
        respond(1, currentRange, '当前快捷结果');
        await waitFor(() => text('当前快捷结果'), '后发请求先返回');
        check(start.value === draft[0] && end.value === draft[1], '快捷响应不得覆盖任一日期草稿');
        const currentPage = page();
        await respond(0, oldRange, '先发迟到结果');
        check(text('当前快捷结果') && !text('先发迟到结果') && page() === currentPage,
          '迟到响应不得替换当前结果或分页');
        check(start.value === draft[0] && end.value === draft[1], '迟到响应不得改写日期草稿');
        press('下一页');
        const nextQuery = requests[2].params;
        check(nextQuery.get('start') === currentRange.start &&
          nextQuery.get('end') === currentRange.end && !nextQuery.has('hours'),
          '翻页沿用已应用范围');
        respond(2, currentRange, '已应用范围第二页');
        await waitFor(() => text('已应用范围第二页'), '已应用范围翻页成功');
        check(start.value === draft[0] && end.value === draft[1], '翻页不覆盖草稿');
        press('刷新');
        for (const [index, field] of ['start', 'end'].entries()) {
          const expected = draft[index] ? new Date(draft[index]).toISOString() : null;
          check(requests[3].params.get(field) === expected, '刷新使用手填范围');
        }
        respond(3, currentRange, '手填范围结果');
        await waitFor(() => text('手填范围结果'), '手填范围刷新成功');
        press('最近30天');
        respond(4, newestRange, '无编辑的快捷结果');
        await waitFor(() => text('无编辑的快捷结果'), '无编辑的快捷请求完成');
        check(start.value === localTime(newestRange.start) &&
          end.value === localTime(newestRange.end), '未编辑时仍回填两个日期');
      } finally {
        window.fetch = original;
      }
    """,
    )


def test_memory_image_bookmark_filter_and_flow(browser: Browser) -> None:
    browser.open("images", 390, 740)
    _run(
        browser,
        """
      await waitFor(() => text('合成图片000'), '旧图片书签打开长期记忆里的图片页');
      check(location.hash === '#memory', '旧书签映射到长期记忆');
      const availability = find('select[name="availability"]');
      availability.value = 'reference';
      availability.dispatchEvent(new Event('change', {bubbles:true}));
      await waitFor(() => text('合成收件箱000') && !button('下一页').disabled, '收件箱图片首页');
      press('下一页');
      await waitFor(() => text('合成收件箱') && !text('合成收件箱000'), '在仅引用的图片筛选内翻页');
      press('上一页');
      await waitFor(() => text('合成收件箱000'), '回到收件箱图片首页');
      click('[data-memory-tab="flow"]');
      await waitFor(() => text('合成事件000') && !button('下一页').disabled, '记忆流首页');
      const times = [...root().querySelectorAll('input[type="datetime-local"]')];
      const themeField = getComputedStyle(find('select'));
      check(times.length === 2 && times.every(node => {
        const style = getComputedStyle(node);
        return style.borderRadius === themeField.borderRadius &&
          style.backgroundColor === themeField.backgroundColor &&
          style.fontFamily === themeField.fontFamily;
      }), '开始和结束时间沿用表单主题');
      const login = document.querySelector('#password');
      check(login.getAttribute('autocomplete') === 'current-password', '允许自动填充登录密码');
      check([...document.querySelectorAll('input, textarea, select, form')].every(node =>
        node === login || node.getAttribute('autocomplete') === 'off'),
        '其它静态和动态控件均关闭自动填充');
      press('下一页');
      await waitFor(() => text('合成事件') && !text('合成事件000'), '记忆流分页');
      press('最近24小时');
      await waitFor(() => text('合成事件000') && button('上一页').disabled, '时间筛选回到首页');
      click('[data-memory-tab="transfer"]');
      await waitFor(() => button('确认追加导入'), '导入导出页可见');
      check(button('确认追加导入').disabled, '未选择文件不可导入');
      check(!button('下一页'), '导入导出不是分页列表');
    """,
    )
