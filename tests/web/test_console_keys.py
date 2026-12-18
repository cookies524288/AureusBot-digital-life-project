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
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

DIALOG = """
const dialog = () => document.querySelector('dialog[open]');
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
            if trace.read_status != 200:
                return JSONResponse({"detail": "合成读取失败"}, status_code=trace.read_status)
        elif path.startswith("/api/keys"):
            trace.paths.append(path)
            if trace.hold_write:
                trace.received.set()
                assert await asyncio.to_thread(trace.release.wait, 10)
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


def enter_keys(browser: Browser) -> None:
    _navigate(browser, "/#keys", location="/keys")
    _form(browser, GOOD)
    _evaluate(browser, "await wait(() => heading('密钥库') && button('添加密钥'), '密钥库就绪');")


def input_fields(browser: Browser, **fields: str) -> None:
    result = browser.command(
        "Runtime.evaluate", expression="document.querySelector('dialog[open]')"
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
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="<b>合成条目</b>", value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + """
const old = field('value'), password = field('password');
if (old.type !== 'password') throw Error('密钥未遮蔽');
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
        _evaluate(browser, DIALOG + "submit();")
        assert trace.received.wait(5)
        assert browser.evaluate(SENSITIVE_EMPTY) is True
        trace.hold_write = False
        trace.release.set()
        _evaluate(
            browser,
            "await wait(() => text('密钥已保存。') && document.querySelector('.key-actions button[title=改名]:enabled'), '创建读回');",
        )
        rows = rig.service.view_keys()["entries"]
        assert len(rows) == 1 and set(rows[0]) == {"id", "name", "kind"}
        assert rows[0]["kind"] == "other"
        identifier = rows[0]["id"]
        assert (
            browser.evaluate("document.querySelector('.key-list h2').textContent")
            == "<b>合成条目</b>"
        )
        assert browser.evaluate("!document.querySelector('.key-list h2 b')")
        _evaluate(
            browser,
            """
const actions = [...document.querySelectorAll('.key-entry:first-child .key-actions button')];
const touch = innerWidth <= 820 ? 44 : 36;
if (actions.map(node => node.title).join() !== '改名,修改密钥值,删除')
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
            + "submit(); await wait(() => text('合成改名后') && document.querySelector('.key-actions button[title=改名]:enabled'), '改名回读');",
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
        assert browser.evaluate(SENSITIVE_EMPTY) is True
        input_fields(browser, value=secrets.token_urlsafe(), password=GOOD)
        _evaluate(
            browser,
            DIALOG
            + "submit(); await wait(() => text('密钥值已更新。') && document.querySelector('.key-actions button[title=删除]:enabled'), '改值回执');",
        )
        _evaluate(
            browser,
            DIALOG
            + "action('删除：合成改名后'); await wait(() => dialog()?.querySelector('[aria-label=\"关闭编辑\"]'), '删除弹窗'); action('关闭编辑');",
        )
        assert len(rig.service.view_keys()["entries"]) == 1
        _evaluate(browser, DIALOG + "action('删除：合成改名后');")
        input_fields(browser, password=GOOD)
        _evaluate(browser, DIALOG + "submit(); await wait(() => text('还没有密钥。'), '删除回读');")
        assert trace.paths == [
            "/api/keys",
            "/api/keys/rename",
            "/api/keys/update",
            "/api/keys/update",
            "/api/keys/remove",
        ]
        assert trace.reads == 5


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
            "!document.querySelector('.key-list') && location.pathname === '/keys'"
        )
        trace.read_status = 200
        rig.paths.master_key_file.unlink()
        _evaluate(
            browser,
            DIALOG + "await press('重新读取'); await wait(() => text('密钥库无法解锁'), '未解锁');",
        )
        assert browser.evaluate("!document.body.textContent.includes('还没有密钥。')")
        assert browser.evaluate("document.querySelector('.key-page header button').disabled")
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
        enter_keys(browser)
        _evaluate(browser, DIALOG + "await press('添加密钥');")
        input_fields(browser, name="合成回执条目", value=secrets.token_urlsafe(), password=GOOD)
        trace.read_status = 500
        _evaluate(
            browser, DIALOG + "submit(); await wait(() => text('已收到操作回执'), '读回失败');"
        )
        assert browser.evaluate("!document.querySelector('dialog[open]')")
        assert rig.service.view_keys()["entries"][0]["name"] == "合成回执条目"
        trace.read_status = 200
        _evaluate(
            browser,
            DIALOG
            + "await press('重新读取'); await wait(() => document.querySelector('.key-actions button[title=改名]:enabled'), '补读');",
        )
        assert trace.paths == ["/api/keys"]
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
