"""新壳密钥的真实回环合同：只写临时 vault，不记录输入或回包。"""

# The browser scripts intentionally stay readable as JavaScript snippets.
# ruff: noqa: E501

import asyncio
import secrets
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import cast

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from tests.web.browser_harness import Browser, start_browser_server_thread
from tests.web.config_rig import ConfigRig
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _login_to,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

DIALOG = """
const dialog = () => document.querySelector('dialog[open]:has([data-key-sensitive])');
const field = name => dialog()?.querySelector(`[name=${name}]`);
const press = async label => (await wait(() => button(label), `按钮：${label}`)).click();
const action = label => { const node=document.querySelector(`[aria-label="${label}"]`); if(!node) throw Error(`missing action ${label}`); node.click(); };
const submit = () => dialog().querySelector('form').requestSubmit();
"""
SENSITIVE_EMPTY = (
    "[...document.querySelectorAll('[data-key-sensitive]')].every(input => !input.value)"
)


@dataclass
class KeysTrace:
    reads: int = 0
    paths: list[str] = field(default_factory=list)
    read_status: int = 200
    read_detail: str = "合成读取失败"
    hold_read: bool = False
    remote_write: bool = False
    incomplete_receipt: bool = False
    first_document_elapsed_ms: float | None = None
    hold_write: bool = False
    received: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)


@contextmanager
def keys_service(tmp_path: Path) -> Iterator[tuple[str, ConfigRig, KeysTrace]]:
    rig = ConfigRig(tmp_path / "temporary-vault")
    app = cast(FastAPI, rig.client.app)
    trace = KeysTrace()

    @app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path == "/" and request.method == "GET" and trace.first_document_elapsed_ms is None:
            started = monotonic()
            response = await call_next(request)
            trace.first_document_elapsed_ms = (monotonic() - started) * 1000
            return response
        if path == "/api/keys" and request.method == "GET":
            trace.reads += 1
            if trace.hold_read:
                trace.received.set()
                assert await asyncio.to_thread(trace.release.wait, 10)
            if trace.read_status != 200:
                return JSONResponse({"detail": trace.read_detail}, status_code=trace.read_status)
        elif path.startswith("/api/keys"):
            trace.paths.append(path)
            if trace.remote_write:
                request.scope["client"] = ("192.0.2.20", 50000)
            if trace.hold_write:
                trace.received.set()
                assert await asyncio.to_thread(trace.release.wait, 10)
            if trace.incomplete_receipt:
                response = await call_next(request)
                assert response.status_code == 200
                return JSONResponse({"ok": True})
        return await call_next(request)

    try:
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.02)
                yield origin, rig, trace
            finally:
                trace.release.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


def login_to_keys(browser: Browser) -> None:
    # 旧书签先替换为 /keys，随即转到登录页，轮询可能错过中间地址。
    _navigate(browser, "/#keys", location="/auth")
    assert browser.evaluate("new URL(location.href).searchParams.get('next')") == "/keys"
    _form(browser, GOOD)
    _evaluate(browser, "await wait(() => location.pathname === '/keys', '登录后返回密钥库');")


def enter_keys(browser: Browser) -> None:
    login_to_keys(browser)
    _evaluate(browser, "await wait(() => heading('密钥库') && button('添加密钥'), '密钥库就绪');")


def input_fields(browser: Browser, **fields: str) -> None:
    result = browser.command(
        "Runtime.evaluate",
        expression="document.querySelector('dialog[open]:has([data-key-sensitive])')",
    )
    assert "objectId" in result["result"], "密钥编辑框尚未打开"
    updated = browser.command(
        "Runtime.callFunctionOn",
        objectId=result["result"]["objectId"],
        functionDeclaration="""function(fields) {
          for (const [name, value] of Object.entries(fields)) {
            this.querySelector(`[name=${name}]`).value = value;
          }
        }""",
        arguments=[{"value": fields}],
    )
    assert "exceptionDetails" not in updated, "合成输入控件不可用"


def test_remote_key_write_displays_local_requirement_in_editor(
    tmp_path: Path, built_console: None
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 375, 844) as browser,
    ):
        enter_keys(browser)
        trace.remote_write = True
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="合成未写入条目", value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + """
submit();
await wait(() => dialog()?.querySelector('[role=alert]')?.innerText.includes('本机'), 'scope denial');
if (text('密钥已保存') || field('name').value !== '合成未写入条目' ||
    document.querySelectorAll('[role=alert]').length !== 1)
  throw Error('Invalid scope denial');
""",
        )
        assert browser.evaluate(SENSITIVE_EMPTY) is True
        assert trace.paths == ["/api/keys"]
        assert rig.service.view_keys()["entries"] == []


@pytest.mark.parametrize("width", [390, 1280])
def test_keys_metadata_crud_masking_and_cache(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, width, 800) as browser,
    ):
        cache_clear_started = monotonic()
        browser.command("Network.clearBrowserCache")
        cache_clear_elapsed_ms = (monotonic() - cache_clear_started) * 1000
        assert trace.first_document_elapsed_ms is None
        print(f"{width}px 首页首次导航前清理 HTTP 缓存（ms）：{cache_clear_elapsed_ms:.1f}")
        enter_keys(browser)
        metrics = _evaluate(
            browser,
            """
const first = performance.now();
const samples = [];
for (let index = 0; index < 20; index++) {
  link('/overview').click();
  await wait(() => heading('总览'), '总览');
  const start = performance.now();
  link('/keys').click();
  await wait(() => heading('密钥库') && button('添加密钥'), '缓存密钥列表');
  samples.push(performance.now() - start);
}
const phases = [];
for (const entry of [...performance.getEntriesByType('navigation'),
                     ...performance.getEntriesByType('resource')]) {
  if (entry.startTime > first || entry.responseEnd > first) continue;
  const url = new URL(entry.name);
  if (url.origin !== location.origin) continue;
  const path = url.pathname;
  let category;
  if (entry.entryType === 'navigation') category = 'document';
  else if (path === '/api/status') category = 'auth-status';
  else if (path === '/api/login') category = 'login';
  else if (path === '/api/theme-packs/active') category = 'theme-pack';
  else if (path === '/api/keys') category = 'keys';
  else if (path.startsWith('/console/assets/') && path.endsWith('.js')) category = 'script';
  else if (path.startsWith('/console/assets/') && path.endsWith('.css')) category = 'stylesheet';
  else continue;
  const phase = {category, start: entry.startTime, end: entry.responseEnd};
  if (category === 'document') {
    const {fetchStart, connectStart, connectEnd, requestStart, responseStart} = entry;
    phase.timing = {fetchStart, connectStart, connectEnd, requestStart, responseStart};
  }
  phases.push(phase);
}
return {first, p95:samples.sort((left, right) => left - right)[18], phases};
""",
        )
        assert isinstance(metrics, dict)
        print(f"{width}px 首屏分段（ms）：{metrics['phases']}")
        assert trace.first_document_elapsed_ms is not None
        print(f"{width}px 首次首页文档服务端耗时（ms）：{trace.first_document_elapsed_ms:.1f}")
        assert metrics["first"] <= 1_000 and metrics["p95"] <= 300, metrics
        assert trace.reads == 1
        print(f"密钥 {width}px：首屏 {metrics['first']:.1f}ms，20次 p95 {metrics['p95']:.1f}ms")
        assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert browser.evaluate("document.body.textContent.includes('还没有密钥。')")
        _evaluate(
            browser,
            """
await wait(() => !button('添加密钥').closest('[inert]'), '密钥页可交互');
const add = [...document.querySelectorAll('.console-route button')].filter(node =>
  node.ariaLabel?.includes('添加') && node.ariaLabel.includes('密钥'));
if (add.length !== 1 || add[0] !== button('添加密钥') || button('添加第一个密钥') ||
    text('这里仅显示名称和类型') || text('修改需要在本机操作') || text('共 0 项'))
  throw Error('Duplicate creation command or redundant guidance');
""",
        )
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="<b>合成条目</b>", value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + """
const old = field('value'), password = field('password');
if (old.type !== 'password') throw Error('密钥未遮蔽');
if (!password.required || password.type !== 'password' || password.hasAttribute('placeholder') ||
    !password.labels[0].innerText.includes('当前网页登录密码') ||
    !dialog().innerText.includes('仅限本机操作'))
  throw Error('Missing credential or scope');
action('关闭编辑');
await wait(() => !dialog(), '已关闭');
if (old.value || password.value) throw Error('取消后保留了敏感输入');
await press('添加密钥');
if (field('value').value || field('password').value) throw Error('再次打开非空');
""",
        )
        _evaluate(
            browser,
            DIALOG
            + """
field('kind').value = 'other'; field('kind').dispatchEvent(new Event('change',{bubbles:true}));
await wait(() => field('value')?.tagName === 'TEXTAREA', '其他类型支持多行');
""",
        )
        input_fields(
            browser, name="<b>合成条目</b>", value=secrets.token_urlsafe() + "\n ", password=GOOD
        )
        trace.hold_write = True
        _evaluate(
            browser,
            DIALOG
            + """
window.submitWidth = dialog().querySelector('button[type=submit]').getBoundingClientRect().width;
submit();
""",
        )
        assert trace.received.wait(5)
        assert browser.evaluate(SENSITIVE_EMPTY) is True
        assert browser.evaluate(
            "!!document.querySelector('dialog[open] button[type=submit][aria-disabled=true][aria-busy=true]')"
        )
        _evaluate(
            browser,
            DIALOG
            + """
const confirm = dialog().querySelector('button[type=submit]');
if (Math.abs(confirm.getBoundingClientRect().width - window.submitWidth) > 1)
  throw Error('Pending text changed the action width');
confirm.focus();
confirm.click();
submit();
await new Promise(requestAnimationFrame);
if (confirm !== document.activeElement) throw Error('Pending action lost focus');
""",
        )
        assert trace.paths == ["/api/keys"]
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        assert browser.evaluate(
            "!!document.querySelector('dialog[open][aria-busy=true] button:disabled')"
        )
        trace.hold_write = False
        trace.release.set()
        _evaluate(
            browser,
            "await wait(() => text('密钥已保存。') && document.querySelector('[aria-label=密钥列表] button[data-tooltip=改名]:enabled'), '创建读回');",
        )
        rows = rig.service.view_keys()["entries"]
        assert len(rows) == 1 and set(rows[0]) == {"id", "name", "kind"}
        assert rows[0]["kind"] == "other"
        identifier = rows[0]["id"]
        assert (
            browser.evaluate("document.querySelector('[aria-label=密钥列表] h2').textContent")
            == "<b>合成条目</b>"
        )
        assert browser.evaluate("!document.querySelector('[aria-label=密钥列表] h2 b')")
        _evaluate(
            browser,
            """
const actions = [...document.querySelectorAll('[aria-label=密钥列表] li:first-child button')];
const touch = innerWidth <= 820 ? 44 : 36;
if (actions.map(node => node.dataset.tooltip).join() !== '改名,修改密钥值,删除')
  throw Error('Key actions in unexpected order');
for (const action of actions) {
  const icon = action.querySelector('.ui-icon');
  if (action.innerText.trim() || !action.ariaLabel.includes('<b>合成条目</b>') ||
      action.offsetWidth < touch || action.offsetHeight < touch ||
      icon?.getBoundingClientRect().width !== 16 || icon.getBoundingClientRect().height !== 16)
    throw Error('Key action size or accessible name');
}
if (!actions[2].classList.contains('ui-btn-danger') ||
    new Set(actions.map(node => node.querySelector('path').getAttribute('d'))).size !== 3)
  throw Error('Key actions need distinct icons and delete treatment');
""",
        )
        _evaluate(browser, DIALOG + "action('改名：<b>合成条目</b>');")
        input_fields(browser, name="合成改名后", password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + "submit(); await wait(() => text('合成改名后') && document.querySelector('[aria-label=密钥列表] button[data-tooltip=改名]:enabled'), '改名回读');",
        )
        assert rig.service.view_keys()["entries"] == [
            {"id": identifier, "name": "合成改名后", "kind": "other"}
        ]
        _evaluate(browser, DIALOG + "action('修改密钥值：合成改名后');")
        input_fields(browser, value=secrets.token_urlsafe(), password=secrets.token_urlsafe())
        _evaluate(
            browser,
            DIALOG
            + "submit(); await wait(() => dialog()?.querySelector('[role=alert]'), '拒绝密码');",
        )
        _evaluate(
            browser,
            DIALOG
            + """
const input = field('password');
const descriptions = input.getAttribute('aria-describedby').split(' ').map(id => document.getElementById(id));
if (input.ariaInvalid !== 'true' || !descriptions.some(node => node.innerText.includes('密码不对')) ||
    !descriptions.some(node => node.innerText.includes('仅限本机操作')) ||
    dialog().querySelectorAll('[role=alert]').length !== 1 || !document.querySelector('[aria-label=密钥列表]'))
  throw Error('Password error must remain local to the field');
""",
        )
        assert browser.evaluate(SENSITIVE_EMPTY) is True
        input_fields(browser, value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + "submit(); await wait(() => text('密钥值已更新。') && document.querySelector('[aria-label=密钥列表] button[data-tooltip=删除]:enabled'), '改值回执');",
        )
        _evaluate(
            browser,
            DIALOG
            + "action('删除：合成改名后'); await wait(() => dialog()?.querySelector('[aria-label=\"关闭编辑\"]'), '删除弹窗'); action('关闭编辑');",
        )
        assert len(rig.service.view_keys()["entries"]) == 1
        _evaluate(
            browser,
            DIALOG
            + """
action('删除：合成改名后');
await wait(() => dialog() && field('password'), '确认删除');
const pairs = [...dialog().querySelectorAll('dt')].map(node => [node.innerText, node.nextElementSibling.innerText]);
if (JSON.stringify(pairs) !== JSON.stringify([['名称','合成改名后'],['类型','其他']]) ||
    !dialog().innerText.includes('相关功能将无法使用此密钥') || !field('password').required ||
    !dialog().innerText.includes('仅限本机操作') || !button('确定删除'))
  throw Error('Missing identity, consequence or confirmation');
""",
        )
        input_fields(browser, password=GOOD)
        _evaluate(browser, DIALOG + "submit(); await wait(() => text('还没有密钥。'), '删除回读');")
        _evaluate(
            browser,
            "await wait(() => document.activeElement === button('添加密钥'), '删除后回到添加按钮');",
        )
        assert trace.paths == [
            "/api/keys",
            "/api/keys/rename",
            "/api/keys/update",
            "/api/keys/update",
            "/api/keys/remove",
        ]
        assert trace.reads == 5


@pytest.mark.parametrize("width", [375, 1280])
def test_keys_escape_and_delete_focus_on_adjacent_row(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, width, 800) as browser,
    ):
        for name in ("中文名称" * 16, "long_resource_identifier_" * 4, "第三项"):
            rig.service.create_key(name, "api_key", secrets.token_urlsafe())
        enter_keys(browser)
        _evaluate(
            browser,
            """
const list = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label=密钥列表]'), 'keys');
const actions = list.querySelectorAll('button[data-tooltip=删除]');
if (actions.length !== 3) throw Error('Expected three test keys');
await document.fonts.ready;
for (const [theme, density] of [['dark', 'compact'], ['light', 'spacious']]) {
  Object.assign(document.documentElement.dataset, {theme, density});
  if (list.scrollWidth > list.clientWidth + 1 || document.documentElement.scrollWidth > innerWidth)
    throw Error('Key list overflow');
  for (const button of list.querySelectorAll('button')) {
    const rect = button.getBoundingClientRect();
    if (rect.left < 0 || rect.right > innerWidth || !rect.width) throw Error('Clipped action');
  }
}
window.removedKey = actions[1];
window.adjacentKey = actions[2].closest('li').querySelector('button[data-tooltip=改名]');
window.removedKey.focus();
window.removedKey.click();
await wait(() => document.activeElement.matches('dialog[open] input[name=password]'), 'focus');
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        _evaluate(
            browser,
            """
await wait(() => document.activeElement === window.removedKey, 'focus after Escape');
window.removedKey.click();
await wait(() => document.activeElement.matches('dialog[open] input[name=password]'), 'reopen');
""",
        )
        input_fields(browser, password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + """
submit();
await wait(() => !window.removedKey.isConnected &&
  document.activeElement === window.adjacentKey, 'focus next key');
""",
        )
        assert trace.paths == ["/api/keys/remove"]
        assert len(rig.service.view_keys()["entries"]) == 2


def test_keys_broken_vault_and_exact_relogin(tmp_path: Path, built_console: None) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 390, 800) as browser,
    ):
        rig.service.create_key("临时条目", "api_key", secrets.token_urlsafe())
        enter_keys(browser)
        _evaluate(browser, "await wait(() => text('临时条目'), '有缓存的密钥');")
        trace.read_status = 403
        _evaluate(
            browser,
            """
const now = Date.now.bind(Date);
Date.now = () => now() + 31_000;
link('/overview').click(); await wait(() => heading('总览'), '离开密钥');
link('/keys').click();
""",
        )
        _evaluate(browser, "await wait(() => text('合成读取失败'), '浏览器显示权限错误');")
        assert browser.evaluate(
            "!document.querySelector('[aria-label=密钥列表]') && location.pathname === '/keys'"
        )
        trace.read_status = 200
        rig.paths.master_key_file.unlink()
        _evaluate(
            browser,
            DIALOG + "await press('重新读取'); await wait(() => text('密钥库无法解锁'), '未解锁');",
        )
        assert browser.evaluate("!document.body.textContent.includes('还没有密钥。')")
        assert browser.evaluate(
            "document.querySelector('[aria-labelledby=keys-title] header button').disabled"
        )
        rig.sessions.revoke_all()
        _navigate(browser, "/keys?expired=1", location="/keys")
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/auth' && "
            "new URLSearchParams(location.search).get('next') === '/keys', '401精确回跳');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/keys' && text('密钥库无法解锁'), "
            "'恢复到密钥页');",
        )


def test_keys_write_receipt_retries_only_read_and_clears_expired_form(
    tmp_path: Path, built_console: None
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 390, 800) as browser,
    ):
        # The offline service reports restart_required instead of applying changes to a resolver.
        rig.service.key_resolver = None
        enter_keys(browser)
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="合成回执条目", value=secrets.token_urlsafe(), password=GOOD)
        trace.read_status = 500
        _evaluate(
            browser,
            DIALOG
            + "submit(); await wait(() => text('已保存，列表刷新失败') && text('重启后生效'), '读回失败');",
        )
        assert browser.evaluate("!document.querySelector('dialog[open]')")
        assert rig.service.view_keys()["entries"][0]["name"] == "合成回执条目"
        assert trace.reads == 2 and trace.paths == ["/api/keys"]
        trace.read_status = 200
        _evaluate(
            browser,
            DIALOG
            + "await press('重新读取'); await wait(() => document.querySelector('[aria-label=密钥列表] button[data-tooltip=改名]:enabled'), '补读');",
        )
        assert trace.paths == ["/api/keys"]
        assert trace.reads == 3
        assert browser.evaluate(
            "document.body.innerText.includes('重启后生效') && !document.body.innerText.includes('列表刷新失败')"
        )
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="不会写入的草稿", value=secrets.token_urlsafe(), password=GOOD)
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            DIALOG
            + """
window.formRefs = [field('value'), field('password')];
submit();
await wait(() => location.pathname === '/auth' &&
  new URLSearchParams(location.search).get('next') === '/keys', '写入401');
if (window.formRefs.some(input => input.value)) throw Error('失效后输入仍存在');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/keys' && heading('密钥库'), '登录回读');",
        )
        assert browser.evaluate("!document.querySelector('dialog[open]')")
        assert len(rig.service.view_keys()["entries"]) == 1


def test_first_key_read_failure_then_empty_list(tmp_path: Path, built_console: None) -> None:
    with (
        keys_service(tmp_path) as (origin, _, trace),
        _console_browser(tmp_path / "browser", origin, 375, 800) as browser,
    ):
        trace.read_status = 500
        login_to_keys(browser)
        _evaluate(
            browser,
            """
await wait(() => text('合成读取失败') && button('重新读取') && !button('重新读取').closest('[inert]'), 'first read failure');
if (text('还没有密钥') || button('添加密钥') || document.querySelector('dialog[open]'))
  throw Error('Failed reads must not imply an empty vault or open a dialog');
""",
        )
        assert trace.reads == 1 and not trace.paths
        trace.read_status = 200
        _evaluate(
            browser,
            """
const action = button('重新读取');
action.focus();
if (action !== document.activeElement) throw Error('Retry not interactive');
action.click();
await wait(() => text('还没有密钥') && button('添加密钥'), 'successful empty response');
if (action !== document.activeElement || text('合成读取失败')) throw Error('Retry lost focus or failed to recover');
""",
        )
        assert trace.reads == 2 and not trace.paths


@pytest.mark.parametrize("width", [375, 1280])
def test_key_refresh_keeps_every_frame_stable(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, width, 800) as browser,
    ):
        for index in range(18):
            rig.service.create_key(f"合成列表项{index:02d}", "api_key", secrets.token_urlsafe())
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        enter_keys(browser)
        trace.read_status = 500
        trace.read_detail = "合成读取失败" * 240
        trace.hold_read = True
        _evaluate(
            browser,
            """
const list = await wait(() => document.querySelector('.console-route:not([inert]) [aria-label=密钥列表]'), 'keys');
await document.fonts.ready;
const viewport = list.closest('.console-route');
const headings = [...list.querySelectorAll('h2')];
viewport.scrollTop = headings[3].getBoundingClientRect().top - viewport.getBoundingClientRect().top - 8;
const frame = () => new Promise(requestAnimationFrame);
await frame(); await frame();
const first = headings.find(node => node.getBoundingClientRect().top >= viewport.getBoundingClientRect().top);
if (!first || !viewport.scrollTop || first.getBoundingClientRect().bottom > viewport.getBoundingClientRect().bottom)
  throw Error('Missing visible anchor');
const focused = first.closest('li').querySelector('button');
focused.focus({preventScroll:true});
const selection = window.getSelection();
const anchor = first.firstChild;
selection.setBaseAndExtent(anchor, 0, anchor, 3);
const coordinates = () => {
  const range = document.createRange();
  range.selectNodeContents(first);
  const {x, y} = range.getBoundingClientRect();
  return [x, y, viewport.scrollTop, viewport.scrollLeft, scrollY, scrollX];
};
const initial = coordinates();
const metrics = {dx:0, dy:0, scroll:0, changedFocus:0, changedSelection:0, phases:{}};
const status = document.querySelector('[aria-label=密钥列表状态]');
const action = button('刷新列表');
function record() {
  const [x,y,...offsets] = coordinates();
  const phase = action.ariaBusy === 'true' ? 'pending' : status.dataset.phase;
  metrics.phases[phase] = (metrics.phases[phase] || 0) + 1;
  metrics.dx = Math.max(metrics.dx, Math.abs(x-initial[0]));
  metrics.dy = Math.max(metrics.dy, Math.abs(y-initial[1]));
  metrics.scroll = Math.max(metrics.scroll, ...offsets.map((offset,i) => Math.abs(offset-initial[i+2])));
  if (document.activeElement !== focused) metrics.changedFocus++;
  if (selection.anchorNode !== anchor || selection.focusNode !== anchor ||
      selection.anchorOffset !== 0 || selection.focusOffset !== 3) metrics.changedSelection++;
  window.frameId = requestAnimationFrame(record);
}
window.finishReading = () => {cancelAnimationFrame(window.frameId); return metrics;};
record();
action.click();
await wait(() => metrics.phases.pending >= 2, 'pending frames');
action.click();
""",
        )
        assert trace.received.wait(5)
        trace.hold_read = False
        trace.release.set()
        _evaluate(
            browser,
            """
await wait(() => text('列表刷新失败') && button('重新读取'), 'stale response');
if (document.querySelector('dialog[open]') || document.querySelectorAll('[aria-label=密钥列表] li').length !== 18)
  throw Error('Stale results should remain readable without a dialog');
document.activeElement.click();
await new Promise(requestAnimationFrame);
if (document.querySelector('dialog[open]')) throw Error('Stale rows must not launch writes');
""",
        )
        assert trace.reads == 2
        trace.read_status = 200
        metrics = _evaluate(
            browser,
            """
button('重新读取').click();
await wait(() => button('刷新列表') && !text('列表刷新失败'), 'recovered');
await new Promise(requestAnimationFrame); await new Promise(requestAnimationFrame);
return window.finishReading();
""",
        )
        assert isinstance(metrics, dict)
        print(f"keys {width}px {metrics}")
        assert metrics["dx"] <= 1 and metrics["dy"] <= 1
        assert metrics["scroll"] == metrics["changedFocus"] == metrics["changedSelection"] == 0
        assert set(metrics["phases"]) == {"idle", "pending", "stale"}
        assert trace.reads == 3 and not trace.paths
        trace.read_status = 500
        _evaluate(
            browser,
            """
document.querySelector('.console-route').scrollTop = 0;
button('刷新列表').click();
const trigger = await wait(() => document.querySelector('[aria-label=密钥列表状态详情]'), 'detail');
trigger.focus();
trigger.click();
const detail = trigger.popoverTargetElement;
await wait(() => detail.matches(':popover-open'), 'popover');
const rect = detail.getBoundingClientRect();
if (rect.left < 0 || rect.right > innerWidth || rect.top < 0 || rect.bottom > innerHeight ||
    detail.scrollHeight <= detail.clientHeight || detail.scrollWidth > detail.clientWidth)
  throw Error('Unreadable detail');
detail.focus();
detail.scrollTop = detail.scrollHeight;
if (!detail.scrollTop) throw Error('Long detail cannot scroll');
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        _evaluate(
            browser,
            """
const trigger = document.querySelector('[aria-label=密钥列表状态详情]');
await wait(() => document.activeElement === trigger && !document.querySelector(':popover-open'),
  'Escape returns to the detail trigger');
""",
        )
        assert trace.reads == 4 and not trace.paths


@pytest.mark.parametrize("width", [375, 1280])
def test_key_editor_scopes_refresh_and_purges_denied_drafts(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, width, 800) as browser,
    ):
        rig.service.create_key("已授权条目", "api_key", secrets.token_urlsafe())
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        enter_keys(browser)
        _evaluate(
            browser, DIALOG + "await press('添加密钥'); await wait(() => field('name'), 'editor');"
        )
        input_fields(browser, name="保留这条草稿", value=secrets.token_urlsafe(), password=GOOD)
        trace.read_status = 500
        _evaluate(
            browser,
            DIALOG
            + """
await document.fonts.ready;
const name = field('name');
name.focus();
name.setSelectionRange(1, 4);
const body = name.closest('.ui-dialog-body');
const {x, y} = name.getBoundingClientRect();
const top = body.scrollTop;
const state = {dx:0, dy:0, scroll:0, changed:0};
function measure() {
  const rect = name.getBoundingClientRect();
  state.dx = Math.max(state.dx, Math.abs(rect.x-x));
  state.dy = Math.max(state.dy, Math.abs(rect.y-y));
  state.scroll = Math.max(state.scroll, Math.abs(body.scrollTop-top));
  if (document.activeElement !== name || name.value !== '保留这条草稿' ||
      name.selectionStart !== 1 || name.selectionEnd !== 4) state.changed++;
  window.frameId = requestAnimationFrame(measure);
}
window.finishEditor = () => {cancelAnimationFrame(window.frameId); return state;};
measure();
action('刷新密钥列表');
await wait(() => dialog()?.innerText.includes('列表刷新失败'), 'editor read failed');
if (document.querySelector('[aria-label=密钥列表状态] [role=status]').textContent ||
    !dialog().querySelector('button[type=submit]').disabled ||
    !dialog().querySelector('[aria-label=重新读取]')) throw Error('Editor must own the retry');
submit();
await new Promise(requestAnimationFrame);
""",
        )
        assert trace.reads == 2 and not trace.paths
        trace.read_status = 200
        metrics = _evaluate(
            browser,
            DIALOG
            + """
dialog().querySelector('[aria-label=重新读取]').click();
await wait(() => !text('列表刷新失败') && !dialog().querySelector('button[type=submit]').disabled, 'editor recovered');
await new Promise(requestAnimationFrame);
if (!field('value').value || !field('password').value) throw Error('Refresh discarded pending input');
return window.finishEditor();
""",
        )
        assert isinstance(metrics, dict)
        print(f"editor {width}px {metrics}")
        assert (
            metrics["dx"] <= 1
            and metrics["dy"] <= 1
            and metrics["scroll"] == metrics["changed"] == 0
        )
        trace.read_status = 403
        _evaluate(
            browser,
            DIALOG
            + """
const previousInputs = [field('value'), field('password')];
action('刷新密钥列表');
await wait(() => text('合成读取失败') && !dialog(), 'access revoked');
if (text('已授权条目') || previousInputs.some(input => input.value) || document.querySelector('[name=name]'))
  throw Error('Denied read leaked content');
""",
        )
        assert trace.reads == 4 and not trace.paths


@pytest.mark.parametrize("escape_pending", [False, True])
def test_keys_incomplete_receipt_cannot_resubmit(
    tmp_path: Path, built_console: None, escape_pending: bool
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 375, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
window.WebSocket = class extends WebSocket {
  constructor(...args) { super(...args); window.connection = this; }
};
""",
        )
        enter_keys(browser)
        _evaluate(
            browser,
            DIALOG
            + """
await wait(() => window.connection?.readyState === WebSocket.OPEN, 'live updates ready');
await press('添加密钥');
""",
        )
        assert trace.reads == 1 and not trace.paths
        input_fields(browser, name="待核对合成条目", value=secrets.token_urlsafe(), password=GOOD)
        trace.incomplete_receipt = True
        _evaluate(
            browser,
            DIALOG
            + """
submit();
await wait(() => dialog()?.innerText.includes('写入结果未确认'), 'unconfirmed write');
// The server publishes the write even when the HTTP receipt is incomplete.
await wait(() => document.querySelector('[aria-label=密钥列表] h2')?.textContent === '待核对合成条目' &&
  dialog()?.querySelector('[aria-label=重新读取]')?.getAttribute('aria-busy') === 'false', 'automatic refresh');
if (text('已保存') || !dialog().querySelector('button[type=submit]').disabled ||
    !dialog().innerText.includes('写入结果未确认，请重新读取') ||
    field('name').value !== '待核对合成条目') throw Error('Unconfirmed write was presented as success');
""",
        )
        assert browser.evaluate(SENSITIVE_EMPTY)
        assert trace.reads == 2 and trace.paths == ["/api/keys"]
        assert len(rig.service.view_keys()["entries"]) == 1
        input_fields(browser, value=secrets.token_urlsafe(), password=GOOD)
        trace.hold_read = True
        _evaluate(
            browser,
            DIALOG
            + """
submit();
const retry = dialog().querySelector('[aria-label=重新读取]');
retry.focus();
retry.click();
await wait(() => retry.getAttribute('aria-busy') === 'true', 'manual reread pending');
if (retry !== document.activeElement || !dialog().querySelector('button[type=submit]').disabled ||
    text('已保存')) throw Error('Pending reread lost the editor state');
""",
        )
        assert trace.received.wait(5)
        assert trace.reads == 3 and trace.paths == ["/api/keys"]
        if escape_pending:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key="Escape",
                    code="Escape",
                    windowsVirtualKeyCode=27,
                )
            _evaluate(
                browser,
                DIALOG
                + """
await wait(() => !dialog(), 'Esc while rereading');
if (button('添加密钥')?.ariaDisabled !== 'true' || !text('写入结果未确认，请重新读取') || text('已保存'))
  throw Error('Esc bypassed the pending reread');
""",
            )
        trace.release.set()
        if not escape_pending:
            _evaluate(
                browser,
                DIALOG
                + """
const retry = dialog().querySelector('[aria-label=重新读取]');
await wait(() => dialog()?.innerText.includes('关闭后核对列表'), 'reread only');
if (retry !== document.activeElement || text('已保存') || !dialog().querySelector('button[type=submit]').disabled)
  throw Error('Metadata read cannot prove the value was saved');
submit();
action('关闭编辑');
""",
            )
        _evaluate(
            browser,
            DIALOG
            + """
await wait(() => !dialog() && text('待核对合成条目') && text('写入结果未确认，请核对列表') &&
  button('添加密钥')?.ariaDisabled !== 'true', 'inspect list');
await press('添加密钥');
await wait(() => dialog() && !field('name').value, 'new editor after verification');
""",
        )
        assert trace.reads == 3 and trace.paths == ["/api/keys"]


def test_key_field_rejections_preserve_the_name_and_clear_sensitive_inputs(
    tmp_path: Path, built_console: None
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 375, 800) as browser,
    ):
        rig.service.create_key("已用名称", "api_key", secrets.token_urlsafe())
        enter_keys(browser)
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        for rejected, name, value in (
            ("name", "已用名称", secrets.token_urlsafe()),
            ("value", "未用名称", "   "),
        ):
            input_fields(browser, name=name, value=value, password=GOOD)
            _evaluate(
                browser,
                DIALOG
                + f"const rejected = field('{rejected}');"
                + """
const draft = field('name').value;
submit();
await wait(() => rejected.ariaInvalid === 'true' && !dialog().querySelector('fieldset').disabled, 'field error');
const error = document.getElementById(rejected.getAttribute('aria-describedby'));
if (!error?.querySelector('[role=alert]') || !error.innerText || field('name').value !== draft ||
    dialog().querySelectorAll('[role=alert]').length !== 1) throw Error('Rejected draft lost field association');
""",
            )
            assert browser.evaluate(SENSITIVE_EMPTY)
        assert trace.reads == 1 and trace.paths == ["/api/keys"] * 2
        assert len(rig.service.view_keys()["entries"]) == 1


def test_nested_key_editor_uncertain_receipt_keeps_provider_draft(
    tmp_path: Path, built_console: None
) -> None:
    with (
        keys_service(tmp_path) as (origin, rig, trace),
        _console_browser(tmp_path / "browser", origin, 375, 800) as browser,
    ):
        _login_to(browser, "/models")
        _evaluate(
            browser,
            DIALOG
            + """
const add = await wait(() => {
  const action = button('添加厂商');
  return action?.closest('.console-route:not([inert])') && action;
}, 'provider');
add.click();
const outer = await wait(() => document.querySelector('dialog[open] input[name=name]'), 'outer editor');
outer.value = '外层草稿';
await press('新增 API 密钥');
await wait(dialog, 'key editor');
""",
        )
        input_fields(browser, name="嵌套合成条目", value=secrets.token_urlsafe(), password=GOOD)
        trace.incomplete_receipt = True
        _evaluate(
            browser,
            DIALOG
            + """
submit();
await wait(() => dialog()?.innerText.includes('写入结果未确认'), 'unconfirmed nested write');
if (!dialog().querySelector('button[type=submit]').disabled || field('name').value !== '嵌套合成条目')
  throw Error('Nested editor repeated the write or removed the draft');
""",
        )
        assert browser.evaluate(SENSITIVE_EMPTY)
        input_fields(browser, value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + """
submit();
dialog().querySelector('[aria-label=关闭编辑]').click();
await wait(() => !dialog(), 'close nested editor');
if (document.querySelector('dialog[open] input[name=name]').value !== '外层草稿' ||
    text('新密钥已单独存入密钥库')) throw Error('Provider changed after an unconfirmed write');
""",
        )
        assert trace.paths == ["/api/keys"]
        assert len(rig.service.view_keys()["entries"]) == 1
