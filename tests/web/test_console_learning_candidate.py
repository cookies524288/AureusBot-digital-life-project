"""React 壳学习工作台宿主合同：按需 Shadow DOM、会话隔离和认证回跳。"""

from pathlib import Path
from time import sleep

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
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
      if (url.pathname.startsWith('/api/webui/') || url.pathname.startsWith('/api/resources/learning'))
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
