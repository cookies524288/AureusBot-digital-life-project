"""新壳提示词入口、实际临时写回和无需调用模型的预览。"""

import base64
import json
import os
import socket
import subprocess
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from aureus.web.server import SESSION_COOKIE
from tests.web.config_rig import ConfigRig
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_prompt_api import IDENTITY
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
PREVIEW_HTML = "src/routes/prompts/preview-fixture.html"

FIELDS = r"""
const editor = () => document.querySelector('#prompt-source');
const search = () => document.querySelector('input[type=search]');
const organ = () => document.querySelector('.prompts-directory select');
const directory = () => document.querySelector('[aria-label="提示词目录"]');
const change = (field, value) => {
  const native = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype :
    field instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(native, 'value').set.call(field, value);
  field.dispatchEvent(new Event(field.tagName === 'SELECT' ? 'change' : 'input', {bubbles:true}));
};
const press = async title => (await wait(() => button(title), title)).click();
const ready = () => location.pathname === '/prompts' && heading('Prompt 管理') && editor();
const open = async () => {
  const more = document.querySelector('nav details');
  if (!more.open) more.querySelector('summary').click();
  link('/prompts').click();
  await wait(ready, '完整目录与编辑器');
};
const pick = async (key, label) => {
  change(search(), key);
  const entry = await wait(() => [...directory().querySelectorAll('button')]
    .find(node => node.innerText === label), label);
  entry.click();
};
"""


@dataclass
class Reads:
    catalog: int = 0
    previews: int = 0
    writes: int = 0
    catalog_status: int = 200
    catalog_fault_after_write: bool = False


@contextmanager
def _service(
    tmp_path: Path, preview_assets: Path | None = None
) -> Iterator[tuple[str, ConfigRig, Reads]]:
    rig = ConfigRig(tmp_path, prompt_identity=IDENTITY)
    counts = Reads()

    @rig.app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/api/prompts":
            counts.catalog += 1
            if counts.catalog_status != 200:
                return JSONResponse(
                    {"detail": "临时测试拒绝读取"}, status_code=counts.catalog_status
                )
        elif request.url.path.endswith("/prompt-preview"):
            counts.previews += 1
        elif request.url.path.startswith("/api/prompts/"):
            counts.writes += 1
            if counts.catalog_fault_after_write:
                counts.catalog_status = 500
        return await call_next(request)

    if preview_assets is not None:
        html = preview_assets / PREVIEW_HTML

        @rig.app.get("/prompts-preview-fixture")
        async def fixture() -> HTMLResponse:
            return HTMLResponse(html.read_text(encoding="utf-8"))

        rig.app.mount("/prompts-preview-assets", StaticFiles(directory=preview_assets))

    try:
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(rig.app, access_log=False, log_level="warning"))
            thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield origin, rig, counts
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_prompts_bookmark_and_twenty_cached_returns(tmp_path: Path, width: int) -> None:
    assert any((CONSOLE_ROOT / "assets").glob("prompts-*.js")), "先构建提示词发布产物"
    with (
        _service(tmp_path) as (origin, _, counts),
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
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览') && text('测试状态'), '总览就绪');")
        assert counts.catalog == counts.previews == 0
        metrics = _evaluate(
            browser,
            FIELDS
            + """
const start = performance.now(); await open();
const first = performance.now() - start;
if (document.documentElement.scrollWidth > innerWidth) throw Error('提示词页横向溢出');
change(search(), 'reply_instruction');
await wait(() => [...directory().querySelectorAll('button')].some(node =>
  node.innerText === '发言要求'), '按键搜索');
const samples = [];
for (let index = 0; index < 20; index++) {
  link('/overview').click(); await wait(() => heading('总览'), '返回总览');
  const started = performance.now(); await open();
  if (search().value !== 'reply_instruction') throw Error('离页丢失目录筛选');
  samples.push(performance.now() - started);
}
samples.sort((left, right) => left - right);
return {first, p95: samples[18]};
""",
        )
        assert isinstance(metrics, dict)
        assert metrics["first"] <= 1000 and metrics["p95"] <= 300, metrics
        assert counts.catalog == 1 and counts.previews == 0
        _navigate(browser, "/#prompts", location="/prompts")
        refresh = _evaluate(
            browser, FIELDS + "await wait(ready, '旧书签首屏'); return performance.now();"
        )
        assert isinstance(refresh, float | int) and refresh <= 1000, refresh
        print(f"提示词 {width}px：{metrics}, 书签首屏={refresh:.1f}ms，20次缓存无额外读取")
        screenshot = browser.command("Page.captureScreenshot")["data"]
        (tmp_path / f"prompts-{width}.png").write_bytes(base64.b64decode(screenshot))


def test_prompts_read_only_save_restore_and_auth(tmp_path: Path) -> None:
    marker = "【合成覆盖已经生效】"
    with (
        _service(tmp_path) as (origin, rig, counts),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
    ):
        _navigate(browser, "/prompts")
        _evaluate(
            browser,
            """
await wait(() => heading('登录 Aureus'), '提示词需要登录');
if (new URLSearchParams(location.search).get('next') !== '/prompts') throw Error('回跳路径不正确');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            FIELDS
            + """
await wait(ready, '登录返回提示词');
if (button('预览完整提示词')) throw Error('目录不应接管器官卡的预览入口');
change(organ(), 'planner');
await pick('PLAN_FORMAT', '回应规划输出协议');
await wait(() => editor().readOnly && text('固定片段'), '只读模板');
if ([...document.querySelectorAll('button')].some(node =>
  ['保存', '恢复默认'].includes(node.innerText))) throw Error('固定片段出现写操作');
change(organ(), 'replyer');
await wait(() => text('没有匹配的提示词。'), '器官筛选排除另一个器官的模板');
await pick('REPLY_INSTRUCTION', '发言要求');
await wait(() => !editor().readOnly && text('无变量'), '可编辑片段');
window.originalPrompt = editor().value;
change(editor(), '$malformed');
await press('保存');
await wait(() => document.querySelector('.prompts-page [role=alert]'), '服务端拒绝无效变量');
if (editor().value !== '$malformed' || editor().readOnly) throw Error('失败丢失草稿');
""",
        )
        assert counts.writes == 1
        assert not (rig.paths.home / "prompts.toml").exists()
        counts.catalog_fault_after_write = True
        _evaluate(
            browser,
            FIELDS
            + f"const marker = {json.dumps(marker)};"
            + """
change(editor(), marker + window.originalPrompt);
await new Promise(requestAnimationFrame);
await press('保存');
try {
  await wait(() => text('写入已确认，但重新读取失败') && editor().readOnly, '写入与读回分开');
} catch (error) {
  const detail = document.querySelector('.prompts-page [role=alert]')?.innerText;
  throw Error(`${error.message}; ${detail}`);
}
if (editor().value !== marker + window.originalPrompt) throw Error('读回失败丢失草稿');
""",
        )
        assert counts.writes == 2 and counts.catalog == 2 and counts.previews == 0
        path = rig.paths.home / "prompts.toml"
        assert tomllib.loads(path.read_text(encoding="utf-8"))["reply_instruction"].startswith(
            marker
        )
        counts.catalog_fault_after_write = False
        counts.catalog_status = 200
        _evaluate(
            browser,
            FIELDS
            + f"const marker = {json.dumps(marker)};"
            + """
await press('重新读取提示词');
await wait(() => text('已保存提示词。') && !editor().readOnly && text('自定义'), '只重试读取');
if (!editor().value.startsWith(marker)) throw Error('重读未显示落盘文本');
await press('恢复默认');
await wait(() => text('已恢复默认模板。') && editor().value === window.originalPrompt &&
  !editor().readOnly, '恢复后读回');
""",
        )
        assert counts.writes == 3 and counts.catalog == 4 and counts.previews == 0
        assert not path.exists() or "reply_instruction" not in tomllib.loads(
            path.read_text(encoding="utf-8")
        )
        counts.catalog_status = 403
        _evaluate(
            browser,
            FIELDS
            + """
await press('刷新提示词');
await wait(() => text('临时测试拒绝读取') && !editor(), '资源拒绝隐藏旧数据');
if (location.pathname !== '/prompts') throw Error('403不能注销会话');
""",
        )
        counts.catalog_status = 200
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            FIELDS
            + """
await press('重新读取提示词');
await wait(() => heading('登录 Aureus') && text('登录已失效'), '真实401');
if (new URLSearchParams(location.search).get('next') !== '/prompts') throw Error('回跳路径不正确');
""",
        )
        _form(browser, GOOD)
        _evaluate(browser, FIELDS + "await wait(ready, '重新登录返回提示词');")


@pytest.fixture(scope="module")
def preview_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("organs-prompt-preview")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; "
            "await build({configFile:false, base:'/prompts-preview-assets/',"
            "esbuild:{jsx:'automatic'}, build:{outDir:process.env.PREVIEW_OUTPUT,"
            "rollupOptions:{input:'src/routes/prompts/preview-fixture.html'}}});",
        ],
        env={**os.environ, "PREVIEW_OUTPUT": str(output)},
        cwd=FRONTEND,
        check=True,
    )
    return output


def test_isolated_organ_prompt_preview_reads_active_configuration(
    tmp_path: Path, preview_assets: Path
) -> None:
    marker = "【合成预览覆盖】"
    with (
        _service(tmp_path, preview_assets) as (origin, rig, counts),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        path = "/api/prompts/reply_instruction"
        response = client.put(path, json={"source": marker})
        assert response.status_code == 200
        assert tomllib.loads((rig.paths.home / "prompts.toml").read_text("utf-8")) == {
            "reply_instruction": marker
        }
        _navigate(browser, "/prompts-preview-fixture")
        assert counts.previews == 0
        _evaluate(
            browser,
            FIELDS
            + f"const marker = {json.dumps(marker)};"
            + """
await press('预览回复器');
await wait(() => document.querySelector('dialog[open]')?.innerText.includes(marker),
  '运行预览生效');
const select = document.querySelector('dialog select');
if (select.options.length < 2 || !text('合成场景')) throw Error('缺少合成场景说明');
change(select, select.options[1].value);
await wait(() => select.selectedIndex === 1 && document.querySelector('.prompts-preview-body h3'),
  '切换场景与角色显示');
await press('关闭');
await press('预览视觉器官');
await wait(() => document.querySelector('.prompts-preview-body')?.innerText
  .includes('〔来信图片〕'), '合成图片占位');
if (document.querySelector('dialog img')) throw Error('合成预览不读取实际图片');
await press('关闭');
""",
        )
        assert client.delete(path).status_code == 200
        _evaluate(
            browser,
            FIELDS
            + f"const marker = {json.dumps(marker)};"
            + """
await press('预览回复器');
await wait(() => document.querySelector('.prompts-preview-body h3'), '恢复后的实时预览');
if (document.querySelector('dialog').innerText.includes(marker)) throw Error('覆盖仍有效');
""",
        )
        assert counts.previews == 3 and counts.writes == 2
