"""用独立新壳组件、合成数据库和真实图谱 API 验证图谱读取。"""

import json
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from typing import Any, cast

import httpx
import pytest
import uvicorn
from starlette.staticfiles import StaticFiles

from aureus.channels import WebChannel
from aureus.heartbeat.live import LiveEventHub
from aureus.memory import HistoricalMemory, MemoryGraphSource, MemoryIndex, MemorySource
from aureus.timeline import ActorType
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_console_memory_text_candidate import CONSOLE, INPUT
from tests.web.test_memory_graph_api import GRANTS, _publish_trusted
from tests.web.test_server import GOOD, FakeHeartbeat, Rig, set_password

pytestmark = pytest.mark.browser
FIXTURE = "/__graph/src/routes/memory/graph-fixture.html"
CATEGORIES = ["entities", "relations", "evidence"]
CLIENT = """
const plot = () => document.querySelector('.ui-network svg');
const sources = () => [...document.querySelectorAll('[aria-label=当前页图谱列表] button')];
const detail = () => document.querySelector('dialog[open]');
const missing = () => text('当前没有获准的图谱资料。');
const checkReadOnlyGraph = () => {
  if (/管理图谱展示授权|保存展示授权|撤回本批授权|仅控制图谱展示/.test(document.body.textContent)
      || document.querySelector('input[name=entities],input[name=relations],input[name=evidence]'))
    throw Error('仍有图谱授权管理或内部控件');
  if (graphRequests.some(([name]) => name === 'grants')) throw Error('页面访问了图谱授权管理接口');
};
const changed = () => {
  const channel = new BroadcastChannel('memory-graph-grants');
  channel.postMessage('changed'); channel.close();
};
"""
MONITOR = """
window.graphRequests = [];
window.graphHold = null;
window.graphRelease = null;
const realGraphFetch = window.fetch;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (!url.pathname.startsWith('/api/resources/memory/graph'))
    return realGraphFetch(input, options);
  const name = url.pathname.startsWith('/api/resources/memory/graph/grants')
    ? 'grants' : url.pathname.split('/').at(-1);
  graphRequests.push([name, url.search]);
  const response = await realGraphFetch(input, options);
  if (name === graphHold) {
    graphHold = null;
    const replacement = await new Promise(resolve => { graphRelease = resolve; });
    if (replacement) return replacement;
  }
  return response;
};
"""


@pytest.fixture(scope="module")
def graph_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("graph-assets")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({base:'/__graph/',build:"
            f"{{outDir:{json.dumps(output.as_posix())},"
            "rollupOptions:{input:'src/routes/memory/graph-fixture.html'}}});",
        ],
        cwd=CONSOLE,
        check=True,
        timeout=30,
    )
    return output


def _publish_paged(memory: MemoryIndex) -> None:
    sources = [MemorySource("分页批次", "memory", "entities", (index,)) for index in range(18)]
    memory.publish(
        (HistoricalMemory(source, "分页原件") for source in sources),
        snapshot=("分页批次", "合成分页指纹"),
        graph_sources=(
            MemoryGraphSource(source, "entity", "active", name=f"分页实体{index:02}")
            for index, source in enumerate(sources)
        ),
    )


@contextmanager
def _graph_service(
    tmp_path: Path, assets: Path | None, live: LiveEventHub | None = None
) -> Iterator[str]:
    rig = Rig(tmp_path)
    memory = MemoryIndex(tmp_path / "aureus.db", rig.timeline, rig.clock)
    memory.open()
    try:
        set_password(rig)
        _publish_trusted(memory)
        _publish_paged(memory)
        memory.publish(
            [
                HistoricalMemory(
                    MemorySource("当前实例", "memory", "paragraphs", (1,)),
                    "合成文字图谱入口",
                    actor_label="合成关系 别名",
                    recorded_at=rig.clock.now(),
                )
            ]
        )
        rig.timeline.append("woke_up", "图谱合成总览", ActorType.SYSTEM)
        heartbeat = FakeHeartbeat()
        app = build_web_app(
            config=rig.config,
            auth=rig.auth,
            channel=WebChannel(heartbeat),
            heartbeat=cast(Any, heartbeat),
            live_hub=live,
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
                resource_memory=memory,
            ),
            services=WebServiceDeps(
                memory_graph_display=memory.graph_display,
            ),
        )
        if assets is not None:
            app.mount("/__graph", StaticFiles(directory=assets))
            app.router.routes.insert(0, app.router.routes.pop())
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
                    sleep(0.01)
                yield origin
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        memory.close()
        rig.close()


def _grant(client: httpx.Client, origin: str, instance: str, categories: list[str]) -> None:
    batches = client.get(GRANTS).json()["items"]
    batch = next(item["batch_id"] for item in batches if item["instance"] == instance)
    response = client.put(
        f"{GRANTS}/{batch}",
        headers={"Origin": origin},
        json={"password": GOOD, "categories": categories},
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("width", [375, 1280])
def test_graph_candidate_search_canvas_keyboard_details_and_pagination(
    tmp_path: Path, graph_assets: Path, width: int
) -> None:
    with (
        _graph_service(tmp_path, graph_assets) as origin,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, FIXTURE + "?q=%E5%90%88%E6%88%90%E5%85%B3%E7%B3%BB", location=FIXTURE)
        _evaluate(
            browser,
            CLIENT
            + """
await wait(() => button('进入图谱'), '认证');
const drawingLoaded = () => performance.getEntriesByType('resource').some(entry =>
  entry.name.includes('/Network-') || entry.name.includes('memory-graph.js'));
if (drawingLoaded() || graphRequests.length) throw Error('图谱在进入前加载');
button('进入图谱').click();
await wait(missing, '未授权图谱必须为空');
if (drawingLoaded() || plot() || text('合成左端') || text('可信原件'))
  throw Error('未授权加载了图谱资料');
checkReadOnlyGraph();
""",
        )
        _grant(client, origin, "合成实例", CATEGORIES)
        start = _evaluate(
            browser,
            CLIENT
            + """
changed();
await wait(() => plot()?.querySelector('.ui-network-edge') && sources().length === 1,
  '真实 SVG 图和列表');
if (!graphRequests.some(([name, search]) => name === 'graph'
    && new URLSearchParams(search).get('q') === '合成关系'))
  throw Error(JSON.stringify(graphRequests));
if (plot().querySelectorAll('.ui-network-node').length !== 2) throw Error('关系端点未绘制');
const graph = plot();
const circle = graph.querySelector('.ui-network-node circle');
const path = graph.querySelector('.ui-network-edge path');
const initialFill = getComputedStyle(circle).fill;
document.documentElement.dataset.theme = 'dark';
window.dispatchEvent(new CustomEvent('aureus-theme-change', {detail:'dark'}));
if (getComputedStyle(circle).fill === initialFill) throw Error('深色主题未更新已有节点');
document.documentElement.style.setProperty('--mat-graph-node-fill', '#123456');
document.documentElement.style.setProperty('--mat-graph-edge-color', '#654321');
window.dispatchEvent(new CustomEvent('aureus-theme-pack-change'));
if (getComputedStyle(circle).fill !== 'rgb(18, 52, 86)' ||
    getComputedStyle(path).stroke !== 'rgb(101, 67, 33)' || plot() !== graph)
  throw Error('材质包未刷新已有画布');
if (document.documentElement.scrollWidth > innerWidth) throw Error('整页横向溢出');
const drawing = performance.getEntriesByType('resource').filter(entry =>
  entry.name.includes('/Network-') && entry.name.endsWith('.js'));
if (drawing.length !== 1) throw Error('绘图模块未按权限加载一次');
const checkFit = () => {
  const viewport = graph.parentElement.getBoundingClientRect();
  const all = [...graph.querySelectorAll('circle, text')];
  return all.length === 5 && all.every(node => {
    const box = node.getBoundingClientRect();
    return box.width > 0 && box.left >= viewport.left && box.right <= viewport.right &&
      box.top >= viewport.top && box.bottom <= viewport.bottom;
  });
};
await wait(checkFit, '初始视图应完整显示两个节点和标签');
const before = graph.getAttribute('width');
button('放大').click();
await wait(() => graph.getAttribute('width') !== before, '放大未改变宽度');
button('复位').click();
await wait(() => graph.getAttribute('width') === before && checkFit(), '复位应显示两个节点');
button('隐藏关系图').click();
await wait(() => !plot().getBoundingClientRect().width, '未隐藏画布');
button('显示关系图').click();
await wait(checkFit, '恢复画布');
graph.parentElement.scrollIntoView({block:'center', behavior:'instant'});
await new Promise(requestAnimationFrame);
const bounds = circle.getBoundingClientRect();
const x = bounds.left + bounds.width / 2, y = bounds.top + bounds.height / 2;
if (document.elementFromPoint(x, y) !== circle) throw Error('节点无法点击');
window.graphStart = {x, y, d:path.getAttribute('d')};
return {x, y};
""",
        )
        assert isinstance(start, dict)
        x, y = start["x"], start["y"]
        for event, delta, buttons in [
            ("mouseMoved", 0, 0),
            ("mousePressed", 0, 1),
            ("mouseMoved", 32, 1),
            ("mouseReleased", 32, 0),
        ]:
            browser.command(
                "Input.dispatchMouseEvent",
                type=event,
                x=x + delta,
                y=y,
                button="left",
                buttons=buttons,
                clickCount=1,
            )
        _evaluate(
            browser,
            CLIENT
            + """
const circle = plot().querySelector('.ui-network-node circle');
const path = plot().querySelector('.ui-network-edge path');
const offset = () => {
  const bounds = circle.getBoundingClientRect();
  return bounds.left + bounds.width / 2 - graphStart.x;
};
await wait(() => Math.abs(offset() - 32) < 1 &&
  path.getAttribute('d') !== graphStart.d, '拖动节点时应同步更新关系线');
if (detail()) throw Error('拖动节点误开详情');
button('复位').click();
await wait(() => Math.abs(offset()) < 1 && path.getAttribute('d') === graphStart.d,
  '复位应恢复节点和关系线');
const edge = plot().querySelector('.ui-network-edge'); edge.focus();
if (document.activeElement !== edge) throw Error('关系无法键盘聚焦');
edge.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true}));
await wait(() => detail()?.innerText.includes('证据来源'), '键盘打开真实关系详情');
if (detail().innerText.includes('paragraphs') || !detail().innerText.includes('起点来源'))
  throw Error(detail().innerText);
button('查看终点实体：合成右端').click();
await wait(() => detail()?.querySelector('dt')?.innerText === '实体' &&
  detail().querySelector('dd').innerText === '合成右端', '实体详情来自完整来源键');
button('浏览 合成右端 的一跳关系').click();
await wait(() => plot()?.querySelector('.ui-network-edge') && !detail(), '一跳');
if (!graphRequests.some(([name, search]) => name === 'graph'
    && new URLSearchParams(search).has('neighbor_of')))
  throw Error('没有实际一跳请求');
button('返回全部图谱').click();
await wait(() => text('共 3 项可见资料'), '返回全部');
""",
        )
        _grant(client, origin, "分页批次", ["entities"])
        _evaluate(
            browser,
            CLIENT
            + INPUT
            + """
changed();
await wait(() => text('共 21 项可见资料') && sources().length === 16 && plot(), '可见总数和分页');
button('下一页').click();
await wait(() => text('第 2 / 2 页') && sources().length === 5 && plot(), '真实第二页');
button('上一页').click();
await wait(() => text('第 1 / 2 页') && sources().length === 16 && plot(), '返回第一页');
button('下一页').click();
await wait(() => text('第 2 / 2 页') && sources().length === 5, '撤回前第二页');
""",
        )
        _grant(client, origin, "分页批次", [])
        _evaluate(
            browser,
            CLIENT
            + """
changed();
await wait(() => text('共 3 项可见资料') && sources().length === 3 && plot(), '页数收缩');
if (text('分页实体') || button('下一页')) throw Error('仍停留在旧授权的第二页');
checkReadOnlyGraph();
""",
        )


def test_graph_candidate_clears_visible_and_inflight_graph_on_revocation_and_leave(
    tmp_path: Path, graph_assets: Path
) -> None:
    with (
        _graph_service(tmp_path, graph_assets) as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 844) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        _grant(client, origin, "合成实例", CATEGORIES)
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            CLIENT
            + """
(await wait(() => button('进入图谱'), '登录')).click();
await wait(() => plot() && sources().length === 3, '获准图谱');
graphHold = 'detail';
sources().find(item => item.innerText.includes('合成关系')).click();
await wait(() => graphRelease, '扣住旧权限下真实详情响应');
""",
        )
        _grant(client, origin, "合成实例", [])
        _evaluate(
            browser,
            CLIENT
            + """
graphRelease(); graphRelease = null;
await wait(() => missing() && !plot() && !sources().length && !detail(), '迟到详情不得显示');
if (text('共 3 项可见资料')) throw Error('撤权后仍显示旧计数');
""",
        )
        _grant(client, origin, "合成实例", CATEGORIES)
        _evaluate(
            browser,
            CLIENT
            + """
changed();
await wait(() => plot() && sources().length === 3, '重新授权后重新读取');
sources().find(item => item.innerText.includes('合成关系')).click();
await wait(detail, '真实明细');
window.dispatchEvent(new PageTransitionEvent('pagehide'));
await wait(() => !detail() && !plot() && !sources().length, '页面隐藏清空敏感内容');
const hiddenReads = graphRequests.length;
changed(); window.dispatchEvent(new Event('focus'));
await new Promise(resolve => setTimeout(resolve, 120));
if (graphRequests.length !== hiddenReads) throw Error('隐藏后仍在读取图谱');
window.dispatchEvent(new PageTransitionEvent('pageshow'));
await wait(() => plot() && sources().length === 3, '恢复时重验');
const scene = plot(), controls = sources();
graphHold = 'graph'; document.querySelector('button[aria-label=刷新关系图]:enabled').click();
await wait(() => graphRelease, '扣住旧页面响应');
if (plot() !== scene || controls.some(item => !item.isConnected))
  throw Error('刷新时丢失已授权的图谱或操作');
graphRelease(Response.json({detail:'合成图谱读取失败'}, {status:500})); graphRelease = null;
await wait(() => text('合成图谱读取失败') && scene.isConnected, '读取失败保留已授权画布');
""",
        )
        _grant(client, origin, "合成实例", [])
        _evaluate(
            browser,
            CLIENT
            + """
// Allow one full access interval without sending any focus or grant events.
await sleep(1000);
await wait(() => missing() && !plot() && !sources().length, '刷新失败后定期复核仍清空撤权内容');
""",
        )
        _grant(client, origin, "合成实例", CATEGORIES)
        _evaluate(
            browser,
            CLIENT
            + """
changed();
const scene = await wait(() => sources().length === 3 && plot(), '重新授权后可查看图谱');
graphHold = 'graph'; document.querySelector('button[aria-label=刷新关系图]:enabled').click();
await wait(() => graphRelease, '离页前扣住图谱响应');
button('离开图谱').click();
await wait(() => button('进入图谱') && !scene.isConnected, '离页卸载图谱后再派发焦点事件');
const leftReads = graphRequests.length;
graphRelease(); graphRelease = null;
changed(); window.dispatchEvent(new Event('focus'));
await new Promise(resolve => setTimeout(resolve, 120));
if (plot() || sources().length || detail() || graphRequests.length !== leftReads)
  throw Error('离页收到旧图谱或后台读取');
""",
        )
