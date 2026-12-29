"""验证文字与图谱的生产入口、会话交接和单连接实时读取。"""

from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_graph_candidate import (
    CATEGORIES,
    CLIENT,
    MONITOR,
    _grant,
    _graph_service,
)
from tests.web.test_server import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_console_graph_text_handoff_routes_auth_and_navigation(
    tmp_path: Path, built_console: None, width: int
) -> None:
    live = LiveEventHub()
    with (
        _graph_service(tmp_path, None, live) as origin,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        _grant(client, origin, "合成实例", CATEGORIES)
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/graph")
        first = cast(
            float,
            _evaluate(
                browser,
                CLIENT
                + """
await wait(() => document.querySelector('form[aria-label=关系图]')
  && plot()?.querySelector('.ui-network-edge'), '图谱首屏');
checkReadOnlyGraph();
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('手机整页溢出');
if (!link('/memory') || !link('/memory/images') || !link('/keys') || !link('/prompts'))
  throw Error('其它入口被替换');
return performance.now();
""",
            ),
        )
        assert first <= 1000
        metrics = cast(
            dict[str, float],
            _evaluate(
                browser,
                CLIENT
                + """
const openText = () => document.querySelector('[aria-label=文字记忆结果]')
  && text('合成文字图谱入口');
const openGraph = () => document.querySelector('form[aria-label=关系图]')
  && plot()?.querySelector('.ui-network-edge');
const go = async (path, ready) => {
  const start = performance.now(); link(path).click();
  await wait(() => location.pathname === path && ready(), path);
  await new Promise(requestAnimationFrame); return performance.now() - start;
};
const textFirst = await go('/memory/text', openText);
const textReads = performance.getEntriesByType('resource').filter(entry =>
  new URL(entry.name).pathname === '/api/resources/memory').length;
const graphSamples = [], textSamples = [];
for (let index = 0; index < 20; index++) {
  graphSamples.push(await go('/memory/graph', openGraph));
  textSamples.push(await go('/memory/text', openText));
}
graphSamples.sort((left,right) => left-right); textSamples.sort((left,right) => left-right);
const after = performance.getEntriesByType('resource').filter(entry =>
  new URL(entry.name).pathname === '/api/resources/memory').length;
return {textFirst, graphP95:graphSamples[18], textP95:textSamples[18], textReads:after-textReads};
""",
            ),
        )
        assert metrics["textFirst"] <= 1000
        assert metrics["graphP95"] <= 300 and metrics["textP95"] <= 300
        assert metrics["textReads"] == 0
        print(f"{width}px 图谱首屏 {first:.1f}ms；热切换 {metrics}")
        _evaluate(
            browser,
            CLIENT
            + """
const cards = [...document.querySelectorAll('[aria-label=文字记忆结果] .ui-preview-card')];
const card = cards.find(item =>
  item.innerText.includes('合成文字图谱入口'));
card.querySelector('button').click();
await wait(() => button('图谱'), '文字详情图谱动作');
const reads = graphRequests.length;
button('图谱').click();
await wait(() => location.pathname === '/memory/graph' && plot() && sources().length === 1,
  '原关键词命中关系图');
if (document.querySelector('input[type=search]').value !== '合成关系') throw Error('未预填');
if (!graphRequests.slice(reads).some(([name, search]) => name === 'graph'
    && new URLSearchParams(search).get('q') === '合成关系')) throw Error('未执行查询');
if (location.href.includes(encodeURIComponent('合成关系')) ||
    JSON.stringify(history.state).includes('合成关系') ||
    localStorage.length || sessionStorage.length)
  throw Error('关键词被写入可回放存储');
(await wait(() => button('返回文字记忆'), '返回文字记忆按钮')).click();
await wait(() => document.querySelector('[aria-label=文字记忆结果]')
  && text('合成文字图谱入口'), '返回文字');
link('/memory/graph').click();
await wait(() => plot() && sources().length === 3, '第二次直接进入不复用关键词');
if (document.querySelector('input[type=search]').value) throw Error('重复使用交接');
""",
        )
        _evaluate(browser, CLIENT + "window.beforeEvent = graphRequests.length;")
        _grant(client, origin, "合成实例", [])
        live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            CLIENT
            + """
await wait(() => missing() && !plot() && graphRequests.length > beforeEvent, '资源事件撤权');
checkReadOnlyGraph();
(await wait(() => button('返回文字记忆'), '返回文字记忆按钮')).click();
await wait(() => document.querySelector('[aria-label=文字记忆结果]'), '从图谱离页');
window.afterLeave = graphRequests.length;
""",
        )
        live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            CLIENT
            + """
await sleep(200);
if (graphRequests.length !== afterLeave) throw Error('离页仍读图谱');
link('/memory/graph').click();
await wait(() => document.querySelector('form[aria-label=关系图]') && missing(),
  '重返图谱后读完授权');
""",
        )
        assert client.post("/api/logout").status_code == 200
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('button[aria-label=刷新关系图]:enabled'), '可刷新');
document.querySelector('button[aria-label=刷新关系图]:enabled').click();
await wait(() => heading('登录 Aureus'), '真实 401');
if (new URLSearchParams(location.search).get('next') !== '/memory/graph')
  throw Error(location.href);
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            CLIENT
            + """
await wait(() => location.pathname === '/memory/graph' && missing(), '登录回图谱');
if (document.querySelector('input[type=search]').value) throw Error('重新登录保留了查询');
""",
        )


def test_console_text_cold_load_and_expired_session_return(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _graph_service(tmp_path, None) as origin,
        _console_browser(tmp_path / "chrome", origin, 375, 844) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, "/memory/text")
        first = cast(
            float,
            _evaluate(
                browser,
                """
await wait(() => document.querySelector('[aria-label=文字记忆结果]')
  && text('合成文字图谱入口'), '文字冷首屏');
return performance.now();
""",
            ),
        )
        assert first <= 1000
        print(f"375px 文字冷首屏 {first:.1f}ms")
        assert client.post("/api/logout").is_success
        _evaluate(
            browser,
            """
document.querySelector('button[aria-label=刷新文字记忆]:enabled').click();
await wait(() => heading('登录 Aureus'), '真实文字 401');
if (new URLSearchParams(location.search).get('next') !== '/memory/text') throw Error('丢失目的地');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/memory/text' && text('合成文字图谱入口'), '登录回文字');
""",
        )
