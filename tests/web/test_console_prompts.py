"""新壳提示词入口、实际临时写回和无需调用模型的预览。"""

import base64
import json
import os
import socket
import subprocess
import tomllib
from asyncio import to_thread
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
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

from aureus.web.server import SESSION_COOKIE
from tests.web.config_rig import ConfigRig
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_model_editor_appearance import source_console
from tests.web.test_prompt_api import IDENTITY
from tests.web.test_resource_browser import Browser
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
const press = async title => {
  const control = await wait(() => button(title), title);
  control.focus();
  control.click();
};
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
    preview_release: Event | None = None


@contextmanager
def _service(
    tmp_path: Path, preview_assets: Path | None = None, *, legacy_prompts: bytes | None = None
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
            if counts.preview_release is not None:
                assert await to_thread(counts.preview_release.wait, 10)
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

    if legacy_prompts is not None:

        @rig.app.get("/prompts-legacy-reference")
        async def reference() -> HTMLResponse:
            return HTMLResponse(legacy_prompts)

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
                if counts.preview_release is not None:
                    counts.preview_release.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


@pytest.mark.usefixtures("load_current_prompt_assets")
@pytest.mark.parametrize("width", [390, 1280])
def test_prompts_bookmark_and_twenty_cached_returns(tmp_path: Path, width: int) -> None:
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


@pytest.mark.usefixtures("load_current_prompt_assets")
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
const controls = [...document.querySelectorAll('.prompts-actions button')];
if (controls.some(node => node.textContent === '保存')) throw Error('固定片段出现保存操作');
const restore = controls.find(node => node.textContent === '恢复默认');
if (!restore?.disabled) throw Error('固定片段应保留禁用的恢复默认按钮');
restore.click();
""",
        )
        assert counts.writes == 0
        _evaluate(
            browser,
            FIELDS
            + """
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
if (document.activeElement !== editor()) throw Error('保存读回后未回焦编辑框');
""",
        )
        assert counts.writes == 2 and counts.catalog == 3
        _evaluate(
            browser,
            FIELDS
            + """
const modified = editor().value + '\\n合成的第二次修改';
change(editor(), modified);
await new Promise(requestAnimationFrame);
await press('保存');
await wait(() => text('已保存提示词。') && text('自定义') && !editor().readOnly &&
  !button('保存'), '一次保存成功并读回');
if (editor().value !== modified || document.activeElement !== editor()) {
  throw Error('保存读回后应显示新文本并回焦编辑框');
}
""",
        )
        assert counts.writes == 3 and counts.catalog == 4
        _evaluate(
            browser,
            FIELDS
            + """
await press('恢复默认');
await wait(() => text('已恢复默认模板。') && editor().value === window.originalPrompt &&
  !editor().readOnly, '恢复后读回');
if (document.activeElement !== editor()) throw Error('恢复默认读回后未回焦编辑框');
""",
        )
        assert counts.writes == 4 and counts.catalog == 5 and counts.previews == 0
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
const dialog = select.closest('dialog');
const description = document.getElementById(dialog.getAttribute('aria-describedby'));
if (!description?.textContent.includes('不调用模型')) throw Error('缺少合成预览说明');
const note = dialog.querySelector('.prompts-preview-note');
if (!note?.innerText.includes('有命中时附记忆、人际与习得表达')) throw Error('缺少原场景说明');
if (select.options.length < 2) throw Error('缺少可切换场景');
change(select, select.options[1].value);
await wait(() => select.selectedIndex === 1 && document.querySelector('.prompts-preview-body h4'),
  '切换场景与角色显示');
dialog.querySelector('button[aria-label="关闭预览"]').click();
await wait(() => !dialog.open && document.activeElement === button('预览回复器'), '关闭并回焦');
await press('预览视觉器官');
await wait(() => document.querySelector('.prompts-preview-body')?.innerText
  .includes('〔来信图片〕'), '合成图片占位');
if (document.querySelector('dialog img')) throw Error('合成预览不读取实际图片');
document.querySelector('dialog button[aria-label="关闭预览"]').click();
await wait(() => !document.querySelector('dialog[open]') &&
  document.activeElement === button('预览视觉器官'), '关闭并回焦');
""",
        )
        assert client.delete(path).status_code == 200
        _evaluate(
            browser,
            FIELDS
            + f"const marker = {json.dumps(marker)};"
            + """
await press('预览回复器');
await wait(() => document.querySelector('.prompts-preview-body h4'), '恢复后的实时预览');
if (document.querySelector('dialog').innerText.includes(marker)) throw Error('覆盖仍有效');
""",
        )
        assert counts.previews == 3 and counts.writes == 2


@pytest.fixture(scope="module")
def built_prompt_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("console-prompts-appearance")
    subprocess.run(
        ["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(output)],
        cwd=FRONTEND,
        check=True,
    )
    return output


@pytest.fixture
def load_current_prompt_assets(monkeypatch: pytest.MonkeyPatch, built_prompt_assets: Path) -> None:
    from aureus.web import server

    register = server.register_console_assets
    monkeypatch.setattr(
        server,
        "register_console_assets",
        lambda app, root, *, default: register(app, built_prompt_assets, default=default),
    )


@pytest.fixture(scope="module")
def legacy_prompt_page() -> bytes:
    return subprocess.check_output(
        ["git", "show", "dc224ded:aureus/web/static/index.html"], cwd=FRONTEND
    )


def _press_preview_key(browser: Browser, key: str, code: int) -> None:
    browser.command(
        "Input.dispatchKeyEvent",
        type="keyDown",
        key=key,
        code=key,
        windowsVirtualKeyCode=code,
    )


def _release_preview_key(browser: Browser, key: str, code: int) -> None:
    browser.command(
        "Input.dispatchKeyEvent",
        type="keyUp",
        key=key,
        code=key,
        windowsVirtualKeyCode=code,
    )


@pytest.mark.usefixtures("load_current_prompt_assets")
@pytest.mark.parametrize(("width", "height"), [(1280, 800), (390, 844)])
def test_prompt_preview_appearance_matches_legacy(
    tmp_path: Path, legacy_prompt_page: bytes, width: int, height: int
) -> None:
    with (
        _service(tmp_path, legacy_prompts=legacy_prompt_page) as (origin, rig, counts),
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        rig.log_in()
        assert (
            rig.client.put(
                "/api/prompts/reply_instruction",
                json={"source": "【合成对照】"},
            ).status_code
            == 200
        )
        browser.command(
            "Network.setCookie",
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
            url=origin,
        )
        for theme in ("light", "dark"):
            for motion in ("no-preference", "reduce"):
                browser.command(
                    "Emulation.setEmulatedMedia",
                    features=[{"name": "prefers-reduced-motion", "value": motion}],
                )
                samples = []
                for path in ("/prompts-legacy-reference#organs", "/organs"):
                    _navigate(browser, path)
                    _evaluate(
                        browser,
                        f"""
document.documentElement.dataset.theme = {json.dumps(theme)};
const legacy = location.pathname === '/prompts-legacy-reference';
if (legacy) document.querySelector('#editor-dialog')?.close();
const nodeSelector = legacy ? '#og-grid button[data-organ=replyer]' : 'button[data-organ=replyer]';
const node = await wait(() => document.querySelector(nodeSelector), '器官按钮');
node.focus();
node.click();
""",
                    )
                    _evaluate(
                        browser,
                        """
const trigger = await wait(() => [...document.querySelectorAll('dialog[open] button')]
  .find(node => node.textContent.trim() === '预览完整提示词'), '预览入口');
trigger.focus();
window.previewTrigger = trigger;
window.previewOwner = trigger.closest('dialog');
trigger.click();
""",
                    )
                    samples.append(
                        _evaluate(
                            browser,
                            f"""
const dialog = await wait(
  () => document.querySelector('#prompt-preview[open],.prompts-dialog[open]'), '预览打开');
if (!window.previewOwner?.open) throw Error('外层编辑器未打开');
const closer = dialog.querySelector('button[aria-label="关闭预览"]');
if (document.activeElement !== closer) throw Error('预览未先聚焦关闭按钮');
const style = getComputedStyle(dialog), backdrop = getComputedStyle(dialog, '::backdrop');
const frames = dialog.getAnimations().map(animation => animation.effect.getKeyframes().map(frame =>
  [frame.opacity, frame.filter, frame.translate, frame.scale]));
if ({json.dumps(motion)} === 'no-preference' &&
    (!frames.length || style.animationDuration !== '0.53s'))
  throw Error('预览入场动画未运行');
await Promise.all(dialog.getAnimations().map(animation => animation.finished));
await document.fonts.ready;
const body = dialog.querySelector('#prompt-preview-body,.prompts-preview-body');
await wait(() => body.textContent.includes('【合成对照】'), '合成预览配置');
const rect = node => {{
  const box = node.getBoundingClientRect();
  return [box.x, box.y, box.width, box.height];
}};
const normalizeColor = value => {{
  const context = document.createElement('canvas').getContext('2d');
  context.fillStyle = value;
  return context.fillStyle;
}};
const icon = closer.querySelector('svg');
const iconPath = icon.querySelector('path') ?? document.querySelector('#i-close path');
const scene = dialog.querySelector('label'), select = scene.querySelector('select');
const note = body.querySelector('.muted,.prompts-preview-note');
const result = {{
  dialog: rect(dialog), head: rect(dialog.querySelector('header')),
  title: rect(dialog.querySelector('h3')),
  closer: rect(closer), icon: rect(icon), iconPath: iconPath.getAttribute('d'),
  scene: rect(scene), select: rect(select), selectImage: getComputedStyle(select).backgroundImage,
  body: rect(body), note: rect(note), noteText: note.textContent,
  roles: [...body.querySelectorAll('h4')].map(node => node.textContent),
  surface: normalizeColor(style.backgroundColor), text: normalizeColor(style.color),
  color: normalizeColor(getComputedStyle(note).color), border: normalizeColor(style.borderTopColor),
  shadow: style.boxShadow, radius: style.borderRadius, backdrop: backdrop.backgroundColor,
  blur: backdrop.backdropFilter, duration: style.animationDuration,
  backdropDuration: backdrop.animationDuration,
  timing: style.animationTimingFunction, frames,
}};
body.scrollTop = 300;
const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
setValue.call(select, select.options[1].value);
select.dispatchEvent(new Event('change', {{bubbles: true}}));
await wait(() => select.selectedIndex === 1 && body.scrollTop === 0, '切换场景复位滚动');
return result;
""",
                        )
                    )
                    variant = "legacy" if path.startswith("/prompts-") else "react"
                    screenshot = browser.command("Page.captureScreenshot")["data"]
                    (tmp_path / f"preview-{width}-{theme}-{motion}-{variant}.png").write_bytes(
                        base64.b64decode(screenshot)
                    )
                    _evaluate(
                        browser,
                        """
document.querySelector('dialog[open] button[aria-label="关闭预览"]').click();
""",
                    )
                    _evaluate(
                        browser,
                        """
await wait(
  () => !document.querySelector('#prompt-preview[open],.prompts-dialog[open]'), '关闭预览');
if (!window.previewOwner?.open) throw Error('关闭预览时关闭了外层编辑器');
await wait(() => window.previewTrigger === document.activeElement, '回焦预览入口');
""",
                    )
                assert samples[0] == samples[1], (theme, motion, samples)
        assert counts.previews == 8


def test_prompt_preview_aborts_pending_read_on_escape(tmp_path: Path, preview_assets: Path) -> None:
    with (
        _service(tmp_path, preview_assets) as (origin, rig, counts),
        _console_browser(tmp_path / "chrome", origin, 390, 844) as browser,
    ):
        rig.log_in()
        browser.command(
            "Network.setCookie",
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
            url=origin,
        )
        counts.preview_release = Event()
        _navigate(browser, "/prompts-preview-fixture")
        _evaluate(
            browser,
            FIELDS
            + """
const nativeFetch = window.fetch;
window.fetch = (input, options) => {
  if (String(input).endsWith('/prompt-preview')) window.previewSignal = options.signal;
  return nativeFetch(input, options);
};
await press('预览回复器');
await wait(() => window.previewSignal && document.querySelector('dialog[open]'), '发起预览');
""",
        )
        deadline = monotonic() + 5
        while counts.previews != 1:
            assert monotonic() < deadline, "合成服务未收到在途请求"
            sleep(0.02)
        _press_preview_key(browser, "Escape", 27)
        _evaluate(
            browser,
            """
await wait(() => window.previewSignal.aborted && !document.querySelector('dialog[open]') &&
  document.activeElement === button('预览回复器'), '取消在途读取并回焦');
""",
        )
        _release_preview_key(browser, "Escape", 27)
        counts.preview_release.set()
        assert counts.previews == 1 and counts.writes == 0


def test_organ_prompt_preview_escape_closes_both_dialogs_and_aborts_read(
    tmp_path: Path,
) -> None:
    with (
        _service(tmp_path) as (api_origin, rig, counts),
        source_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        rig.log_in()
        browser.command(
            "Network.setCookie",
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
            url=origin,
        )
        counts.preview_release = Event()
        _navigate(browser, "/organs")
        _evaluate(
            browser,
            """
const organ = await wait(
  () => document.querySelector('button[data-organ="replyer"]'), '回复器节点');
organ.focus();
organ.click();
const editor = await wait(() => [...document.querySelectorAll('dialog[open]')]
  .find(dialog => dialog.classList.contains('organ-editor-drawer')), '器官编辑器');
const previewTrigger = await wait(() => [...editor.querySelectorAll('button')]
  .find(button => button.textContent.trim() === '预览完整提示词'), '提示词预览入口');
await wait(() => editor.open, '父编辑器保持打开');
const nativeFetch = window.fetch;
window.previewWrites = [];
window.fetch = (input, options) => {
  const method = (options?.method ?? 'GET').toUpperCase();
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) window.previewWrites.push(String(input));
  if (String(input).endsWith('/prompt-preview')) {
    window.previewSignal = options.signal;
    return nativeFetch(input, options).catch(error => {
      window.previewFetchError = error.name;
      throw error;
    });
  }
  return nativeFetch(input, options);
};
previewTrigger.focus();
window.organTrigger = organ;
window.editor = editor;
previewTrigger.click();
await wait(
  () => window.previewSignal && document.querySelector('.prompts-dialog[open]'), '预览与在途请求');
if (!editor.open || document.querySelectorAll('dialog[open]').length !== 2) {
  throw Error('预览打开后应有两层弹窗');
}
""",
        )
        deadline = monotonic() + 5
        while counts.previews != 1:
            assert monotonic() < deadline, "合成服务未收到器官提示词预览请求"
            sleep(0.02)
        _press_preview_key(browser, "Escape", 27)
        _evaluate(
            browser,
            """
await wait(() => window.previewSignal.aborted && window.previewFetchError === 'AbortError' &&
  !document.querySelector('dialog[open]'), '取消请求并关闭两层弹窗');
if (window.previewWrites.length) throw Error('预览或 Escape 产生了写请求');
await wait(() => document.activeElement === window.organTrigger, '焦点退出到原器官节点');
""",
        )
        _release_preview_key(browser, "Escape", 27)
        counts.preview_release.set()
        assert counts.previews == 1 and counts.writes == 0


@pytest.mark.usefixtures("load_current_prompt_assets")
@pytest.mark.parametrize(("width", "height"), [(1280, 800), (690, 800), (390, 844)])
def test_prompts_appearance_matches_legacy(
    tmp_path: Path, legacy_prompt_page: bytes, width: int, height: int
) -> None:
    with (
        _service(tmp_path, legacy_prompts=legacy_prompt_page) as (origin, rig, counts),
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        rig.log_in()
        browser.command(
            "Network.setCookie",
            name=SESSION_COOKIE,
            value=rig.client.cookies[SESSION_COOKIE],
            url=origin,
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[
                {"name": "prefers-reduced-motion", "value": "reduce"},
            ],
        )
        mismatches = {}
        for theme in ("light", "dark"):
            samples = []
            for path in ("/prompts-legacy-reference#prompts", "/prompts"):
                _navigate(browser, path)
                samples.append(
                    _evaluate(
                        browser,
                        f"""
document.documentElement.dataset.theme = {json.dumps(theme)};
await wait(() => document.querySelector('#prompt-source')?.getClientRects().length, '提示词编辑框');
await document.fonts.ready;
const page = document.querySelector('#page-prompts,.prompts-page');
const layout = page.querySelector('.prompt-layout,.prompts-layout');
const list = layout.querySelector('[aria-label="提示词目录"]');
const header = page.querySelector('.page-head,.console-page-header');
const title = header.querySelector('h1,h2');
const sample = (node, properties) => {{
  const rect = node.getBoundingClientRect(), style = getComputedStyle(node);
  const canvas = document.createElement('canvas').getContext('2d');
  return {{box: [rect.x, rect.y, rect.width, rect.height], style: properties.map(property => {{
    if (!property.endsWith('Color')) return style[property];
    canvas.fillStyle = '#000';
    canvas.fillStyle = style[property];
    return canvas.fillStyle;
  }})}};
}};
const fieldProps = ['padding', 'fontFamily', 'fontSize', 'lineHeight', 'backgroundColor',
  'color', 'borderTopColor', 'borderRadius'];
const buttonProps = [...fieldProps, 'boxShadow', 'transition', 'fontWeight'];
const snapshot = () => {{
  const editor = document.querySelector('#prompt-source');
  const actions = page.querySelector('.prompt-actions,.prompts-actions');
  const controls = [...actions.querySelectorAll('button')];
  const save = controls.find(node => node.textContent === '保存');
  const restore = controls.find(node => node.textContent === '恢复默认');
  return {{
  header: sample(header, ['marginBottom', 'alignItems']),
  title: sample(title, ['fontSize', 'lineHeight', 'fontWeight', 'margin']),
  grid: sample(layout, ['gridTemplateColumns', 'gap']),
  directory: sample(list.parentElement, ['padding', 'gap', 'borderRadius', 'boxShadow']),
  list: sample(list, ['maxHeight', 'gap', 'flexDirection']),
  selected: sample(list.querySelector('button[aria-pressed=true]'), buttonProps),
  filter: sample(layout.querySelector('select'), [...fieldProps, 'backgroundImage']),
  search: sample(layout.querySelector('input[type=search]'), fieldProps),
  editor: sample(editor.parentElement, ['padding', 'gap', 'borderRadius', 'boxShadow']),
  source: sample(editor, [...fieldProps, 'minHeight', 'resize']),
  state: sample(editor.parentElement.querySelector('[role=status]'), ['color', 'fontSize']),
  variables: sample(editor.previousElementSibling, ['color', 'fontSize']),
  actions: sample(actions, ['gap', 'flexWrap']),
  save: save ? sample(save, buttonProps) : null,
  restore: sample(restore, [...buttonProps, 'opacity', 'cursor']),
  readonly: editor.readOnly,
  restoreDisabled: restore.disabled,
  }};
}};
const editable = snapshot();
const editableSource = document.querySelector('#prompt-source');
editableSource.focus();
const focused = sample(editableSource, [...fieldProps, 'boxShadow', 'outline', 'outlineOffset']);
editableSource.blur();
const fixedItem = [...list.querySelectorAll('button')]
  .find(node => node.textContent === '回应规划输出协议');
fixedItem.click();
const fixedSource = await wait(() => document.querySelector('#prompt-source[readonly]'),
  '固定片段');
fixedSource.blur();
for (let node = fixedSource; node; node = node.parentElement) node.scrollTop = 0;
return {{editable, focused, fixed: snapshot()}};
""",
                    )
                )
            legacy, react = samples
            assert isinstance(legacy, dict) and isinstance(react, dict)
            mismatches.update(
                {
                    (theme, key): (value, react[key])
                    for key, value in legacy.items()
                    if value != react[key]
                }
            )
        assert not mismatches, str(mismatches)
        assert counts.writes == 0
