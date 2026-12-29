"""真实装配接口上的器官候选合同，不启用生产路由或真实模型。"""

import asyncio
import os
import socket
import subprocess
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from aureus.channels import WebChannel
from aureus.common import WebConfig
from aureus.core.embedding_progress import EmbeddingProgress
from aureus.heartbeat.planner_tools import PlannerToolOptions, planner_tools
from aureus.memory.emoji import EmojiStore
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import start_browser_server_thread
from tests.web.config_rig import ConfigRig
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_models_candidate import CONTROLS, enter_synthetic_key
from tests.web.test_prompt_api import IDENTITY
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "src/routes/organs/browser-fixture.html"
MODELS = """
config_version = 1
[[providers]]
name = "fixture-provider"
protocol = "openai"
base_url = "https://example.invalid/v1"
[[models]]
name = "text-first"
identifier = "fixture-first"
provider = "fixture-provider"
kind = "embedding"
[[models]]
name = "text-second"
identifier = "fixture-second"
provider = "fixture-provider"
kind = "embedding"
[[models]]
name = "chat-fixture"
identifier = "fixture-chat"
provider = "fixture-provider"
reasoning_levels = ["low", "medium"]
[organs.replyer]
models = ["chat-fixture", "removed-fixture"]
"""

JS = """
const card = name => document.querySelector(`button[data-node="${name}"]`);
const openOrgan = async name => (await wait(() => card(name), name)).click();
const drawer = () => document.querySelector('dialog.ui-drawer[open]');
const press = async name => (await wait(() => button(name), name)).click();
const close = () => drawer()?.querySelector('[aria-label="关闭编辑"]');
const saved = () => close()?.matches(':enabled') &&
  !drawer().querySelector('[aria-label="器官编辑"]');
const assertQuiet = () => {
  for (const label of ['本地可用的含义', '配置已保存并读回', '配置没有变化', '撤销上次器官修改']) {
    if (text(label)) throw Error('冗余提示仍然可见 ' + label);
  }
};
const drawerButtons = () => Array.from(drawer()?.querySelectorAll('button') ?? []);
const clickDrawer = async name => (await wait(() => drawerButtons().find(node =>
  (node.getAttribute('aria-label') || node.textContent.trim()) === name), name)).click();
const currentBindings = () => Array.from(
  drawer()?.querySelectorAll('[aria-label="绑定顺序"] li > span[data-label]') ?? [],
  node => node.textContent);
"""


@pytest.fixture(scope="module")
def organs_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("organs-bundle")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:false, base:'/organs-fixture/',"
            "esbuild:{jsx:'automatic'},build:{outDir:process.env.ORGANS_OUT,"
            "rollupOptions:{input:'src/routes/organs/browser-fixture.html'}}});",
        ],
        cwd=FRONTEND,
        env={**os.environ, "ORGANS_OUT": str(directory)},
        check=True,
    )
    return directory


@dataclass
class Requests:
    reads: int = 0
    writes: int = 0
    indexes: int = 0
    previews: int = 0
    read_status: int = 200
    write_status: int = 200
    hold_write: bool = False
    started: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)
    second_started: Event = field(default_factory=Event)
    second_release: Event = field(default_factory=Event)


@contextmanager
def _service(tmp_path: Path, bundle: Path | None) -> Iterator[tuple[str, ConfigRig, Requests]]:
    rig = ConfigRig(tmp_path, prompt_identity=IDENTITY)
    requests = Requests()
    try:
        rig.paths.models_config_file.write_text(MODELS, encoding="utf-8")
        emojis = EmojiStore(rig.paths.database_file, tmp_path / "media", rig.clock)
        emojis.open()
        tools = tuple(
            tool.definition()
            for tool in planner_tools(PlannerToolOptions(query_meme=True, subagent=True))
        )
        app = build_web_app(
            config=WebConfig(),
            auth=rig.auth,
            channel=WebChannel(rig.heartbeat),
            heartbeat=rig.heartbeat,
            clock=rig.clock,
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
            ),
            services=WebServiceDeps(
                config_service=rig.service,
                model_runtime=rig.models,
                prompt_identity=lambda: IDENTITY,
                embedding_progress=EmbeddingProgress(rig.models, emoji_store=emojis),
                planner_tool_definitions=lambda mode: tools if mode == "in_conversation" else (),
            ),
        )

        @app.middleware("http")
        async def measure(request: Request, call_next: RequestResponseEndpoint) -> Response:
            if request.url.path == "/api/models":
                if request.method == "PUT":
                    requests.writes += 1
                    if requests.hold_write and requests.writes <= 2:
                        started, release = (
                            (requests.started, requests.release)
                            if requests.writes == 1
                            else (requests.second_started, requests.second_release)
                        )
                        started.set()
                        await asyncio.to_thread(release.wait, 8)
                    status = requests.write_status
                else:
                    requests.reads += 1
                    status = requests.read_status
                if status != 200:
                    return JSONResponse({"detail": "临时候选拒绝"}, status_code=status)
            elif request.url.path.endswith("/index-progress"):
                requests.indexes += 1
            elif request.url.path.endswith("/prompt-preview"):
                requests.previews += 1
            return await call_next(request)

        if bundle is not None:
            html = (bundle / FIXTURE).read_text(encoding="utf-8")

            async def fixture_page() -> HTMLResponse:
                return HTMLResponse(html)

            for path in ("/", "/organs", "/config", "/inbox-qq-fixture"):
                app.add_api_route(path, fixture_page, methods=["GET"], include_in_schema=False)
                app.router.routes.insert(0, app.router.routes.pop())
            app.mount("/organs-fixture", StaticFiles(directory=bundle))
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
                yield origin, rig, requests
            finally:
                requests.release.set()
                requests.second_release.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_published_models_organs_shared_lane_bookmarks_and_focus(
    tmp_path: Path, width: int
) -> None:
    with (
        _service(tmp_path, None) as (origin, rig, requests),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        _navigate(browser, "/#models", location="/auth")
        assert browser.evaluate("new URLSearchParams(location.search).get('next') === '/models'")
        _form(browser, GOOD)
        metrics = _evaluate(
            browser,
            JS
            + """
await wait(() => location.pathname === '/models' && heading('模型库') &&
  button('添加厂商'), '模型书签');
const start = performance.now();
link('/organs').click();
await wait(() => heading('器官') && card('text_embedding'), '器官冷开');
const first = performance.now() - start;
const samples = [];
for (let index = 0; index < 20; index++) {
  link('/models').click(); await wait(() => heading('模型库'), '缓存模型');
  const opened = performance.now();
  link('/organs').click(); await wait(() => card('text_embedding'), '缓存器官');
  samples.push(performance.now() - opened);
}
samples.sort((left, right) => left - right);
if (document.documentElement.scrollWidth > innerWidth) throw Error('页面横向溢出');
return {first, p95: samples[18]};
""",
        )
        assert isinstance(metrics, dict) and metrics["first"] <= 1000 and metrics["p95"] <= 300
        assert requests.reads == 1 and requests.writes == 0
        print(f"{width}px 模型→器官：{metrics}，20 次缓存往返无额外读取")
        _evaluate(
            browser,
            JS
            + """
const jump = async (kind, key, group) => {
  await openOrgan('text_embedding');
  const target = await wait(() => [...document.querySelectorAll('[aria-label="索引项目"] li')]
    .find(node => node.textContent.includes(kind))?.querySelector('a'), kind);
  target.click();
  await wait(() => location.pathname === '/config' &&
    document.activeElement?.id === `config-setting-${key}`, key);
  const active = document.querySelector('[aria-label="设置分区"] button[aria-current="true"]');
  if (!active?.textContent.startsWith(group)) throw Error(group);
  link('/organs').click();
  await wait(() => heading('器官') && card('text_embedding'), '返回器官');
};
await jump('本地表达', 'language.recall_enabled', '记忆与学习');
await jump('候选样本', 'heartbeat.qq_emoji_selection_enabled', '图片与表情');
for (const path of ['/config', '/inbox', '/prompts', '/keys', '/memory']) {
  if (!link(path)) throw Error(`入口丢失：${path}`);
}
link('/memory').click();
await wait(() => document.querySelector('nav[aria-label=长期记忆工作台]'), '长期记忆导航');
for (const path of ['/memory/flow', '/memory/text', '/memory/graph']) {
  if (!document.querySelector(`nav[aria-label=长期记忆工作台] a[href="${path}"]`))
    throw Error(`记忆内部入口丢失：${path}`);
}
link('/models').click();
""",
        )
        requests.hold_write = True
        _evaluate(
            browser,
            JS
            + """
const toggle = await wait(() =>
  [...document.querySelectorAll('input[aria-label="启用模型 chat-fixture"]')]
    .find(node => node.getClientRects().length), '模型现用开关');
toggle.click();
""",
        )
        assert requests.started.wait(5)
        _evaluate(
            browser,
            JS
            + """
link('/organs').click(); await openOrgan('text_embedding');
await clickDrawer('添加模型');
await clickDrawer('text-first');
await wait(() => currentBindings().join() === 'text-first', '排入器官编辑');
""",
        )
        assert requests.writes == 1 and not requests.second_started.is_set()
        requests.release.set()
        assert requests.second_started.wait(5)
        _, midway = rig.service.read_models()
        assert not next(model.enabled for model in midway.models if model.name == "chat-fixture")
        assert "text_embedding" not in midway.organs
        requests.second_release.set()
        _evaluate(
            browser,
            JS
            + """
await wait(() => saved() && currentBindings().join() === 'text-first', '后续写回');
assertQuiet();
await clickDrawer('关闭编辑');
link('/models').click(); await wait(() => heading('模型库'), '回到模型');
""",
        )
        _, saved = rig.service.read_models()
        assert saved.organs["text_embedding"].models == ("text-first",)
        assert not next(model.enabled for model in saved.models if model.name == "chat-fixture")
        _evaluate(
            browser,
            CONTROLS
            + """
await press('添加厂商'); await wait(dialog, '外层编辑器');
change(field('厂商名称'), '生产接线合成草稿');
await press('新增 API 密钥');
await wait(() => document.querySelector('dialog[open]:has([name=value][data-key-sensitive])'),
  '内嵌密钥');
""",
        )
        enter_synthetic_key(browser, "合成内嵌密钥")
        _evaluate(
            browser,
            CONTROLS
            + """
await press('保存密钥');
await wait(() => document.querySelectorAll('dialog[open]').length === 1 &&
  dialog()?.classList.contains('ui-form-dialog') &&
  field('密钥来源').selectedOptions[0].text === '合成内嵌密钥', '恢复同一外层草稿');
check(field('厂商名称').value === '生产接线合成草稿', '外层未保存草稿未丢失');
""",
        )
        assert requests.writes == 2 and len(rig.service.view_keys()["entries"]) == 1
        _navigate(browser, "/#organs", location="/organs")
        _evaluate(browser, JS + "await wait(() => heading('器官') && card('replyer'), '器官书签');")


@pytest.mark.parametrize("width", [390, 1280])
def test_organs_index_targets_performance_and_preview(
    tmp_path: Path, organs_bundle: Path, width: int
) -> None:
    with (
        _service(tmp_path, organs_bundle) as (origin, _, requests),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, "/organs")
        result = _evaluate(
            browser,
            JS
            + """
const ready = () => heading('器官') && card('text_embedding') &&
  document.querySelector('.ui-flow-wires .ui-flow-edge > path[marker-end]');
await wait(ready, '器官冷首屏');
const first = performance.now();
assertQuiet();
if (drawer() || button('调用关系') || !text('一轮来信处理')) throw Error('器官主页缺少流程图');
if (document.documentElement.scrollWidth > innerWidth) throw Error('器官页横向溢出');
const stage = card('planner').closest('[aria-label="器官逻辑流向"]');
const nodes = [...stage.querySelectorAll('button')];
if (!stage.querySelector('button[data-core]') || nodes.length < 3) throw Error('缺少器官或核心');
for (const [index, a] of nodes.entries()) {
  for (const b of nodes.slice(index + 1)) {
    const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
    if (x.left < y.right && x.right > y.left && x.top < y.bottom && x.bottom > y.top) {
      throw Error(a.getAttribute('aria-label') + ' 与 ' + b.getAttribute('aria-label') + ' 重叠');
    }
  }
}
const samples = [];
for (let index = 0; index < 20; index++) {
  document.querySelector('nav a[href="/"]').click(); await wait(() => heading('候选首页'), '离开');
  const start = performance.now(); await press('打开器官'); await wait(ready, '缓存器官');
  samples.push(performance.now() - start);
}
samples.sort((a,b) => a-b);
return {first, p95: samples[18]};
""",
        )
        assert isinstance(result, dict) and result["first"] <= 1000 and result["p95"] <= 300, result
        assert requests.reads == 1 and requests.indexes == requests.previews == 0
        print(f"器官候选 {width}px：{result}，20次缓存返回无额外读取")
        _evaluate(
            browser,
            JS
            + """
await press('深色主题');
const planner = card('planner');
planner.focus();
await openOrgan('planner');
await wait(() => drawer()?.querySelector('h2')?.textContent === 'PLANNER', '原版器官抽屉');
const bindings = drawer().querySelector('[aria-label="有序模型绑定"]');
if (bindings.innerText.split('未配置模型').length !== 2 || !bindings.innerText.includes('运行中'))
  throw Error('空绑定保留一条空态及运行状态');
if (drawer().dataset.size || !saved()) throw Error('抽屉被加宽或保留了空反馈区');
assertQuiet();
if (planner !== card('planner') || !planner.getClientRects().length) throw Error('主页被替换');
await clickDrawer('工具列表');
const directory = await wait(() =>
  document.querySelector('dialog[open] section[aria-label="通用会话工具"]'), '通用会话工具');
const [meme] = [...directory.querySelectorAll('li')]
  .filter(node => node.querySelector('h4')?.textContent === 'query_meme');
for (const label of ['数字也可能只是数字', '仅在获准的 QQ 会话中查通用梗。可以直接查询，无需委派。',
  'keyword（必填）', 'target_record_id']) {
  if (!meme?.textContent.includes(label)) throw Error('查梗工具缺少 ' + label);
}
directory.closest('dialog').querySelector('button[aria-label="关闭详情"]').click();
await wait(() => !directory.isConnected, '关闭工具列表');
await clickDrawer('关闭编辑');
await wait(() => !drawer() && document.activeElement === planner && card('planner') === planner,
  '关闭返回原节点');
await openOrgan('text_embedding');
await wait(() => drawer()?.dataset.size === 'wide', '嵌入器官保留宽抽屉');
const jump = async (kind, key, group) => {
  const target = await wait(() => [...document.querySelectorAll('[aria-label="索引项目"] li')]
    .find(node => node.textContent.includes(kind))?.querySelector('a'), kind);
  target.click();
  await wait(() => location.pathname === '/config' &&
    document.activeElement?.id === `config-setting-${key}`, key);
  const active = document.querySelector('[aria-label="设置分区"] button[aria-current="true"]');
  if (new URLSearchParams(location.search).get('focus') !== key ||
      !active?.textContent.startsWith(group)) {
    throw Error(`设置字段没有进入 ${group}`);
  }
};
await jump('本地表达', 'language.recall_enabled', '记忆与学习');
document.activeElement.click();
await wait(() => text('配置已保存') && text('未保存 0 项'), '表达设置自动保存');
const field = document.getElementById('config-setting-language.expression_rerank_min_score');
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(field,'-100');
field.dispatchEvent(new Event('input',{bubbles:true}));
await wait(() => text('未保存 1 项'), '无效输入草稿');
await press('打开器官'); await openOrgan('text_embedding');
await wait(() => text('表情内容') && text('表情情绪') && text('持久索引') &&
  text('知识索引') && text('向量召回') && text('即时重排'), '持久索引');
if (drawer().querySelector('input[type="number"]') || text('内存缓存'))
  throw Error('嵌入器官误显生成参数或缓存');
await jump('候选样本', 'heartbeat.qq_emoji_selection_enabled', '图片与表情');
if (!text('未保存 1 项')) throw Error('跨页打开丢失设置草稿');
await press('打开器官');
await wait(() => heading('器官') && card('replyer'), '离开定向设置');
document.querySelector('nav a[href="/config"]').click();
await wait(() => heading('设置') && document.querySelector('[aria-label="基础设置"]'), '普通设置');
await press('打开平台 QQ 设置');
await wait(() => heading('QQ 设置') && text('通道状态') && button('返回平台桌面'), '平台设置入口');
await press('返回平台桌面');
const webSearch = await wait(() => document.querySelector('a[href*="exploration.search_provider"]'),
  '网页搜索配置入口');
if (!text('一轮来信处理')) throw Error('旧流程说明丢失');
for (const label of [
  '启发式召回', '记忆召回', '规划侧黑话召回', '回复侧黑话召回', '表达方式召回',
]) {
  if (!text(label)) throw Error(`工作流缺少召回阶段：${label}`);
}
webSearch.click();
await wait(() => document.activeElement?.id === 'config-setting-exploration.search_provider',
  '探索搜索服务');
await press('打开器官');
await wait(() => heading('器官') && card('replyer'), '从搜索设置返回器官');
await openOrgan('replyer');
await wait(() => drawer()?.textContent.includes('removed-fixture'), '失效引用保留');
if (![...drawer().querySelector('select').options].some(option => option.value === 'medium')) {
  throw Error('思考等级丢失');
}
await clickDrawer('添加模型');
const choices = await wait(() => drawer().querySelector('[role=listbox]'), '候选模型');
if (choices.textContent.includes('text-first')) {
  throw Error('语言器官看到了嵌入模型');
}
await clickDrawer('添加模型');
await clickDrawer('预览完整提示词');
await wait(() => document.querySelector('dialog[open] [aria-label="预览原文"] pre'),
  '器官卡实际预览');
""",
        )
        assert requests.writes == 0 and requests.previews == 1 and requests.indexes == 2


def test_organ_board_restores_normalized_coordinates_without_model_writes(
    tmp_path: Path, organs_bundle: Path
) -> None:
    with (
        _service(tmp_path, organs_bundle) as (origin, rig, requests),
        _console_browser(tmp_path / "chrome", origin, 1280, 844) as browser,
    ):
        rig.log_in()
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, "/organs")
        point = _evaluate(
            browser,
            JS
            + """
const node = await wait(() => card('planner'), '规划节点');
const stage = node.closest('[aria-label="器官逻辑流向"]');
await wait(() => stage.querySelector('path[marker-end]'), '计算连线');
await document.fonts.ready;
node.focus({preventScroll:true});
node.scrollIntoView({block:'center', behavior:'instant'});
const center = () => {
  const rect = node.getBoundingClientRect();
  return {x:Math.round(rect.x + rect.width/2), y:Math.round(rect.y + rect.height/2)};
};
let last;
const point = await wait(() => {
  const prev = last;
  last = center();
  return prev && last.x === prev.x && last.y === prev.y &&
    document.elementFromPoint(last.x, last.y) === node && last;
}, '规划节点可点击');
node.addEventListener('pointerdown', event => {window.pointer = event.pointerId}, {once:true});
window.beforeDrag = [node.offsetLeft, node.offsetTop];
return point;
""",
        )
        assert isinstance(point, dict)
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
        browser.command(
            "Input.dispatchMouseEvent",
            type="mousePressed",
            **point,
            button="left",
            buttons=1,
            clickCount=1,
        )
        _evaluate(
            browser,
            JS
            + """
if (!card('planner').hasPointerCapture(window.pointer)) throw Error('未捕获规划节点指针');
""",
        )
        end = {"x": point["x"] + 32, "y": point["y"] + 16}
        # Chromium drops pointer capture on a CDP move with button=none, even with buttons=1.
        browser.command(
            "Input.dispatchMouseEvent", type="mouseMoved", **end, button="left", buttons=1
        )
        _evaluate(
            browser,
            JS
            + """
const node = card('planner');
if (!node.hasPointerCapture(window.pointer)) throw Error('拖动中失去规划节点指针');
await wait(() => node.dataset.dragging, '收到拖动事件');
""",
        )
        browser.command(
            "Input.dispatchMouseEvent",
            type="mouseReleased",
            **end,
            button="left",
            buttons=0,
            clickCount=1,
        )
        _evaluate(
            browser,
            JS
            + """
const node = card('planner');
const [left, top] = window.beforeDrag;
await wait(() => node.offsetLeft === left + 32 && node.offsetTop === top + 16, '拖动距离');
if (drawer()) throw Error('拖动误触发配置');
node.focus();
""",
        )
        for key, code, modifiers in [("ArrowLeft", 37, 0), ("ArrowDown", 40, 8)]:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=key,
                    windowsVirtualKeyCode=code,
                    modifiers=modifiers,
                )
        _evaluate(
            browser,
            JS
            + """
const node = card('planner');
const [left, top] = window.beforeDrag;
await wait(() => node.offsetLeft === left + 24 && node.offsetTop === top + 40,
  '方向键与 Shift 步长');
const raw = localStorage.getItem('aureus.organ-layout.v1');
const entries = JSON.parse(raw);
if (entries.length !== 1 || entries[0][0] !== 'planner') throw Error('保存了无关节点');
window.savedCoordinates = entries[0][1];
document.querySelector('nav a[href="/"]').click();
await wait(() => heading('候选首页'), '离开');
await press('打开器官');
await wait(() => card('planner')?.offsetLeft === left + 24 &&
  card('planner').offsetTop === top + 40, '重载坐标');
""",
        )
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=375,
            height=844,
            deviceScaleFactor=1,
            mobile=False,
        )
        _evaluate(
            browser,
            JS
            + """
const node = card('planner');
const stage = node.closest('[aria-label="器官逻辑流向"]');
const [x, y] = window.savedCoordinates;
await wait(() => node.offsetHeight === 68 && node.offsetLeft ===
  Math.round(28 + x * (stage.clientWidth - parseFloat(node.style.width) - 56)) &&
  node.offsetTop === Math.round(24 + y * (stage.clientHeight - node.offsetHeight - 48)),
  '小屏坐标');
if (!node.getAttribute('aria-description') || !node.getAttribute('aria-label'))
  throw Error('节点截断后无法辨认');
const dots = [...stage.querySelectorAll('.ui-flow-status')];
if (!dots.length) throw Error('缺少带状态的器官');
for (const dot of dots) {
  const labels = dot.parentElement.querySelectorAll('strong, strong + span');
  if (labels.length !== 2 || [...labels].some(label =>
    !label.clientHeight || label.scrollHeight > label.clientHeight + 1))
    throw Error('状态点挤压节点文字 ' + dot.closest('button').ariaLabel);
}
const lengths = [...stage.querySelectorAll('path[marker-end]')].map(path => path.getTotalLength());
if (!lengths.length || lengths.some(n => !Number.isFinite(n) || n <= 0)) throw Error('无效连线');
await press('复位布局');
await wait(() => localStorage.getItem('aureus.organ-layout.v1') === '[]', '复位布局');
document.querySelector('button[data-core]').click();
await wait(() => document.activeElement?.matches('details[open] > summary'), '核心展开并回焦连线');
""",
        )
        assert requests.reads == 1 and requests.writes == requests.indexes == requests.previews == 0


def test_organs_edits_are_ordered_and_failed_save_hides_previous_statistics(
    tmp_path: Path, organs_bundle: Path
) -> None:
    with (
        _service(tmp_path, organs_bundle) as (origin, rig, requests),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, "/organs")
        requests.hold_write = True
        _evaluate(
            browser,
            JS
            + """
await openOrgan('text_embedding');
await wait(() => drawer()?.querySelector('[aria-label="索引项目"] li'), '初始索引统计');
await clickDrawer('添加模型');
await clickDrawer('text-first');
await wait(() => currentBindings().join() === 'text-first', '第一次编辑');
await clickDrawer('添加模型');
await clickDrawer('text-second');
await wait(() => currentBindings().join() === 'text-first,text-second', '第二次编辑');
if (drawer().querySelector('[aria-label="索引项目"] li') || !close().disabled)
  throw Error('在途修改可关闭或误显统计');
assertQuiet();
""",
        )
        assert requests.started.wait(3) and requests.writes == 1 and requests.indexes == 1
        assert (
            "text_embedding"
            not in tomllib.loads(rig.paths.models_config_file.read_text("utf-8"))["organs"]
        )
        requests.release.set()
        assert requests.second_started.wait(3) and requests.writes == 2 and requests.indexes == 1
        mid_write = tomllib.loads(rig.paths.models_config_file.read_text("utf-8"))
        assert mid_write["organs"]["text_embedding"]["models"] == ["text-first"]
        _evaluate(
            browser,
            JS
            + """
if (currentBindings().join() !== 'text-first,text-second' ||
    drawer().querySelector('[aria-label="索引项目"] li')) {
  throw Error('第一次回执覆盖第二次编辑');
}
""",
        )
        requests.second_release.set()
        _evaluate(
            browser,
            JS
            + """
await wait(() => saved() && drawer()?.querySelector('[aria-label="索引项目"] li'), '读回和统计');
assertQuiet();
if (currentBindings().join() !== 'text-first,text-second') throw Error('早回执覆盖第二次编辑');
""",
        )
        assert requests.writes == 2 and requests.indexes == 2
        saved = tomllib.loads(rig.paths.models_config_file.read_text("utf-8"))
        assert saved["organs"]["text_embedding"]["models"] == ["text-first", "text-second"]
        requests.write_status = 403
        _evaluate(
            browser,
            JS
            + """
drawerButtons().find(node => node.getAttribute('aria-label') === '排序 text-second').focus();
const list = drawer().querySelector('[aria-label="绑定顺序"]');
const moved = new MutationObserver(() => {
  window.focusedBinding = document.activeElement === list.querySelector('li [data-order="grip"]');
  moved.disconnect();
});
moved.observe(list, {childList:true});
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="ArrowUp",
                code="ArrowUp",
                windowsVirtualKeyCode=38,
            )
        _evaluate(
            browser,
            JS
            + """
await wait(() => text('临时候选拒绝'), '保存失败');
if (!window.focusedBinding) throw Error('排序后焦点没有跟随条目');
await wait(() => document.activeElement?.getAttribute('aria-label') === '放弃草稿并重新读取',
  '失败后焦点落在恢复操作');
assertQuiet();
if (drawer().querySelector('[aria-label="索引项目"] li')) {
  throw Error('保存失败仍展示旧结果');
}
if (currentBindings().join() !== 'text-second,text-first') throw Error('保存失败丢失草稿');
await clickDrawer('放弃草稿并重新读取');
await wait(() => currentBindings().join() === 'text-first,text-second' &&
  drawer()?.querySelector('[aria-label="索引项目"] li'), '只读恢复');
await clickDrawer('关闭编辑');
""",
        )
        assert requests.writes == 3 and requests.indexes == 3
        assert tomllib.loads(rig.paths.models_config_file.read_text("utf-8")) == saved
        requests.read_status = 403
        _evaluate(
            browser,
            JS
            + """
(await wait(() =>
  document.querySelector('button[aria-label=刷新器官]:enabled'), '刷新器官')).click();
await wait(() => text('临时候选拒绝') && !card('text_embedding'), '403清空');
if (!heading('器官') || text('没有活动会话')) throw Error('403误退出');
""",
        )
        requests.read_status = 200
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            JS
            + """
(await wait(() =>
  document.querySelector('button[aria-label=刷新器官]:enabled'), '刷新器官')).click();
await wait(() => text('没有活动会话') && !card('text_embedding'), '401清除候选内容');
""",
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_assignment_reordering_and_temperature(
    tmp_path: Path, organs_bundle: Path, width: int
) -> None:
    with (
        _service(tmp_path, organs_bundle) as (origin, rig, requests),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        models = MODELS.split("[organs.replyer]")[0]
        for name in ("second", "third"):
            models += (
                f'[[models]]\nname="{name}"\nidentifier="{name}"\nprovider="fixture-provider"\n'
            )
        models += '[organs.planner]\nmodels = ["chat-fixture", "second", "third"]\n'
        config = rig.paths.models_config_file
        config.write_text(models, encoding="utf-8")
        rig.log_in()
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, "/organs?organ=planner", location="/organs")
        controls = (
            JS
            + """
const chip = index => drawer().querySelectorAll('[aria-label="绑定顺序"] li')[index];
const grip = index => chip(index).querySelector('[data-order="grip"]');
const number = () => drawer().querySelector('input[type=number][min="0"]');
const slider = () => drawer().querySelector('[aria-label="温度滑块"]');
const inherited = () => number().value === '' && number().placeholder === '0.7' &&
  slider().value === '0.7' && slider().getAttribute('aria-valuetext') === '0.7' &&
  slider().parentElement.querySelector('[data-thumb]').textContent === '0.7';
const changeTemperature = value => {
  const input = number();
  input.focus();
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
  input.dispatchEvent(new Event('input', {bubbles:true}));
};
const position = (node, fraction) => {
  const box = node.getBoundingClientRect();
  return {x: Math.round(box.x + box.width * fraction), y: Math.round(box.y + box.height / 2)};
};
const refresh = () => document.querySelector('button[aria-label="刷新器官"]').click();
"""
        )

        def key(name: str, code: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=name,
                    code="Space" if name == " " else name,
                    windowsVirtualKeyCode=code,
                )

        def begin_drag(script: str) -> dict[str, int]:
            points = _evaluate(browser, controls + script)
            assert isinstance(points, dict)
            start, end = points["start"], points["end"]
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", **start)
            browser.command(
                "Input.dispatchMouseEvent",
                type="mousePressed",
                **start,
                button="left",
                buttons=1,
                clickCount=1,
            )
            browser.command(
                "Input.dispatchMouseEvent",
                type="mouseMoved",
                **end,
                button="left",
                buttons=1,
            )
            return end

        end = begin_drag(
            """
await wait(() => drawer()?.querySelector('h2')?.textContent === 'PLANNER' &&
  currentBindings().join() === 'chat-fixture,second,third', '器官直达');
if (!card('planner') || drawer().dataset.size) throw Error('直达抽屉需保留主页和原宽度');
assertQuiet();
if (!inherited()) throw Error('未设置温度应继承并显示 0.7');
await document.fonts.ready;
await Promise.all(drawer().getAnimations().map(animation => animation.finished));
const fields = [...drawer().querySelectorAll('select, input')];
if (fields.length !== 4 || fields[0].tagName !== 'SELECT' || fields[1] !== number() ||
    fields[2] !== slider() || fields[3].min !== '1') throw Error('原字段顺序或滑块位置变化');
if (fields[3].placeholder !== '留空使用模型自己的值') throw Error('回复上限提示被改动');
grip(0).scrollIntoView({block:'center', behavior:'instant'});
const start = position(grip(0), .5);
if (!grip(0).contains(document.elementFromPoint(start.x, start.y))) throw Error('拖柄被遮挡');
if (document.documentElement.scrollWidth > innerWidth ||
    drawer().scrollWidth > drawer().clientWidth)
  throw Error('器官配置横向溢出');
return {start, end:position(chip(2), .8)};
"""
        )
        _evaluate(
            browser,
            controls
            + """
await wait(() => chip(2).dataset.insert === 'after', '跨位插入指示');
if (currentBindings().join() !== 'chat-fixture,second,third') throw Error('拖动中提前改序');
""",
        )
        assert requests.writes == 0
        browser.command("Input.dispatchMouseEvent", type="mouseReleased", **end, button="left")
        _evaluate(
            browser,
            controls
            + """
await wait(() => saved() && currentBindings().join() === 'second,third,chat-fixture', '拖放写回');
if (document.activeElement !== grip(2)) throw Error('焦点未跟随拖柄');
""",
        )
        assert requests.writes == 1
        key(" ", 32)
        key("Home", 36)
        _evaluate(
            browser,
            controls
            + """
await wait(() => chip(0).dataset.insert === 'before', '键盘排序预览');
""",
        )
        key("Escape", 27)
        _evaluate(
            browser,
            controls
            + """
await wait(() => !drawer().querySelector('[data-insert],[data-dragging]'), '取消键盘排序');
if (currentBindings().join() !== 'second,third,chat-fixture') throw Error('取消后顺序改变');
for (const control of [chip(2).querySelector('[data-order="remove"]'), grip(2)]) {
  control.focus();
  const style = getComputedStyle(control);
  const width = parseFloat(style.outlineWidth);
  if (!control.matches(':focus-visible') || !width || width + parseFloat(style.outlineOffset) > 0)
    throw Error('排序和移除按钮应在按钮内部显示焦点框');
}
""",
        )
        assert requests.writes == 1
        key("Home", 36)
        _evaluate(
            browser,
            controls
            + """
await wait(() => saved() && currentBindings().join() === 'chat-fixture,second,third', '键盘写回');
if (document.activeElement !== grip(0)) throw Error('焦点未跟随键盘排序');
""",
        )
        assert requests.writes == 2
        _, saved = rig.service.read_models()
        assert saved.organs["planner"].temperature is None
        end = begin_drag(
            """
slider().scrollIntoView({block:'center', behavior:'instant'});
return {start:position(slider(), .25), end:position(slider(), .5)};
"""
        )
        _evaluate(
            browser,
            controls
            + """
await wait(() => slider().getAttribute('aria-valuetext') === '1', '滑动预览');
if (number().value) throw Error('松开前写入温度');
""",
        )
        assert requests.writes == 2
        browser.command("Input.dispatchMouseEvent", type="mouseReleased", **end, button="left")
        _evaluate(
            browser,
            controls
            + """
await wait(() => saved() && number().value === '1', '松开后写回');
changeTemperature('2.375');
await wait(() => saved() && slider().getAttribute('aria-valuetext') === '2.375', '保留精确温度');
""",
        )
        assert requests.writes == 4
        _, saved = rig.service.read_models()
        assert saved.organs["planner"].temperature == 2.375
        _evaluate(
            browser,
            controls
            + """
changeTemperature('');
await wait(() => saved() && inherited(), '清空温度后恢复继承并显示 0.7');
assertQuiet();
""",
        )
        assert requests.writes == 5
        _, saved = rig.service.read_models()
        assert saved.organs["planner"].temperature is None
        _evaluate(
            browser,
            controls
            + """
changeTemperature('0.7');
await wait(() => close().disabled, '显式输入 0.7 后等待保存');
await wait(() => saved() && number().value === '0.7', '显式输入 0.7 后保存');
""",
        )
        assert requests.writes == 6
        _, saved = rig.service.read_models()
        assert saved.organs["planner"].temperature == 0.7
        config.write_text(models + "temperature = 0.875\n", encoding="utf-8")
        _evaluate(
            browser,
            controls
            + """
refresh();
await wait(() => number().value === '0.875' && saved(), '后台刷新空闲编辑器');
changeTemperature('-1');
await wait(() => close().disabled && number().getAttribute('aria-invalid') === 'true',
  '保留无效输入');
""",
        )
        _evaluate(
            browser,
            controls
            + """
close().click();
if (!drawer() || number().value !== '-1') throw Error('关闭不能丢失未提交数值');
""",
        )
        config.write_text(
            models.replace('"chat-fixture", "second"', '"second", "chat-fixture"'), encoding="utf-8"
        )
        _evaluate(
            browser,
            controls
            + """
refresh();
await wait(() => !document.querySelector('[aria-label="刷新器官"]').disabled, '后台读取');
if (number().value !== '-1' || currentBindings()[0] !== 'chat-fixture')
  throw Error('后台读取覆盖了草稿');
changeTemperature('0.75');
await wait(() => text('模型配置已变化') && button('放弃草稿并重新读取'), '外部修改冲突');
await clickDrawer('放弃草稿并重新读取');
await wait(() => !close().disabled &&
  currentBindings().join() === 'second,chat-fixture,third'
  && !number().value, '放弃冲突草稿');
close().click();
await wait(() => !drawer() && card('planner') && text('一轮来信处理'), '关闭直达抽屉返回主页');
assertQuiet();
""",
        )
        assert requests.writes == 6
        _, saved = rig.service.read_models()
        assert saved.organs["planner"].temperature is None
        assert saved.organs["planner"].models == ("second", "chat-fixture", "third")
