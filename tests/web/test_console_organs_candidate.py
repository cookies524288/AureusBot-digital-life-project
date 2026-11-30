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
from threading import Event, Thread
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
from aureus.web import create_app
from aureus.web.server import SESSION_COOKIE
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
const card = name => document.querySelector(`button[data-organ="${name}"]`);
const openOrgan = async name => (await wait(() => card(name), name)).click();
const drawer = () => document.querySelector('dialog.organ-dialog[open]');
const press = async name => (await wait(() => button(name), name)).click();
const drawerButtons = () => Array.from(drawer()?.querySelectorAll('button') ?? []);
const clickDrawer = async name => (await wait(() => drawerButtons().find(node =>
  (node.getAttribute('aria-label') || node.textContent.trim()) === name), name)).click();
const currentBindings = () => Array.from(
  drawer()?.querySelectorAll('.organ-binding-list li>span>span') ?? [], node => node.textContent);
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
        app = create_app(
            config=WebConfig(),
            auth=rig.auth,
            sessions=rig.sessions,
            channel=WebChannel(rig.heartbeat),
            timeline=rig.timeline,
            heartbeat=rig.heartbeat,
            clock=rig.clock,
            config_files=rig.service,
            model_runtime=rig.models,
            prompt_identity=lambda: IDENTITY,
            embedding_progress=EmbeddingProgress(rig.models),
            planner_tool_definitions=tuple,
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
            thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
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


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 800)])
def test_organ_connection_motion_matches_original(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        _service(tmp_path, None) as (origin, _, _),
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        _navigate(browser, "/organs")
        _form(browser, GOOD)
        samples = []
        for path in ["/legacy#organs", "/organs"]:
            _navigate(browser, path)
            values = []
            for motion in ["no-preference", "reduce"]:
                browser.command(
                    "Emulation.setEmulatedMedia",
                    features=[{"name": "prefers-reduced-motion", "value": motion}],
                )
                values.append(
                    _evaluate(
                        browser,
                        """
const pulses = await wait(() => {
  const paths = [...document.querySelectorAll('.og-pulse,.organ-pulse')];
  return paths.length && paths;
}, '真实拓扑脉冲');
const stage = document.querySelector('#og-grid, .organ-flow-stage').getBoundingClientRect();
return [[stage.x,stage.y,stage.width,stage.height], pulses.map(pulse => {
  const style = getComputedStyle(pulse);
  const wire = pulse.previousElementSibling;
  if (pulse.getAttribute('d') !== wire.getAttribute('d')) throw Error('脉冲不在线缆上');
  const motion = pulse.getAnimations().find(a => a.animationName === 'organ-flow');
  return [style.display,!!motion,style.strokeDasharray,style.strokeWidth,
    style.display === 'none' ? null : [style.animationDuration,style.animationTimingFunction,
    style.animationDelay,style.animationIterationCount]];
})];
""",
                    )
                )
            samples.append(values)
        assert samples[0] == samples[1]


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
await wait(() => location.pathname === '/models' && heading('模型与服务商') &&
  button('添加厂商'), '模型书签');
document.querySelector('.console-legacy-nav').open = true;
const start = performance.now();
link('/organs').click();
await wait(() => heading('器官') && card('text_embedding'), '器官冷开');
const first = performance.now() - start;
const samples = [];
for (let index = 0; index < 20; index++) {
  link('/models').click(); await wait(() => heading('模型与服务商'), '缓存模型');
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
  const target = await wait(() => [...document.querySelectorAll('.organ-index-row')]
    .find(node => node.textContent.includes(kind))?.querySelector('a'), kind);
  target.click();
  await wait(() => location.pathname === '/config' &&
    document.activeElement?.id === `config-setting-${key}`, key);
  const active = document.querySelector('[aria-label="设置分区"] button[aria-current="true"]');
  if (!active?.textContent.startsWith(group)) throw Error(group);
  link('/organs').click();
  await wait(() => heading('器官') && card('text_embedding'), '返回器官');
};
await jump('本地表达', 'language.recall_enabled', '语言学习');
await jump('表情描述', 'heartbeat.qq_emoji_visual_enabled', 'QQ 设置');
for (const path of ['/config', '/inbox', '/prompts', '/keys', '/memory/transfer',
  '/memory/text', '/memory/graph', '/memory']) {
  if (!link(path)) throw Error(`入口丢失：${path}`);
}
link('/models').click();
""",
        )
        requests.hold_write = True
        _evaluate(
            browser,
            JS
            + """
const toggle = await wait(() => [...document.querySelectorAll('[aria-label="模型列表"] > li')]
  .find(node => node.querySelector('h2')?.textContent === 'chat-fixture')
  ?.querySelector('input[type=checkbox]'), '模型现用开关');
toggle.click();
""",
        )
        assert requests.started.wait(5)
        _evaluate(
            browser,
            JS
            + """
link('/organs').click(); await openOrgan('text_embedding');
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
await wait(() => text('配置已保存并读回') && currentBindings().join() === 'text-first', '后续写回');
await clickDrawer('关闭');
link('/models').click(); await wait(() => heading('模型与服务商'), '回到模型');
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
await wait(() => document.querySelector('.key-dialog[open]'), '内嵌密钥');
""",
        )
        enter_synthetic_key(browser, "合成内嵌密钥")
        _evaluate(
            browser,
            CONTROLS
            + """
await press('保存密钥');
await wait(() => dialog()?.classList.contains('models-editor') &&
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
  document.querySelector('.organ-flow-wires .organ-wire');
await wait(ready, '器官冷首屏');
const first = performance.now();
if (document.documentElement.scrollWidth > innerWidth) throw Error('器官页横向溢出');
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
await openOrgan('text_embedding');
const jump = async (kind, key, group) => {
  const target = await wait(() => [...document.querySelectorAll('.organ-index-row')]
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
await jump('本地表达', 'language.recall_enabled', '语言学习');
document.activeElement.click();
await wait(() => text('未保存 1 项'), '表达设置草稿');
await press('打开器官'); await openOrgan('text_embedding');
await jump('表情描述', 'heartbeat.qq_emoji_visual_enabled', 'QQ 设置');
if (!text('未保存 1 项')) throw Error('跨页打开丢失设置草稿');
await press('打开器官');
await wait(() => heading('器官') && card('replyer'), '离开定向设置');
document.querySelector('nav a[href="/config"]').click();
await wait(() => heading('设置') && document.querySelector('[aria-label="通用"]'), '普通设置');
await press('打开平台 QQ 设置');
await wait(() => heading('QQ 设置') && text('通道状态') && button('返回平台桌面'), '平台设置入口');
await press('返回平台桌面');
const webSearch = await wait(() => document.querySelector('a[href*="exploration.search_provider"]'),
  '网页搜索配置入口');
if (!text('一轮来信处理')) throw Error('旧流程说明丢失');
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
if (drawer().querySelector('.organ-compatible-models')?.textContent.includes('text-first')) {
  throw Error('语言器官看到了嵌入模型');
}
await clickDrawer('预览完整提示词');
await wait(() => document.querySelector('dialog.prompts-dialog[open] .prompts-preview-body pre'),
  '器官卡实际预览');
""",
        )
        assert requests.writes == 0 and requests.previews == 1 and requests.indexes == 2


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
await wait(() => drawer()?.querySelector('.organ-index-row'), '初始索引统计');
await clickDrawer('text-first');
await wait(() => currentBindings().join() === 'text-first', '第一次编辑');
await clickDrawer('text-second');
await wait(() => currentBindings().join() === 'text-first,text-second', '第二次编辑');
if (drawer().querySelector('.organ-index-row') || text('配置已保存并读回')) {
  throw Error('未确认时展示统计或成功');
}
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
    drawer().querySelector('.organ-index-row')) {
  throw Error('第一次回执覆盖第二次编辑');
}
""",
        )
        requests.second_release.set()
        _evaluate(
            browser,
            JS
            + """
await wait(() => text('配置已保存并读回') && drawer()?.querySelector('.organ-index-row'),
  '回执和统计');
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
await clickDrawer('上移 text-second');
await wait(() => text('临时候选拒绝'), '保存失败');
if (drawer().querySelector('.organ-index-row') || text('配置已保存并读回')) {
  throw Error('保存失败仍展示旧结果');
}
if (currentBindings().join() !== 'text-second,text-first') throw Error('保存失败丢失草稿');
await clickDrawer('放弃草稿并重新读取');
await wait(() => currentBindings().join() === 'text-first,text-second' &&
  drawer()?.querySelector('.organ-index-row'), '只读恢复');
await clickDrawer('关闭');
""",
        )
        assert requests.writes == 3 and requests.indexes == 3
        assert tomllib.loads(rig.paths.models_config_file.read_text("utf-8")) == saved
        requests.read_status = 403
        _evaluate(
            browser,
            JS
            + """
await press('刷新器官');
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
await press('刷新器官');
await wait(() => text('没有活动会话') && !card('text_embedding'), '401清除候选内容');
""",
        )
