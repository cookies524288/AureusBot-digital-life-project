"""用独立 Chromium 和合成数据验收 3.137 发布产物。"""

import base64
import errno
import json
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from typing import cast

import httpx
import pytest
import uvicorn
from websockets.sync.client import connect

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat.live import LiveEventHub
from aureus.memory import EmojiStore
from aureus.memory.language import LanguageStore
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.server import SESSION_COOKIE, STATIC_ROOT
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import Browser, _chrome, _debug_socket, start_browser_server_thread
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser

CONSOLE_ROOT = STATIC_ROOT / "console"
TIMELINE_TEXT = "合成控制台活动记录"
RECEIPT_TOKEN = "a" * 32
_BROWSER_PORTS = range(20_000, 30_000)
WAIT = """const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const wait = async (predicate, label) => {
  const deadline = performance.now() + 5_000;
  while (performance.now() < deadline) {
    const value = predicate();
    if (value) return value;
    await sleep(16);
  }
  throw Error(`${label} (${location.pathname}; ${document.body?.innerText.slice(0, 350)})`);
};
const heading = title => [...document.querySelectorAll('h1, .console-memory-subtitle')]
  .find(node => node.innerText.trim() === title && node.getClientRects().length);
const button = title => [...document.querySelectorAll('button:enabled')]
  .find(node => node.innerText.trim() === title && node.getClientRects().length);
const link = path => document.querySelector(`nav a[href="${path}"]`);
const text = value => document.body.innerText.includes(value);
"""


@dataclass
class ConsoleService:
    origin: str
    sessions: SessionStore
    timeline: TimelineDatabase
    live: LiveEventHub
    shutdown_requested: Event
    heartbeat: FakeHeartbeat


def _bind_browser_listener(listener: socket.socket) -> None:
    """直接绑定浏览器允许的回环端口，保留原套接字供测试服务使用。"""
    for port in _BROWSER_PORTS:
        try:
            listener.bind(("127.0.0.1", port))
            return
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    raise OSError(errno.EADDRINUSE, "新壳测试的浏览器端口范围已全部占用。")


@contextmanager
def _console_service(
    tmp_path: Path,
    *,
    ready_password: bool,
    incremental_updates: bool = True,
    allow_shutdown: bool = False,
    crash_summary_path: Path | None = None,
    resource_language: LanguageStore | None = None,
    resource_emojis: EmojiStore | None = None,
    plugins_dir: Path | None = None,
) -> Iterator[ConsoleService]:
    config = WebConfig(incremental_updates_enabled=incremental_updates)
    clock = ManualClock(NOW)
    database = tmp_path / "synthetic-console.db"
    passwords = PasswordStore(tmp_path / "synthetic-console.argon2", FAST_HASHER)
    if ready_password:
        passwords.set_password(GOOD)
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    sessions.open()
    timeline.open()
    try:
        timeline.append(
            "woke_up", TIMELINE_TEXT, ActorType.SYSTEM, visibility=VisibilityScope.USER_ONLY
        )
        heartbeat = FakeHeartbeat()
        live = LiveEventHub()
        shutdown_requested = Event()
        app = build_web_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            channel=WebChannel(heartbeat),
            heartbeat=heartbeat,
            clock=clock,
            live_hub=live,
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=timeline,
                crash_summary_path=crash_summary_path,
                resource_language=resource_language,
                resource_emojis=resource_emojis,
                plugins_dir=plugins_dir,
            ),
            services=WebServiceDeps(
                request_shutdown=shutdown_requested.set if allow_shutdown else None,
                maintenance_paused=lambda: heartbeat.maintenance_paused,
                set_maintenance_paused=heartbeat.set_maintenance_paused,
            ),
        )

        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))

            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline, (
                        "控制台 HTTP 测试服务未启动"
                    )
                    sleep(0.01)
                yield ConsoleService(
                    origin, sessions, timeline, live, shutdown_requested, heartbeat
                )
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive(), "控制台 HTTP 测试服务未关闭"
    finally:
        sessions.close()
        timeline.close()


@contextmanager
def _console_browser(profile: Path, origin: str, width: int, height: int) -> Iterator[Browser]:
    process = subprocess.Popen(
        [
            _chrome(),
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
        with connect(_debug_socket(profile, process), proxy=None) as connection:
            browser = Browser(connection, origin)
            browser.command("Page.enable")
            browser.command("Emulation.setFocusEmulationEnabled", enabled=True)
            browser.command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=width < 500,
            )
            yield browser
    finally:
        process.terminate()
        process.wait(timeout=10)


def _set_motion_preference(browser: Browser, *, reduced: bool) -> None:
    value = "reduce" if reduced else "no-preference"
    browser.command(
        "Emulation.setEmulatedMedia",
        features=[{"name": "prefers-reduced-motion", "value": value}],
    )


@pytest.fixture
def built_console() -> None:
    assert (CONSOLE_ROOT / "index.html").is_file() and any(
        (CONSOLE_ROOT / "assets").glob("*.js")
    ), "缺少 3.137 发布产物；先在 frontend/aureus-console 运行 npm ci && npm run build"


def _evaluate(browser: Browser, script: str) -> object:
    return browser.evaluate(f"(async () => {{ {WAIT} {script} }})()")


def _navigate(browser: Browser, path: str, *, location: str | None = None) -> None:
    navigation = browser.command("Page.navigate", url=browser.origin + path)
    assert "errorText" not in navigation, navigation
    destination = (location or path).split("#", 1)[0]
    script = f"document.readyState !== 'loading' && location.pathname === {json.dumps(destination)}"
    deadline = monotonic() + 5
    while not browser.evaluate(script):
        assert monotonic() < deadline, f"未导航到 {destination}"
        sleep(0.02)


def _form(browser: Browser, password: str, new_password: str | None = None) -> None:
    _evaluate(
        browser,
        f"""
const field = await wait(() => document.querySelector('form input[name=password]'), '没有密码框');
field.value = {json.dumps(password)};
const replacement = {json.dumps(new_password)};
if (replacement !== null) document.querySelector('input[name=new-password]').value = replacement;
field.form.requestSubmit();
""",
    )


def _wait_head(browser: Browser, title: str) -> None:
    _evaluate(browser, f"await wait(() => heading({json.dumps(title)}), {json.dumps(title)});")


def _wait_for_reload(browser: Browser) -> None:
    deadline = monotonic() + 5
    while monotonic() < deadline:
        try:
            if browser.evaluate(
                "performance.getEntriesByType('navigation')[0]?.type === 'reload' "
                "&& document.body !== null"
            ):
                return
        except AssertionError as error:
            if "Inspected target navigated or closed" not in str(error):
                raise
        sleep(0.02)
    pytest.fail("未真正刷新总览文档")


def test_reload_waits_for_document_body(tmp_path: Path) -> None:
    """刷新记录先于正文出现时，不能让后续页面断言直接读取空正文。"""
    with _console_browser(tmp_path / "chrome", "about:blank", 390, 844) as browser:
        browser.evaluate("""
const body = document.body;
body.remove();
let polls = 0;
performance.getEntriesByType = () => {
  if (++polls === 2) document.documentElement.append(body);
  return [{ type: 'reload' }];
};
""")
        _wait_for_reload(browser)
        assert browser.evaluate("document.body !== null")


def test_console_browser_default_password_change_401_and_logout(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=False) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as second_device,
    ):
        assert second_device.post("/api/login", json={"password": "admin"}).status_code == 200
        _navigate(browser, "/auth")
        _wait_head(browser, "登录 Aureus")
        _form(browser, "synthetic-wrong-password")
        _evaluate(browser, "await wait(() => document.querySelector('[role=alert]'), '密码错误');")
        assert browser.evaluate("Boolean(document.querySelector('input[name=password]'))")
        _form(browser, "admin")
        _wait_head(browser, "修改密码")
        assert browser.evaluate("document.body.innerText.includes('默认密码')")
        cookie = next(
            item
            for item in browser.command("Network.getCookies", urls=[service.origin])["cookies"]
            if item["name"] == SESSION_COOKIE
        )
        assert cookie["httpOnly"] and cookie["sameSite"] == "Strict" and cookie["path"] == "/"
        assert browser.evaluate(f"!document.cookie.includes({json.dumps(SESSION_COOKIE)})")
        _form(browser, "admin", GOOD)
        _wait_head(browser, "登录 Aureus")
        assert browser.evaluate("document.body.innerText.includes('所有设备都已退出')")
        assert second_device.get("/api/status").status_code == 401
        _form(browser, GOOD)
        _wait_head(browser, "总览")
        _evaluate(browser, "await wait(() => text('测试状态'), '登录后总览数据未完成');")
        assert browser.evaluate("localStorage.length === 0 && sessionStorage.length === 0")

        service.sessions.revoke_all()
        _evaluate(
            browser, "link('/timeline').click(); await wait(() => heading('登录 Aureus'), '401');"
        )
        assert browser.evaluate("document.body.innerText.includes('登录已失效')")
        assert browser.evaluate(
            "new URLSearchParams(location.search).get('next') === '/timeline'"
        ), browser.evaluate("location.href")
        _form(browser, GOOD)
        _wait_head(browser, "时间线")
        _evaluate(
            browser, "button('退出登录').click(); await wait(() => heading('登录 Aureus'), '退出');"
        )
        assert browser.evaluate("document.body.innerText.includes('已退出登录')")
        assert _evaluate(browser, "return (await fetch('/api/status')).status;") == 401


class _ReceiptHandler(BaseHTTPRequestHandler):
    checked = Event()
    exited = Event()

    def do_GET(self) -> None:
        if self.path != f"/{RECEIPT_TOKEN}" or self.headers.get("Cookie"):
            self.send_error(400)
            return
        self.checked.set()
        content = b"exited" if self.exited.is_set() else b"running"
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


@contextmanager
def _receipt_server() -> Iterator[tuple[int, Event, Event]]:
    handler = type("ReceiptHandler", (_ReceiptHandler,), {"checked": Event(), "exited": Event()})
    with ThreadingHTTPServer(("127.0.0.1", 0), handler, bind_and_activate=False) as server:
        _bind_browser_listener(server.socket)
        server.server_address = server.socket.getsockname()
        server.server_name = "127.0.0.1"
        server.server_port = server.server_address[1]
        server.server_activate()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, handler.checked, handler.exited
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_console_browser_old_bookmark_redirect_and_launcher_exit(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=False) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        _receipt_server() as (port, checked, exited),
    ):
        _navigate(browser, "/#learning", location="/auth")
        assert browser.evaluate("new URLSearchParams(location.search).get('next') === '/learning'")
        _navigate(browser, "/legacy#learning", location="/auth")
        assert browser.evaluate("location.pathname === '/auth'")
        assert browser.evaluate("new URLSearchParams(location.search).get('next') === '/learning'")
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="window.close = () => { window.syntheticCloseCalls = 1; };",
        )
        browser.command(
            "Network.setCookie", url=service.origin, name="synthetic-session", value="present"
        )
        marker = f"aureus-launcher={port}/{RECEIPT_TOKEN}"
        _navigate(browser, f"/#{marker}", location="/auth")
        _wait_head(browser, "登录 Aureus")
        assert browser.evaluate(f"location.hash === '' && window.name === {json.dumps(marker)}")
        assert checked.wait(timeout=5), "启动器回执未发往合成回环地址"
        exited.set()
        _wait_head(browser, "Aureus 已退出")
        assert browser.evaluate("document.title === 'Aureus 已退出' && window.name === ''")
        assert browser.evaluate("window.syntheticCloseCalls") == 1


@pytest.mark.parametrize("screen", ["overview", "login", "error"])
def test_console_browser_startup_handoff(tmp_path: Path, built_console: None, screen: str) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        if screen == "overview":
            with httpx.Client(base_url=service.origin, trust_env=False) as client:
                assert client.post("/api/login", json={"password": GOOD}).is_success
                browser.command(
                    "Network.setCookie",
                    url=service.origin,
                    name=SESSION_COOKIE,
                    value=client.cookies[SESSION_COOKIE],
                )
        _set_motion_preference(browser, reduced=screen == "error")
        # 在本次导航中暂停登录状态查询，验证首屏真实就绪前后两端的交接。
        script = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
sessionStorage.setItem('aureus-startup-pending', '1');
const allowed = new Promise(resolve => { window.releaseStatus = resolve; });
const fetchNormally = window.fetch;
window.fetch = async (...args) => {
  if (new URL(args[0], location.href).pathname === '/api/status') {
    if (await allowed === 'error') return new Response('synthetic status failure', {status:500});
  }
  return fetchNormally(...args);
};
document.addEventListener('animationstart', event => {
  if (event.animationName === 'startup-open-upper') {
    window.openingProgress = document.querySelector('#startup-shell')?.ariaValueNow;
  }
});
""",
        )
        # 模拟启动器已播放 5 秒；在新文档首帧继续方块循环，标题只播一次。
        path = "/overview"
        if screen == "overview":
            started_at = browser.evaluate("Date.now() - 5000")
            path += f"?keep=1&aureus-startup-at={started_at}"
        _navigate(browser, path, location="/overview")
        assert _evaluate(
            browser,
            """
const shell = await wait(() => document.getElementById('startup-shell'), '等待启动层');
return [shell.ariaValueNow, shell.querySelector('[data-startup-percent]').textContent,
        sessionStorage.getItem('aureus-startup-pending'), shell.classList.contains('is-opening')];
""",
        ) == ["82", "82%", None, False]
        if screen == "overview":
            assert browser.evaluate("location.search === '?keep=1'")
            assert (
                browser.evaluate(
                    "getComputedStyle(document.querySelector('.startup-wordmark')).opacity"
                )
                == "0"
            )
        browser.evaluate(f"window.releaseStatus({json.dumps(screen)})")
        _wait_head(
            browser,
            {"overview": "总览", "login": "登录 Aureus", "error": "无法检查登录状态"}[screen],
        )
        _evaluate(
            browser, "await wait(() => !document.getElementById('startup-shell'), '开壳结束');"
        )
        if screen != "error":
            assert browser.evaluate("window.openingProgress") == "100"
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])
        _navigate(browser, "/overview", location="/overview" if screen == "overview" else "/auth")
        assert browser.evaluate("!document.getElementById('startup-shell')")


@pytest.mark.parametrize(
    "allow_shutdown", [False, True], ids=["failed-shutdown", "synthetic-success"]
)
def test_console_browser_shutdown_requires_confirmation_and_real_success(
    tmp_path: Path, built_console: None, allow_shutdown: bool
) -> None:
    with (
        _console_service(tmp_path, ready_password=True, allow_shutdown=allow_shutdown) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as login_client,
    ):
        assert login_client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=login_client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/", location="/overview")
        _evaluate(
            browser,
            """
await wait(() => heading('总览') && text('测试状态'), '关机前总览');
const nativeFetch = window.fetch;
const shutdownRequests = [];
window.shutdownResponses = [];
window.fetch = async (input, options) => {
  if (input === '/api/shutdown') shutdownRequests.push(options.method);
  const response = await nativeFetch(input, options);
  if (input === '/api/shutdown') window.shutdownResponses.push(response.status);
  return response;
};
const exitButton = document.querySelector('nav button[aria-label="关闭程序"]');
if (!exitButton || !exitButton.getClientRects().length) throw Error('主导航缺少退出按钮');
const dialog = () => document.querySelector('.ui-confirm-dialog:modal');
const action = label => [...(dialog()?.querySelectorAll('button:enabled') ?? [])]
  .find(node => node.textContent.trim() === label);
exitButton.click();
await wait(dialog, '关机确认');
if (shutdownRequests.length) throw Error('确认前已发送关机请求');
(await wait(() => action('取消'), '取消按钮')).click();
await wait(() => !dialog(), '取消后关闭确认框');
if (shutdownRequests.length) throw Error('取消确认仍发送退出请求');
if (!heading('总览')) throw Error('取消确认仍离开了应用');
exitButton.click();
(await wait(() => action('确定关机'), '确认按钮')).click();
await wait(() => window.shutdownResponses.length === 1, '退出程序没有等待真实响应');
if (shutdownRequests.join() !== 'POST') throw Error('确认后应只发送一次 POST');
""",
        )
        if allow_shutdown:
            _wait_head(browser, "Aureus 已退出")
            assert service.shutdown_requested.is_set()
            assert browser.evaluate("window.shutdownResponses[0]") == 200
        else:
            _evaluate(
                browser,
                """
await wait(() => document.querySelector('[role=alert]')?.innerText.includes('Not Found'),
  '退出失败没有展示服务端原因');
if (!heading('总览') || heading('Aureus 已退出')) throw Error('失败被伪装成已退出');
""",
            )
            assert browser.evaluate("window.shutdownResponses[0]") == 404
            assert not service.shutdown_requested.is_set()


def test_console_browser_slow_entry_cleans_wait_and_background_refresh_is_quiet(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as login_client,
    ):
        assert login_client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=login_client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch = window.fetch;
const control = window.consoleSlow = {holdNext: false, held: 0, releases: [],
  releaseAll() { for (const release of this.releases.splice(0)) release(); }};
window.fetch = async (input, options) => {
  const url = new URL(input, location.href);
  if (url.pathname === '/api/timeline' && url.searchParams.get('limit') === '100'
      && control.holdNext) {
    control.holdNext = false;
    control.held += 1;
    await new Promise(resolve => control.releases.push(resolve));
  }
  return nativeFetch(input, options);
};
""",
        )
        _navigate(browser, "/", location="/overview")
        _evaluate(browser, "await wait(() => heading('总览') && text('测试状态'), '缓存总览');")
        _evaluate(
            browser,
            """
const route = () => document.querySelector('.console-route');
const skeleton = () => document.querySelector('.console-route-skeleton');
const status = () => document.getElementById('console-wait-status');
// Observe the actual D426 timer edge without changing its delay or the browser clock.
const schedule = window.setTimeout;
let waitingAtDeadline = false, revealedAtDeadline = false;
window.setTimeout = function(callback, delay, ...args) {
  if (delay !== 450) return schedule(callback, delay, ...args);
  return schedule(function(...values) {
    waitingAtDeadline = route().inert && route().hasAttribute('data-route-waiting')
      && skeleton().hidden && status().hidden && window.consoleSlow.held === 1;
    callback.apply(this, values);
    revealedAtDeadline = !route().hasAttribute('data-route-waiting');
  }, delay, ...args);
};
window.consoleSlow.holdNext = true;
link('/timeline').click();
await wait(() => location.pathname === '/timeline' && window.consoleSlow.held === 1,
  '慢首读没有开始');
await wait(() => !route().hasAttribute('data-route-waiting') && !route().inert
  && skeleton().hidden && heading('时间线') && text('正在读取时间线…'), '首读超时后未开放页面');
window.setTimeout = schedule;
if (!waitingAtDeadline) throw Error('首读未就绪时提前开始入场');
if (!revealedAtDeadline) throw Error('到达入场等待上限后页面仍被遮挡');
if (!status().hidden) throw Error('入场时过早显示后端忙');
await wait(() => !status().hidden && /后端忙/.test(status().innerText), '首读没有等待提示');
if (route().inert || !text('正在读取时间线…')) throw Error('等待提示阻塞了时间线');
const initial = status().innerText;
await sleep(1100);
if (status().innerText === initial) throw Error('等待提示秒数没有递增');
link('/overview').click();
await wait(() => heading('总览') && status().hidden, '离页后等待提示未清理');
window.consoleSlow.releaseAll();
link('/timeline').click();
await wait(() => heading('时间线') && text('合成控制台活动记录') && !route().inert
  && skeleton().hidden, '重新进入时间线并完成入场');
if (!status().hidden) throw Error('首读完成后残留等待提示');
window.consoleSlow.holdNext = true;
""",
        )
        deadline = monotonic() + 5
        while not service.live.subscriber_count:
            assert monotonic() < deadline, "慢读取用例没有订阅实时事件"
            sleep(0.01)
        service.timeline.append(
            "woke_up", "合成慢后台事件", ActorType.SYSTEM, visibility=VisibilityScope.USER_ONLY
        )
        _evaluate(
            browser,
            """
await wait(() => window.consoleSlow.held === 2, '事件没有启动后台刷新');
await sleep(3300);
if (!document.getElementById('console-wait-status').hidden) {
  throw Error('慢后台刷新不应显示后端忙');
}
window.consoleSlow.releaseAll();
await wait(() => text('合成慢后台事件'), '后台刷新未显示真实追加数据');
""",
        )


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 800)])
def test_console_browser_activity_flow_grouping_and_live_monologue(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as login_client,
    ):
        assert login_client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=login_client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch = window.fetch;
window.fetch = async (input, options) => {
  const url = new URL(input, location.href);
  if (url.pathname === '/api/overview') return Response.json({
    version:'synthetic', state_text:'合成状态', thinking:true, energy_level:null,
    energy_tier:'', current_task:'合成任务', working_memory_capacity:null,
    reply_reference:null, restart_required:false
  });
  if (url.pathname === '/api/timeline'
      && url.searchParams.get('limit') === '60') return Response.json({
    records:[
      {id:10,time:'2026-11-29T12:00:00+08:00',actor:'person',actor_id:'合成联系人',
        event_type:'message',content:'合成来信',visibility:'user_only',channel:'qq',
        metadata:{sender_name:'合成好友'}},
      {id:11,time:'2026-11-29T12:00:01+08:00',actor:'system',actor_id:'',round_id:10,
        event_type:'reply_delivery_failed',content:'合成未送达',visibility:'user_only',
        channel:'qq',metadata:{in_reply_to:[10],reply_id:9,segment:1,segment_total:1}}
    ],
    since_id:10,next_before_id:null,summary:{all:''},has_more:false,
    context:{message_limit:5,boundary_id:null,working_memory:false}
  });
  if (url.pathname === '/api/live-round') return Response.json({
    active:true,round:{id:10,calls:[
      {organ:'judge',label:'判断',model:'判定模型',status:'completed',duration_ms:120},
      {organ:'planner',label:'规划',model:'规划模型',status:'completed',duration_ms:60},
      {organ:'text_embedding',label:'文本向量',model:'向量模型',status:'completed',duration_ms:20},
      {organ:'fast_model',label:'表达选择',model:'快速模型',status:'completed',duration_ms:30},
      {organ:'replyer',label:'回复器',model:'回复模型',status:'running',duration_ms:830},
      {organ:'other',label:'合成其它',model:'其它模型',status:'completed',duration_ms:80}
    ],tools:[{action:'query_memory',status:'completed',duration_ms:90}],
    suggestion:{should_reply:true,monologue:'我想先安慰，然后问问她。'},total_first_token_ms:null}
  });
  return nativeFetch(input, options);
};
""",
        )
        _navigate(browser, "/", location="/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
await wait(() => document.querySelectorAll('.console-overview-flow>li').length === 9,
  '九个活动阶段未渲染');
const flow = document.querySelector('.console-overview-flow');
const labels = [...flow.querySelectorAll(':scope > li > strong')].map(node => node.innerText);
const expected = ['收到消息','判断','规划','内心独白','向量召回',
  '表达选择','生成回复','其它','投递'];
if (JSON.stringify(labels) !== JSON.stringify(expected)) throw Error('活动阶段顺序不符：' + labels);
const detail = flow.innerText;
for (const value of ['我想先安慰，然后问问她。','查询记忆','0.8 秒','其它模型']) {
  if (!detail.includes(value)) throw Error('调用详情缺少：' + value);
}
if (detail.includes('完成')) throw Error('调用行不应展示完成状态词');
if (document.documentElement.scrollWidth > innerWidth) throw Error('调用详情导致横向溢出');
const running = flow.querySelector('.console-flow-call-timer .console-flow-cursor');
if (!running) throw Error('运行调用计时后没有光标');
if (!flow.querySelector('li[data-state="failed"]')) throw Error('投递失败状态被隐藏');
const calls = flow.closest('.ov-call-body');
const page = calls.closest('.console-route');
const headingRow = calls.closest('article').querySelector('.ov-card-head');
const blurred = node =>
  getComputedStyle(node.parentElement, '::before').backdropFilter.includes('blur(');
await wait(() => !page.inert, 'Overview ready');
const headingTop = headingRow.getBoundingClientRect().top;
if (blurred(calls)) throw Error('Call details must start clear');
calls.scrollTo({top: 40, behavior: 'instant'});
await wait(() => calls.scrollTop > 0 && blurred(calls), 'Show the call details blur');
if (blurred(page) || headingRow.getBoundingClientRect().top !== headingTop) {
  throw Error('Scrolling call details affected the page or the heading');
}
calls.scrollTo({top: 0, behavior: 'instant'});
await wait(() => !blurred(calls), 'Clear the call details blur');
return true;
""",
        )


@pytest.mark.parametrize(
    ("width", "height", "dark"),
    [(1280, 800, False), (1280, 800, True), (390, 844, False), (390, 844, True)],
)
def test_console_browser_pages_load_and_cached_switch_meets_budget(
    tmp_path: Path, built_console: None, width: int, height: int, dark: bool
) -> None:
    with (
        _console_service(
            tmp_path, ready_password=True, incremental_updates=width >= 500
        ) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as login_client,
    ):
        assert login_client.post("/api/login", json={"password": GOOD}).status_code == 200
        assert login_client.get("/api/status").json()["incremental_updates"] is (width >= 500)
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=login_client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/", location="/overview")
        _wait_head(browser, "总览")
        first_module_loads = cast(
            list[str],
            browser.evaluate("performance.getEntriesByType('resource').map(entry => entry.name)"),
        )
        assert any("/console/assets/overview-" in url for url in first_module_loads)
        assert not any(
            "/console/assets/timeline-" in url and "/console/assets/timeline-item-" not in url
            for url in first_module_loads
        )
        assert not any("/console/assets/persona-" in url for url in first_module_loads)
        assert all(
            "/api/" not in url
            or url.split("/api/", 1)[1].split("?", 1)[0]
            in {"status", "overview", "timeline", "theme-packs/active"}
            for url in first_module_loads
        )
        browser.command("Page.reload")
        _wait_for_reload(browser)
        elapsed = cast(
            float,
            _evaluate(
                browser,
                """
await wait(() => heading('总览') && text('测试状态') && link('/timeline'), '总览首屏');
await new Promise(requestAnimationFrame);
return performance.now();
""",
            ),
        )
        assert elapsed <= 1000, f"刷新到总览可操作耗时 {elapsed:.1f} ms（{width}px）"
        metrics = cast(
            dict[str, object],
            _evaluate(
                browser,
                f"""
const sample = {json.dumps(TIMELINE_TEXT)};
const theme = await wait(() => {{
  const toggle = document.querySelector('button[aria-label="深色主题"]');
  return toggle && !toggle.closest('[inert]') && toggle;
}}, '总览入场后主题可操作');
if ({json.dumps(dark)}) theme.click();
const expectedTheme = {json.dumps("dark" if dark else "light")};
await wait(() => document.documentElement.dataset.theme === expectedTheme, '主题未生效');
if (document.documentElement.scrollWidth > innerWidth) throw Error('页面出现横向溢出');
if (document.querySelector('[inert], #warmup-overlay')) throw Error('页面出现全屏预热');
const activate = async (path, title, content, observe = false) => {{
  const route = document.querySelector('.console-route');
  const skeleton = document.querySelector('.console-route-skeleton');
  const timing = {{path, url: null, dom: null, skeleton: null, reveal: null,
    visibility: document.visibilityState, maxFrameGap: 0}};
  let start;
  let frame;
  let lastFrame;
  const trackFrame = now => {{
    timing.maxFrameGap = Math.max(timing.maxFrameGap, now - lastFrame);
    lastFrame = now;
    frame = requestAnimationFrame(trackFrame);
  }};
  const observer = observe ? new MutationObserver(records => {{
    const elapsed = performance.now() - start;
    if (location.pathname !== path) return;
    timing.url ??= elapsed;
    if (timing.dom === null && route.dataset.page === path.slice(1) &&
        route.querySelector('h1')?.textContent.trim() === title &&
        route.textContent.includes(content)) {{
      timing.dom = elapsed;
    }}
    if (records.some(record => record.target === skeleton && record.oldValue !== null)) {{
      timing.skeleton ??= elapsed;
    }}
    if (timing.dom !== null && !route.hasAttribute('data-route-waiting')) timing.reveal ??= elapsed;
  }}) : null;
  observer?.observe(route, {{subtree: true, childList: true, characterData: true,
    attributes: true, attributeFilter: ['data-page', 'data-route-waiting']}});
  observer?.observe(skeleton, {{attributes: true, attributeOldValue: true,
    attributeFilter: ['hidden']}});
  if (observe) frame = requestAnimationFrame(trackFrame);
  start = performance.now();
  lastFrame = start;
  try {{
    link(path).click();
    await wait(() => {{
      if (location.pathname !== path) return false;
      if (observe) timing.url ??= performance.now() - start;
      return heading(title) && text(content);
    }}, title);
    const matched = performance.now() - start;
    await new Promise(requestAnimationFrame);
    const total = performance.now() - start;
    return {{...timing, start, matched, total}};
  }} finally {{
    observer?.disconnect();
    if (observe) cancelAnimationFrame(frame);
  }}
}};
await activate('/timeline', '时间线', sample);
await activate('/overview', '总览', '测试状态');
const count = () => performance.getEntriesByType('resource').filter(entry =>
  /\\/api\\/(overview|timeline)(\\?|$)/.test(entry.name)).length;
const before = count();
const longTasks = [];
const longTaskObserver = PerformanceObserver.supportedEntryTypes.includes('longtask')
  ? new PerformanceObserver(list => longTasks.push(...list.getEntries())) : null;
longTaskObserver?.observe({{type: 'longtask'}});
const samples = [];
for (let index = 0; index < 10; index++) {{
  samples.push(await activate('/timeline', '时间线', sample, true));
  samples.push(await activate('/overview', '总览', '测试状态', true));
}}
if (longTaskObserver) {{
  longTasks.push(...longTaskObserver.takeRecords());
  longTaskObserver.disconnect();
}}
const resources = performance.getEntriesByType('resource');
const durations = samples.map(sample => sample.total).sort((left, right) => left - right);
return {{p95: durations[Math.ceil(durations.length * 0.95) - 1], cachedRequests: count() - before,
  samples: samples.map((sample, index) => {{
    const end = sample.start + sample.total;
    return {{...sample, index: index + 1,
      resources: resources
        .filter(entry => entry.startTime >= sample.start && entry.startTime <= end)
        .map(entry => ({{path: new URL(entry.name).pathname, start: entry.startTime - sample.start,
          duration: entry.duration}})),
      longTasks: longTasks
        .filter(entry => entry.startTime < end && entry.startTime + entry.duration > sample.start)
        .map(entry => ({{start: entry.startTime - sample.start, duration: entry.duration}}))}};
  }})}};
""",
            ),
        )
        report = tmp_path / "console-cached-switch-metrics.json"
        report.write_text(
            json.dumps({"width": width, "dark": dark, "first_ms": elapsed, **metrics}, indent=2),
            encoding="utf-8",
        )
        p95 = cast(float, metrics["p95"])
        assert metrics["cachedRequests"] == 0, report
        assert p95 <= 300, f"缓存切页 p95 {p95:.1f} ms（{width}px）；{report}"
        print(
            f"{width}px dark={dark}: actionable {elapsed:.1f}ms; cached navigation p95 {p95:.1f}ms"
        )
        theme = "dark" if dark else "light"
        overview_image = tmp_path / f"console-{width}-{theme}-overview.png"
        overview_image.write_bytes(
            base64.b64decode(browser.command("Page.captureScreenshot")["data"])
        )
        _evaluate(
            browser,
            "link('/timeline').click(); await wait(() => heading('时间线'), '实时时间线');",
        )
        timeline_image = tmp_path / f"console-{width}-{theme}-timeline.png"
        timeline_image.write_bytes(
            base64.b64decode(browser.command("Page.captureScreenshot")["data"])
        )
        print(f"screenshots: {overview_image}; {timeline_image}")
        deadline = monotonic() + 5
        while not service.live.subscriber_count:
            assert monotonic() < deadline, "新壳没有订阅实时事件"
            sleep(0.01)
        service.timeline.append(
            "woke_up", "合成实时追加记录", ActorType.SYSTEM, visibility=VisibilityScope.USER_ONLY
        )
        _evaluate(browser, "await wait(() => text('合成实时追加记录'), '事件没有刷新活动页');")
