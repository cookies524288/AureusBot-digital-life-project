"""React 壳学习工作台宿主合同：按需 Shadow DOM、会话隔离和认证回跳。"""

import asyncio
from pathlib import Path
from threading import Event
from time import sleep

import httpx
import pytest
from starlette.responses import Response
from starlette.types import Scope

from aureus.web.learning_assets import _workbench_files
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


def test_learning_host_mounts_on_demand_leaves_reenters_and_preserves_theme(
    tmp_path: Path,
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const fetchBeforeLearning = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.pathname.startsWith('/api/webui/')) {
    if (url.pathname.endsWith('/workbench-ids/status'))
      return Promise.resolve(Response.json({done:0,total:0,finished:true,error:null}));
    if (url.pathname.endsWith('/chat-targets') || url.pathname.endsWith('/chats'))
      return Promise.resolve(Response.json({success:true,data:[]}));
    if (url.pathname.includes('/expression/list') || url.pathname.includes('/jargon/list') ||
        url.pathname.includes('/emoji/list'))
      return Promise.resolve(Response.json({success:true,data:[],total:0,page:1,page_size:20}));
    return Promise.resolve(Response.json({success:true,data:{}}));
  }
  return fetchBeforeLearning(input, options);
};
""",
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览');")
        _evaluate(
            browser,
            """
const assets = () => performance.getEntriesByType('resource')
  .filter(entry => entry.name.includes('/learning-workbench/workbench.js')).length;
if (document.querySelector('learning-workbench-host')) throw Error('学习工作台不应提前挂载');
if (assets() !== 0) throw Error('学习工作台不应提前加载');
document.documentElement.dataset.theme = 'dark';
link('/learning').click();
await wait(() => location.pathname === '/learning' &&
  document.querySelector('.learning-workbench-host')?.shadowRoot,
  '首次进入学习');
await wait(() => document.querySelector('.learning-workbench-host')?.shadowRoot?.
  querySelector('#root'),
  '工作台根节点');
    const workbenchLoads = () => performance.getEntriesByType('resource')
      .filter(entry => entry.name.includes('/learning-workbench/workbench.js')).length;
    await wait(() => workbenchLoads() === 1, '工作台脚本只加载一次');
if (document.documentElement.dataset.theme !== 'dark') throw Error('暗色主题丢失');
link('/overview').click();
await wait(() => location.pathname === '/overview' &&
  !document.querySelector('.learning-workbench-host'), '离开学习');
link('/learning').click();
await wait(() => location.pathname === '/learning' &&
  document.querySelector('.learning-workbench-host')?.shadowRoot?.querySelector('#root'),
  '重入学习');
    await wait(() => workbenchLoads() === 2, '迟到模块未复用旧会话');
""",
        )


def test_learning_host_401_returns_to_learning_login_destination(tmp_path: Path) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const fetchBeforeLearning = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.pathname.startsWith('/api/webui/') ||
      url.pathname.startsWith('/api/resources/learning'))
    return Promise.resolve(Response.json({detail:'合成会话失效'}, {status:401}));
  return fetchBeforeLearning(input, options);
};
""",
        )
        _navigate(browser, "/learning")
        sleep(4)
        location = browser.evaluate(
            "({path: location.pathname, next: new URLSearchParams(location.search).get('next')})"
        )
        assert location == {"path": "/auth", "next": "/learning"}


def test_learning_logout_clears_workbench_and_rejects_late_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hold_module = Event()
    module_held = Event()
    release_module = Event()
    get_response = _workbench_files.get_response

    async def delayed_response(path: str, scope: Scope) -> Response:
        response = await get_response(path, scope)
        if path == "workbench.js" and hold_module.is_set():
            hold_module.clear()
            assert response.status_code == 200
            module_held.set()
            assert await asyncio.to_thread(release_module.wait, 15), "未释放迟到的工作台模块"
        return response

    monkeypatch.setattr(_workbench_files, "get_response", delayed_response)
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch = window.fetch;
const fixture = window.learningFixture = {
  root: () => document.querySelector('.learning-workbench-host')?.shadowRoot
    ?.getElementById('root'),
  expression: '旧会话合成表达', ended: 0, listReads: [],
};
window.addEventListener('aureus-learning-session-end', () => fixture.ended++);
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (!path.startsWith('/api/webui/')) return nativeFetch(input, options);
  if (path.endsWith('/workbench-ids/status'))
    return Promise.resolve(Response.json({done:0,total:0,finished:true,error:null}));
  if (path.endsWith('/expression/list')) {
    fixture.listReads.push(fixture.expression);
    const item = {id:1,situation:'合成情境',style:fixture.expression,chat_id:'synthetic',
      last_active_time:1,create_date:1,checked:false,modified_by:null};
    return Promise.resolve(Response.json({success:true,data:[item],total:1,page:1,page_size:20}));
  }
  const data = path.endsWith('/stats/summary')
    ? {total:1,recent_7days:1,chat_count:1,top_chats:{}} : [];
  return Promise.resolve(Response.json({success:true,data}));
};
""",
        )
        _navigate(browser, "/auth?next=/learning", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
const fixture = learningFixture;
const oldRoot = await wait(() => fixture.root()?.textContent.includes(fixture.expression) &&
  fixture.root(), '旧会话表达已经显示');
const endedBefore = fixture.ended;
document.querySelector('.console-legacy-nav').open = true;
button('退出登录').click();
await wait(() => heading('登录 Aureus') && text('已退出登录'), '服务端成功退出');
if (fixture.ended <= endedBefore || oldRoot.isConnected || oldRoot.childElementCount)
  throw Error('退出后旧工作台没有被卸载并清空');
if ((await fetch('/api/status')).status !== 401) throw Error('服务器仍接受已退出的会话');
""",
        )
        hold_module.set()
        try:
            _form(browser, GOOD)
            assert module_held.wait(timeout=5), "学习工作台模块请求未到达合成服务"
            _evaluate(
                browser,
                """
const fixture = learningFixture;
fixture.pendingRoot = fixture.root();
const session = window.__aureusWorkbenchSession;
if (window.__aureusWorkbenchHost !== fixture.pendingRoot || !Number.isInteger(session))
  throw Error('旧模块未持有挂载会话');
fixture.pendingUrl = `/learning-workbench/workbench.js?session=${session}`;
document.querySelector('.console-legacy-nav').open = true;
button('退出登录').click();
await wait(() => heading('登录 Aureus') && text('已退出登录'), '加载期间退出成功');
if (fixture.pendingRoot.isConnected || window.__aureusWorkbenchHost ||
    window.__aureusWorkbenchSession !== undefined) throw Error('迟到模块的宿主仍有效');
fixture.expression = '新会话合成表达';
""",
            )
            _form(browser, GOOD)
            _evaluate(
                browser,
                """
await wait(() => location.pathname === '/learning' && learningFixture.root(), '新会话宿主');
if (learningFixture.root() === learningFixture.pendingRoot) throw Error('新会话复用旧宿主');
""",
            )
        finally:
            release_module.set()

        _evaluate(
            browser,
            """
const fixture = learningFixture;
const failure = await import(fixture.pendingUrl).then(() => null, error => error.message);
if (failure !== '学习工作台会话已结束。' || fixture.pendingRoot.childElementCount)
  throw Error(`迟到模块没有被会话检查拦下：${failure}`);
await wait(() => fixture.root()?.textContent.includes(fixture.expression), '新会话读取自己的表达');
if (fixture.root().textContent.includes('旧会话合成表达') ||
    !fixture.listReads.includes(fixture.expression))
  throw Error('新会话未隔离旧表达缓存');
""",
        )
