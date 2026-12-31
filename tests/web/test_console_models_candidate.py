"""独立模型候选的回环浏览器合同，仅使用临时模型配置和合成密钥。"""

import asyncio
import os
import secrets
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from aureus.organs.model_catalog import list_provider_models, probe_provider
from aureus.web import config_api
from aureus.web import server as web_server
from aureus.web.console_assets import register_console_assets
from tests.web.browser_harness import Browser, start_browser_server_thread
from tests.web.config_rig import ConfigRig
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
HTML_FILE = "src/routes/models/browser-fixture.html"
CONTROLS = r"""
const dialog = () => [...document.querySelectorAll('dialog[open]')].at(-1);
const modelPicker = () => dialog()?.querySelector('button[aria-label="选择厂商模型"]:enabled');
const field = (label, root = dialog() ?? document) => [...root.querySelectorAll('label')]
  .find(node => node.textContent.trim().startsWith(label))?.control;
const change = (control, value) => {
  const prototype = control instanceof HTMLSelectElement ? HTMLSelectElement.prototype
    : control instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype
    : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, 'value').set.call(control, value);
  const event = control.tagName === 'SELECT' ? 'change' : 'input';
  control.dispatchEvent(new Event(event, {bubbles:true}));
};
const press = async label => (await wait(() => button(label), `按钮：${label}`)).click();
const pressAria = async label => (await wait(() => [
  ...document.querySelectorAll('button:enabled')].find(node =>
    node.ariaLabel === label && node.getClientRects().length), `按钮：${label}`)).click();
const action = verb => [...document.querySelectorAll(
  'table[aria-label="模型列表"] button[aria-label]')]
  .find(node => node.ariaLabel.startsWith(`${verb}模型 `) && node.checkVisibility());
const selectProvider = async name => {
  const target = await wait(() => [...document.querySelectorAll(
    '[aria-label="模型厂商"] button[aria-pressed]')]
    .find(node => node.checkVisibility() && node.firstElementChild.firstChild.textContent === name),
    '厂商入口');
  target.click();
  await wait(() => target.ariaPressed === 'true', '选中指定厂商');
};
const invoke = async verb => (await wait(() => {
  const target = action(verb);
  return target && !target.disabled ? target : null;
}, verb)).click();
const check = (condition, label) => { if (!condition) throw Error(label); };
const checkStaticModel = async label => {
  const name = await wait(() => [...document.querySelectorAll(
    'table[aria-label="模型列表"] td[data-kind="name"]')]
    .find(cell => !cell.closest('[inert]') && cell.checkVisibility() &&
      cell.innerText.includes(label)), '可见的模型名称');
  const table = name.closest('table');
  check(!name.querySelector('button, a, summary, [role=button], [tabindex]') &&
    !name.matches('[aria-expanded], [tabindex], [role=button]'), '模型名称为普通文本');
  name.click();
  await new Promise(resolve => requestAnimationFrame(resolve));
  check(!table.querySelector('td[colspan]') && !dialog() && !text('测试约') &&
    !text('可能收费') && !text('HEAD 请求'), '点击名称无详情、测试计划或常驻收费提示');
  check(action('测试')?.dataset.tooltip === '测试能力（可能收费）', '测试按钮保留收费提示');
};
"""
PROBE_CONTROLS = (
    CONTROLS
    + r"""
const probeLayout = () => {
  const table = document.querySelector('table[aria-label="模型列表"]');
  check(!table.querySelector('td[colspan]') &&
    [...table.tBodies].every(body => body.rows.length === 1), '测速不增加模型行');
  return [table, ...table.querySelectorAll('tbody tr, td[data-kind="actions"] button')]
    .map(node => [node.offsetLeft, node.offsetTop, node.offsetWidth, node.offsetHeight]);
};
const startProbe = async () => {
  await wait(() => action('测试')?.matches(':enabled'), '模型测试按钮');
  await document.fonts.ready;
  window.modelLayout = probeLayout();
  await invoke('测试');
};
const checkProbe = async busy => {
  await wait(() => {
    const probe = action('测试');
    return probe?.disabled === busy && probe.ariaBusy === String(busy);
  }, busy ? '测速中禁用重复请求' : '测速结束恢复按钮');
  check(JSON.stringify(probeLayout()) === JSON.stringify(window.modelLayout),
    '测速期间表格、模型行与操作按钮布局保持不变');
  check(!dialog() && ![...document.querySelectorAll('button')].some(node =>
    /暂停后续测试|继续测试|重试失败项|管理模型测试|重新完整测试/.test(
      node.innerText + node.ariaLabel)), '不自动弹窗或提供额外测速操作');
};
"""
)


@dataclass
class Trace:
    reads: int = 0
    writes: int = 0
    write_status: int = 200
    restart_on_write: bool = False
    fail_readback: bool = False
    read_status: int = 200
    probes: list[str] = field(default_factory=list)
    catalog_error: str = ""
    empty_catalog: bool = False
    transport: list[tuple[str, str]] = field(default_factory=list)
    hold_key: bool = False
    key_written: Event = field(default_factory=Event)
    release_key: Event = field(default_factory=Event)
    hold_probe: str = ""
    probing: Event = field(default_factory=Event)
    release_probe: Event = field(default_factory=Event)
    probe_failure: str = ""
    probe_passes: bool = False
    steps: list[str] = field(default_factory=list)


@pytest.fixture(scope="module")
def models_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("models-fixture-bundle")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:false, base:'/models-fixture/',"
            "esbuild:{jsx:'automatic'}, build:{outDir:process.env.MODELS_FIXTURE_OUT,"
            "rollupOptions:{input:'src/routes/models/browser-fixture.html'}}});",
        ],
        env={**os.environ, "MODELS_FIXTURE_OUT": str(output)},
        cwd=FRONTEND,
        check=True,
    )
    return output


@pytest.fixture(scope="module")
def production_console(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # 同产物交互验收先做一次受控构建；已有受控产物时直接复用，不重复构建。
    if override := os.environ.get("AUREUS_CONSOLE_BUNDLE"):
        root = Path(override)
        assert (root / "index.html").is_file(), f"找不到受控新壳构建：{root}"
        return root
    directory = tmp_path_factory.mktemp("models-production-console")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:'vite.config.ts',"
            "build:{outDir:process.env.CONSOLE_OUT,emptyOutDir:true}});",
        ],
        cwd=FRONTEND,
        env={**os.environ, "CONSOLE_OUT": str(directory)},
        check=True,
    )
    return directory


@contextmanager
def models_service(
    tmp_path: Path,
    bundle: Path | None,
    monkeypatch: pytest.MonkeyPatch,
    *,
    console: Path | None = None,
) -> Iterator[tuple[str, ConfigRig, Trace]]:
    if console is not None:
        monkeypatch.setattr(
            web_server,
            "register_console_assets",
            lambda app, _: register_console_assets(app, console),
        )
    rig = ConfigRig(tmp_path / "temporary-models")
    app = cast(FastAPI, rig.client.app)
    trace = Trace()

    def catalog_reply(request: httpx.Request) -> httpx.Response:
        trace.transport.append((request.method, request.url.path))
        assert request.url.host == "fixture.invalid"
        if request.method == "HEAD":
            assert "Authorization" not in request.headers
            return httpx.Response(401)
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": "fixture-model"}, {"id": "other-model"}]})

    transport = httpx.MockTransport(catalog_reply)
    monkeypatch.setattr(
        config_api, "list_provider_models", partial(list_provider_models, transport=transport)
    )
    monkeypatch.setattr(config_api, "probe_provider", partial(probe_provider, transport=transport))

    @app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path in ("/api/models/catalog", "/api/models/provider-test", "/api/models/test"):
            trace.probes.append(path)
        if path == "/api/models/catalog":
            if trace.catalog_error:
                return JSONResponse({"detail": trace.catalog_error}, status_code=503)
            if trace.empty_catalog:
                return JSONResponse({"models": []})
        if path == "/api/models/test":
            assert request.cookies.get("aureus_session")
            _, saved = rig.service.read_models()
            body = await request.json()
            name = body["model"]
            step = body["capability"]
            trace.steps.append(step)
            assert body["expected_model"]["name"] == name
            assert body["expected_provider"]["name"] == body["expected_model"]["provider"]
            selected = next(model for model in saved.models if model.name == name)
            if trace.hold_probe == step:
                trace.probing.set()
                assert await asyncio.to_thread(trace.release_probe.wait, 8)
            if trace.probe_failure:
                return JSONResponse({"detail": trace.probe_failure}, status_code=422)
            check = {
                "capability": step,
                "input": {"messages": [{"content": "合成发送内容"}]},
                "sent": True,
                "reply": "合成测速回复",
                "latency_ms": 12,
            }
            if step == "tools" and not trace.probe_passes:
                check.update(
                    input={"tools": [{"function": {"name": "fixture_tool"}}]},
                    sent=False,
                    reply="",
                    error="合成工具失败",
                )
            return JSONResponse(
                {
                    "model": selected.name,
                    "provider": selected.provider,
                    "kind": selected.kind,
                    "latency_ms": 12,
                    "checks": [check],
                }
            )
        if path == "/api/models":
            if request.method == "GET":
                trace.reads += 1
                if trace.read_status != 200:
                    return JSONResponse({"detail": "合成读取失败"}, status_code=trace.read_status)
            elif request.method == "PUT":
                trace.writes += 1
                if trace.write_status != 200:
                    return JSONResponse({"detail": "合成写入失败"}, status_code=trace.write_status)
                response = await call_next(request)
                if response.status_code == 200 and trace.fail_readback:
                    trace.read_status = 500
                if response.status_code == 200 and trace.restart_on_write:
                    return JSONResponse(
                        {"ok": True, "changed": True, "restart_required": True, "warnings": []}
                    )
                return response
        if path == "/api/keys" and request.method == "POST" and trace.hold_key:
            response = await call_next(request)
            assert response.status_code == 200
            trace.key_written.set()
            assert await asyncio.to_thread(trace.release_key.wait, 8)
            return response
        return await call_next(request)

    if bundle is not None:
        html = (bundle / HTML_FILE).read_text(encoding="utf-8")

        async def fixture() -> HTMLResponse:
            return HTMLResponse(html)

        app.add_api_route("/models-candidate", fixture, methods=["GET"], include_in_schema=False)
        app.mount("/models-fixture", StaticFiles(directory=bundle))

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
                trace.release_key.set()
                trace.release_probe.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


def enter_synthetic_key(browser: Browser, name: str) -> None:
    target = browser.command(
        "Runtime.evaluate",
        expression="document.querySelector('dialog[open]:has([name=value][data-key-sensitive])')",
    )
    assert "objectId" in target["result"]
    updated = browser.command(
        "Runtime.callFunctionOn",
        objectId=target["result"]["objectId"],
        functionDeclaration="""function(fields) {
          for (const [name, value] of Object.entries(fields)) {
            this.querySelector(`[name=${name}]`).value = value;
          }
        }""",
        arguments=[{"value": {"name": name, "value": secrets.token_urlsafe(), "password": GOOD}}],
    )
    assert "exceptionDetails" not in updated, "合成密钥输入控件不可用"


@pytest.mark.parametrize("width", [390, 1280])
def test_catalog_keyboard_focus_and_model_icon_motion(
    tmp_path: Path,
    production_console: Path,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=production_console) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            """[[providers]]
name = "fixture-provider"
protocol = "openai"
base_url = "https://fixture.invalid/v1"

[[models]]
name = "fixture-row"
provider = "fixture-provider"
identifier = "manual-model"
""",
            encoding="utf-8",
        )

        def key(name: str, code: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=name,
                    code=name,
                    windowsVirtualKeyCode=code,
                    **({"text": "\r"} if event == "keyDown" and name == "Enter" else {}),
                )

        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        point = _evaluate(
            browser,
            CONTROLS
            + """
const edit = await wait(() => {
  const control = action('编辑');
  return control && !control.closest('[inert]') && control;
}, '模型操作图标可交互');
edit.scrollIntoView({block:'center'});
const verbs = ['测试', '编辑', '删除'];
for (const verb of verbs) {
  const control = action(verb);
  const rect = control.getBoundingClientRect(), svg = control.querySelector('svg.ui-icon');
  check(control.getAttribute('aria-label') === `${verb}模型 fixture-row`, '名称包含具体模型');
  const touch = innerWidth <= 820 ? 44 : 36;
  check(rect.width >= touch && rect.height >= touch, '按钮触控规格');
  check(svg?.getAttribute('aria-hidden') === 'true', '图标对读屏隐藏');
  const iconRect = svg.getBoundingClientRect();
  check(iconRect.width === 16 && iconRect.height === 16, '像素图标规格');
}
check(action('删除').classList.contains('ui-btn-danger'), '危险按钮样式');
action('测试').focus();
const rect = edit.getBoundingClientRect();
return {x:rect.x + rect.width / 2, y:rect.y + rect.height / 2};
""",
        )
        assert isinstance(point, dict)
        key("Tab", 9)
        _evaluate(
            browser,
            CONTROLS
            + """
check(document.activeElement === action('编辑') &&
  getComputedStyle(action('编辑')).outlineWidth === '2px', '键盘操作焦点环');
""",
        )
        if width == 1280:
            for preference, hover, pressed in (("no-preference", -1, 1), ("reduce", 0, 0)):
                browser.command(
                    "Emulation.setEmulatedMedia",
                    features=[{"name": "prefers-reduced-motion", "value": preference}],
                )
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
                _evaluate(
                    browser,
                    CONTROLS
                    + f"""
const shift = () => getComputedStyle(action('编辑').querySelector('[data-button-face]')).transform;
await wait(() => new DOMMatrix(shift() === 'none' ? undefined : shift()).m42 === {hover},
  '悬停位移');
""",
                )
                browser.command(
                    "Input.dispatchMouseEvent",
                    type="mousePressed",
                    button="left",
                    clickCount=1,
                    **point,
                )
                _evaluate(
                    browser,
                    CONTROLS
                    + f"""
const shift = () => getComputedStyle(action('编辑').querySelector('[data-button-face]')).transform;
await wait(() => new DOMMatrix(shift() === 'none' ? undefined : shift()).m42 === {pressed},
  '按压位移');
""",
                )
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=1, y=1)
                browser.command(
                    "Input.dispatchMouseEvent", type="mouseReleased", button="left", x=1, y=1
                )
        _evaluate(browser, CONTROLS + "action('编辑').focus();")
        key("Enter", 13)
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(dialog, '通过键盘打开编辑');
check(modelPicker().textContent === 'manual-model', '未读取时显示手填标识符');
document.documentElement.dataset.theme = innerWidth <= 820 ? 'dark' : 'light';
const probe = document.createElement('span');
probe.hidden = true;
probe.style.cssText = 'color:var(--mat-field-border);box-shadow:var(--shadow-overlay)';
dialog().append(probe);
const expected = getComputedStyle(probe);
const focused = input => {
  const css = getComputedStyle(input);
  const resting = getComputedStyle(field('模型名称'));
  return input === document.activeElement && css.borderWidth === '1px' &&
    css.borderColor === expected.color && css.outlineStyle === 'none' &&
    css.backgroundColor === resting.backgroundColor && css.boxShadow === resting.boxShadow;
};
const identifier = field('模型标识符');
identifier.focus();
await wait(() => focused(identifier), '手填框聚焦时保留常态边线和底色');
await pressAria('选择厂商模型');
await wait(() => document.activeElement?.getAttribute('role') === 'combobox', '搜索框取得焦点');
await wait(() => dialog().querySelector('[aria-label="可用模型"] [role=option]'), '按需加载目录');
const search = dialog().querySelector('[role=combobox]');
await wait(() => focused(search), '目录搜索聚焦时保留内阴影且无外光圈');
check(expected.boxShadow !== 'none' &&
  getComputedStyle(search.closest('.ui-picker-panel')).boxShadow === expected.boxShadow,
  '模型目录使用当前主题的浮层阴影');
probe.remove();
""",
        )
        browser.command("Input.insertText", text="MODEL")
        for name, code, expected in (
            ("ArrowDown", 40, "fixture-model"),
            ("ArrowDown", 40, "other-model"),
            ("ArrowUp", 38, "fixture-model"),
        ):
            key(name, code)
            assert (
                browser.evaluate("""document.getElementById(document.activeElement
              .getAttribute('aria-activedescendant'))?.textContent""")
                == expected
            )
        key("Escape", 27)
        _evaluate(
            browser,
            CONTROLS
            + """
check(field('模型标识符').value === 'manual-model', '取消保持标识符');
check(document.activeElement === modelPicker() &&
  document.activeElement.getAttribute('aria-expanded') === 'false', '取消后复焦');
""",
        )
        key("Enter", 13)
        _evaluate(
            browser,
            "await wait(() => document.activeElement?.role === 'combobox', '重开');",
        )
        browser.command("Input.insertText", text="NO-MATCH")
        _evaluate(browser, "await wait(() => text('没有匹配的模型'), '无匹配状态');")
        key("Enter", 13)
        _evaluate(
            browser,
            CONTROLS
            + """
check(field('模型标识符').value === 'manual-model' && document.activeElement?.role === 'combobox',
  '无匹配时回车不提交表单');
change(document.activeElement, 'OTHER');
await wait(() => dialog().querySelectorAll('[role=option]').length === 1, '忽略大小写搜索');
""",
        )
        key("ArrowDown", 40)
        key("Enter", 13)
        _evaluate(
            browser,
            CONTROLS
            + """
check(field('模型标识符').value === 'other-model', '确认候选');
check(modelPicker().textContent === 'other-model' && document.activeElement === modelPicker() &&
  document.activeElement.getAttribute('aria-expanded') === 'false', '确认后复焦');
check(document.documentElement.scrollWidth <= innerWidth, '窄屏无横向溢出');
""",
        )
        assert trace.probes == ["/api/models/catalog"] and trace.writes == 0


def test_model_catalog_retry_and_manual_refresh(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="fixture"\nprotocol="openai"\n'
            'base_url="https://fixture.invalid/v1"\n'
            '[[models]]\nname="test"\nprovider="fixture"\nidentifier="manual"\n',
            encoding="utf-8",
        )
        trace.catalog_error = "合成目录失败"
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await invoke('编辑');
await wait(dialog, '编辑窗口');
change(field('模型标识符'), 'local');
check(dialog().querySelector('[aria-label="读取目录"]'), '编辑时保留手动读取');
""",
        )
        assert not trace.probes
        _evaluate(
            browser,
            CONTROLS
            + """
modelPicker().click();
await wait(() => dialog().querySelector('.ui-picker').innerText.includes('合成目录失败'),
  '首次展开时报告目录错误');
modelPicker().click();
check(field('模型标识符').value === 'local', '获取失败时保留手填值');
""",
        )
        trace.catalog_error = ""
        trace.empty_catalog = True
        _evaluate(
            browser,
            CONTROLS
            + """
modelPicker().click();
await wait(() => dialog().querySelector('.ui-picker').innerText.includes('没有返回可选模型'),
  '失败后再次展开重试，展示空目录');
modelPicker().click();
""",
        )
        trace.empty_catalog = False
        _evaluate(
            browser,
            CONTROLS
            + """
await pressAria('刷新目录');
modelPicker().click();
await wait(() => dialog().querySelectorAll('[role=option]').length === 2, '手动刷新目录');
check(modelPicker().textContent === 'local', '手动刷新未覆盖输入');
dialog().querySelector('[role=option]').click();
await wait(() => field('模型标识符').value === 'fixture-model' &&
  field('模型名称').value === 'test', '显式选择后仅更新标识符');
""",
        )
        assert trace.probes == ["/api/models/catalog"] * 3 and trace.writes == 0


@pytest.mark.parametrize("width", [390, 1280])
def test_model_usage_switch_saves_from_label_and_keyboard(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="fixture-provider"\nprotocol="openai"\n'
            '[[models]]\nname="fixture-row"\nprovider="fixture-provider"\n'
            'identifier="manual-model"\nenabled=false\n',
            encoding="utf-8",
        )
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
const input = await wait(() => document.querySelector(
  '[role=switch][aria-label="启用模型 fixture-row"]'), 'model switch');
check(!input.checked && !input.closest('tbody').innerText.includes('已停用'), '开关独立表示停用');
const schedule = window.setTimeout;
window.receiptTimers = [];
window.setTimeout = (callback, delay, ...args) => {
  if (delay === 8000 - 150) window.receiptTimers.push(callback);
  return schedule(callback, delay, ...args);
};
const track = input.nextElementSibling;
const bounds = track.getBoundingClientRect();
const cell = input.closest('td').getBoundingClientRect();
check(bounds.left >= cell.left && bounds.right <= cell.right, 'switch fits its column');
check(getComputedStyle(track, '::after').borderRadius === '50%', 'round thumb');
if (innerWidth <= 820) {
  const label = [...input.labels].find(node => node.textContent === '使用');
  label.click();
} else input.focus();
""",
        )
        if width == 1280:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=" ",
                    code="Space",
                    windowsVirtualKeyCode=32,
                )
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('[role=switch]:checked:enabled') &&
  text('模型已启用。'), 'model enabled after save and readback');
""",
        )
        assert trace.writes == 1 and rig.service.read_models()[1].models[0].enabled
        _evaluate(
            browser,
            CONTROLS
            + """
await press('撤销模型开关修改');
await wait(() => text('已撤销模型开关修改。'), 'model toggle undo');
""",
        )
        assert trace.writes == 2 and not rig.service.read_models()[1].models[0].enabled
        trace.restart_on_write = width == 390
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(() => window.receiptTimers.length === 2, '撤销回执也有独立计时');
document.querySelector('[role=switch][aria-label="启用模型 fixture-row"]').click();
await wait(() => window.receiptTimers.length === 3 && button('撤销模型开关修改'), '新回执');
const [first, second, latest] = window.receiptTimers;
first(); second();
await sleep(50);
check(button('撤销模型开关修改') && text('模型已启用。'), '旧计时器无法关掉新回执');
latest();
await wait(() => !button('撤销模型开关修改'), '撤销入口到期');
check(innerWidth === 390 ? text('重启后生效。') : !text('模型已启用。'),
  '仅保留重启提示，普通回执随撤销入口到期');
""",
        )
        assert trace.writes == 3 and rig.service.read_models()[1].models[0].enabled


@pytest.mark.parametrize("width", [390, 1280])
def test_models_editor_crud_nested_keys_and_probes(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
const first = await wait(() => button('添加厂商'), '空目录');
check([...document.querySelectorAll('button')].filter(node =>
  node.ariaLabel === '添加厂商').length === 1 &&
  !text('先添加厂商') && !button('添加模型'), '空目录只出现一个添加入口');
check(first.getBoundingClientRect().height < 56, '窄屏添加操作保持单行');
first.click();
await wait(dialog, '厂商草稿');
check(document.documentElement.scrollWidth <= innerWidth, '窄屏横向溢出');
change(field('厂商名称'), '合成厂商');
change(field('请求地址'), 'https://fixture.invalid/v1');
await press('新增 API 密钥');
await wait(() => document.querySelectorAll('dialog[open]').length === 2, '内嵌编辑框');
check([...field('类型').options].map(row => row.value).join() === 'api_key', '只允许 API 密钥');
change(field('名称'), '取消的草稿');
dialog().querySelector('button[type=button]').click();
await wait(() => document.querySelectorAll('dialog[open]').length === 1, '取消内嵌编辑');
check(field('厂商名称').value === '合成厂商' && !field('密钥来源').value, '取消不能改外层草稿');
await press('新增 API 密钥');
await wait(() => document.querySelectorAll('dialog[open]').length === 2, '重新打开密钥编辑');
check(!field('名称').value && !field('当前网页登录密码').value, '重开无旧草稿');
""",
        )
        enter_synthetic_key(browser, "合成密钥名称")
        _evaluate(
            browser,
            CONTROLS
            + """
await press('保存密钥');
await wait(() => document.querySelectorAll('dialog[open]').length === 1, '密钥成功后回到原窗口');
check(field('厂商名称').value === '合成厂商' &&
  field('请求地址').value === 'https://fixture.invalid/v1', '保留外层草稿');
check(field('密钥来源').selectedOptions[0].text === '合成密钥名称', '成功后选中该密钥');
check(text('取消厂商编辑不会删除密钥'), '密钥保存回执');
check(!dialog().innerText.includes('API key 已配置'), '密钥状态不重复');
await press('取消'); await wait(() => !dialog(), '取消厂商草稿');
await press('添加厂商'); await wait(dialog, '重开空白草稿');
check(!field('厂商名称').value && !field('密钥来源').value, '没有沿用已取消的引用');
const existing = [...field('密钥来源').options].find(option => option.text === '合成密钥名称');
check(!!existing, '取消后已创建的密钥仍然可选');
change(field('密钥来源'), existing.value);
change(field('厂商名称'), '合成厂商');
change(field('请求地址'), 'https://fixture.invalid/v1');
const connection = field('超时（秒）').closest('details');
check(!connection.open, '默认收起超时与重试');
connection.querySelector('summary').click();
change(field('超时（秒）'), '42');
change(field('首包超时'), '8');
change(field('失败重试次数'), '1');
connection.querySelector('summary').click();
await press('保存厂商');
await wait(() => !dialog() && text('厂商已添加。'), '厂商读回');
await selectProvider('合成厂商');
await pressAria('测试地址');
await wait(() => /地址可达\\s*合成厂商\\s+[0-9]+ ms/.test(document.body.innerText),
  '厂商网络回执');
check(text('HTTP 401') && text('未验证密钥或推理能力'), '可达不等于可调用');
await press('添加模型');
await wait(dialog, '模型草稿');
check(!field('上下文总窗口') && button('高级').ariaPressed === 'false',
  '可直接选择目录，无需打开高级设置');
(await wait(modelPicker, '自动读取厂商目录')).click();
const search = await wait(() => dialog().querySelector('[role=combobox]'), '目录弹层');
change(search, 'FIXTURE');
const catalog = await wait(() => dialog().querySelector('[role=option]'), '只显示匹配目录');
check(dialog().querySelectorAll('[role=option]').length === 1, '过滤目录');
catalog.click();
await wait(() => field('模型名称').value === '[合成厂商]' + field('模型标识符').value,
  '自动填入带厂商前缀的模型名称');
check(Math.abs(button('保存模型').getBoundingClientRect().height -
  button('取消').getBoundingClientRect().height) <= 2,
  '保存按钮保持单行横向排版');
await press('保存模型');
await wait(() => !dialog() && text('模型已添加。'), '模型读回');
await checkStaticModel('[合成厂商]');
""",
        )
        assert not trace.steps
        trace.hold_probe = "tools"
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await startProbe();
await checkProbe(true);
""",
        )
        assert trace.probing.wait(5)
        assert trace.steps == ["text", "tools"]
        _evaluate(browser, PROBE_CONTROLS + "await checkProbe(true);")
        trace.release_probe.set()
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await wait(() => text('模型测试 1/2 通过'), '模型探测摘要');
await checkProbe(false);
await pressAria('查看详情');
await wait(() => text('合成测速回复') && text('合成工具失败'), '模型探测结果');
check(dialog().innerText.includes('合成发送内容') && dialog().innerText.includes('fixture_tool'),
  '输入详情');
const labels = [...dialog().querySelectorAll('dt')].map(node => node.innerText);
check(labels.includes('发送内容') && labels.includes('预定输入（未确认发出）') &&
  dialog().innerText.includes('失败'), '区分已发和未确认发出的能力');
await press('关闭详情');
await wait(() => !dialog(), '关闭详情后返回模型列表');
""",
        )
        assert trace.steps == ["text", "tools"]
        trace.probe_passes = True
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await invoke('测试');
await wait(() => text('模型测试通过'), '再次点击从头测试');
await checkProbe(false);
await invoke('编辑');
await wait(dialog, '重开模型');
change(field('模型名称'), '改名后的模型');
await press('保存模型');
await wait(() => !dialog() && text('改名后的模型') && text('模型已保存。'), '改名后读回');
const status = document.querySelector('[aria-label="模型配置"] [role=status]');
check(/模型已保存。(已即时生效|重启后生效)。/.test(status.innerText) &&
  !document.querySelector('.toast-host').innerText.includes('模型已保存。'), '保存只在状态位宣告');
await invoke('删除');
await wait(dialog, '未绑定模型的删除确认');
check(dialog().innerText.includes('改名后的模型') && !dialog().innerText.includes('未绑定任何器官'),
  '无绑定时只确认删除目标');
await press('否');
check(text('改名后的模型'), '取消保留原模型');
await invoke('删除');
await press('是');
await wait(() => text('模型已删除。'), '删除读回');
await pressAria('编辑厂商');
await wait(dialog, '重开厂商');
check(field('超时（秒）').value === '42' && field('首包超时').value === '8' &&
  field('失败重试次数').value === '1', '折叠后保存并读回超时与重试');
await press('删除厂商');
await press('否');
await press('删除厂商');
await press('是');
await wait(() => !dialog() && text('厂商已删除。'), '厂商删除读回');
""",
        )
        assert trace.writes == 5
        assert trace.probes == [
            "/api/models/provider-test",
            "/api/models/catalog",
            "/api/models/test",
            "/api/models/test",
            "/api/models/test",
            "/api/models/test",
        ]
        assert trace.steps == ["text", "tools"] * 2
        assert trace.transport == [("HEAD", "/v1"), ("GET", "/v1/models")]
        assert not rig.service.read_models()[1].providers
        entries = rig.service.view_keys()["entries"]
        assert [(item["name"], item["kind"]) for item in entries] == [("合成密钥名称", "api_key")]


@pytest.mark.parametrize("width", [375, 1280])
def test_models_save_failure_and_readback_retry_never_repeat_write(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        trace.write_status = 500
        _evaluate(
            browser,
            CONTROLS
            + """
await press('添加厂商');
change(field('厂商名称'), '只保存一次');
await press('保存厂商');
await wait(() => dialog()?.innerText.includes('合成写入失败'), '失败留在草稿中');
check(!text('厂商已添加。') && field('厂商名称').value === '只保存一次', '失败不丢草稿或显示成功');
""",
        )
        assert trace.writes == 1 and not rig.paths.models_config_file.exists()
        trace.write_status = 200
        trace.fail_readback = True
        _evaluate(
            browser,
            CONTROLS
            + """
await press('保存厂商');
await wait(() => dialog()?.innerText.includes('写入已收到回执'), '写回执与读取错误分开');
check(dialog().querySelector('[type=submit]').disabled, '不能重复写入');
const error = dialog().querySelector('[role=alert]').getBoundingClientRect();
const retry = button('重新读取配置').getBoundingClientRect();
check(error.width > 96 && error.right <= retry.left && retry.right <= innerWidth &&
  retry.height < 56 && dialog().scrollWidth <= dialog().clientWidth, '重读按钮与错误并排可读');
""",
        )
        assert trace.writes == 2 and rig.service.read_models()[1].providers[0].name == "只保存一次"
        trace.read_status = 200
        _evaluate(
            browser,
            CONTROLS
            + """
(await wait(() => [...dialog().querySelectorAll('button')]
  .find(node => node.ariaLabel === '重新读取配置'), '重读按钮')).click();
await wait(() => !dialog() && text('配置已保存并重新读取。'), '只重读，不重写');
""",
        )
        assert trace.writes == 2


@pytest.mark.parametrize("width", [375, 1280])
def test_model_editor_selected_provider_and_generation_draft(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="North"\nprotocol="openai"\n'
            '[[providers]]\nname="South"\nprotocol="openai_responses"\n'
            'base_url="https://fixture.invalid/v1"\n',
            encoding="utf-8",
        )
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await selectProvider('South');
await press('添加模型');
await wait(dialog, '新增模型');
check(field('模型厂商').value === 'South', '按选中厂商添加');
const picker = await wait(modelPicker, '所选厂商目录');
const box = control => control.getBoundingClientRect();
const centerY = control => box(control).top + box(control).height / 2;
for (const label of ['启用视觉', '启用联网搜索', '自定义模型温度', '自定义输出上限']) {
  const input = field(label);
  check(Math.abs(centerY(input.labels[0]) - centerY(input.closest('label'))) < 1,
    label + ' 和开关垂直居中');
}
const name = field('模型名称'), provider = field('模型厂商');
if (innerWidth > 820) {
  check(box(name).top === box(provider).top && box(name).width >= 250 &&
    box(provider.labels[0]).left - box(name).right >= 16, '名称和厂商同排且列间留白');
  check(box(field('模型标识符')).top === box(picker).top &&
    box(picker).right < box(field('模型标识符')).left, '左侧选择和右侧手填同排');
  const tiles = [...dialog().querySelectorAll('[data-variant=option]')].map(box);
  check(tiles.length === 5 && tiles[0].top === tiles[1].top && tiles[1].top === tiles[2].top &&
    tiles[3].top === tiles[4].top && tiles[3].top > tiles[2].bottom, '三张能力卡和两张生成参数卡');
} else {
  check(box(name).top >= box(name.labels[0]).bottom &&
    box(provider.labels[0]).top >= box(name).bottom, '窄屏名称和厂商各占整行');
  check(box(picker).bottom < box(field('模型标识符')).top, '窄屏先选择再手填');
}
const advanced = button('高级');
const close = dialog().querySelector('[aria-label="关闭编辑"]');
const refresh = await wait(() => dialog().querySelector('[aria-label="刷新目录"]:enabled'),
  '首次目录读取完成');
await document.fonts.ready;
for (const control of [advanced, close, refresh, button('取消'), button('保存模型')]) {
  const {offsetWidth: w, offsetHeight: h} = control;
  check(h >= (innerWidth <= 820 ? 44 : 36) && w >= h && (2 * w) % h === 0 &&
    control.scrollWidth <= control.clientWidth + 1,
    (control.ariaLabel || control.innerText) + ' 按钮按半高步进且内容完整 ' + w + '×' + h);
  if (control === button('取消')) {
    check(control.dataset.decision === 'cancel' && control.innerText.trim() === '取消' &&
      control.dataset.tooltip === '取消' && !control.querySelector('svg'), '取消显示文字');
    continue;
  }
  check(w === h && control.ariaLabel && control.dataset.tooltip && !control.innerText.trim() &&
    control.querySelector('svg.ui-icon'), '图标按钮为正方形且保留名称和悬停提示');
}
check(Math.abs(picker.offsetWidth - picker.parentElement.clientWidth) <= 1, '选择器保持整宽');
check(box(advanced).right <= box(close).left && box(close).bottom < box(name).top,
  '高级切换和关闭固定在顶部');
check(box(button('取消')).right < box(button('保存模型')).left, '先取消后保存');
check(box(refresh).bottom <= box(picker).top && box(refresh).left > box(picker).left,
  '目录刷新位于选择器右上方');
const extra = dialog().querySelector('[aria-label="编辑额外参数"]');
const parameterStatus = extra.previousElementSibling;
check(extra.offsetWidth === extra.offsetHeight && extra.offsetWidth > 0 &&
  !extra.innerText.trim() &&
  parameterStatus?.innerText === '未配置额外参数' && extra.dataset.tooltip === '编辑额外参数',
  '额外参数入口为方形，参数状态独立显示');
check(Math.abs(box(extra).right - box(extra.parentElement).right) <= 1 &&
  Math.abs(centerY(extra) - centerY(parameterStatus)) <= 1 &&
  box(parameterStatus).right < box(extra).left, '参数状态与编辑操作居中，编辑操作靠右');
change(field('模型标识符'), 'custom');
check(picker.textContent === 'custom', '选择器随手填标识符更新');
check(advanced.ariaPressed === 'false' && !field('上下文总窗口') && !field('模型温度'),
  '高级设置默认收起，温度沿用默认');
check(field('启用思考').disabled, '未知型号先声明思考能力');
await press('添加时段');
await wait(() => dialog().innerText.includes('结束时刻起恢复默认价或接续下一时段。'), '分时价格');
check(dialog().innerText.includes('每天，服务器时间') && !dialog().innerText.includes('每天重复'),
  '保留分时边界，周期只说一次');
await pressAria('删除时段 1');
advanced.click();
await wait(() => field('发送温度参数'), '展开高级设置');
check(!dialog().innerText.includes('按流式响应接收'), '流式开关无重复解释');
check(field('发送温度参数').checked && !field('强制流式输出').checked, '兼容默认传输设置');
field('发送温度参数').click();
field('强制流式输出').click();
field('高').click();
change(field('上下文总窗口'), '4096');
advanced.click();
await wait(() => advanced.ariaPressed === 'false', '收起高级设置');
check(!field('发送温度参数') && !field('强制流式输出'), '高级设置折叠');
field('启用思考').click();
await wait(() => field('思考等级').value === 'high', '启用已声明的高等级');
field('启用思考').click();
await wait(() => field('思考等级').value === '', '未验证的型号关闭时恢复默认');
field('启用思考').click();
field('自定义模型温度').click();
field('自定义输出上限').click();
field('启用视觉').click();
field('启用联网搜索').click();
change(field('输出上限'), '543');
change(field('模型温度'), '0');
const slider = dialog().querySelector('[aria-label="模型温度滑块"]');
await wait(() => slider.value === '0', '精确输入更新滑块');
slider.focus();
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="ArrowRight",
                code="ArrowRight",
                windowsVirtualKeyCode=39,
            )
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(() => field('模型温度').value === '0.1', '键盘调整同步精确输入');
change(field('模型温度'), '2.375');
field('自定义模型温度').click();
field('自定义模型温度').click();
change(field('模型类型'), 'embedding');
change(field('模型类型'), 'llm');
check(field('模型温度').value === '2.375' && field('输出上限').value === '543', '保留精确值');
const body = dialog().querySelector('.ui-dialog-body');
check(body.scrollWidth <= body.clientWidth + 1, '编辑器没有横向溢出');
await press('保存模型');
await wait(() => !dialog() && text('模型已添加。'), '读回所选厂商的模型');
await invoke('编辑');
await press('高级');
check(field('上下文总窗口').value === '4096' && field('模型温度').value === '2.375' &&
  !field('发送温度参数').checked && field('强制流式输出').checked, '重新打开保留参数');
check(field('启用思考').checked && field('思考等级').value === 'high', '重新打开保留思考等级');
""",
        )
        [saved] = rig.service.read_models()[1].models
        assert (saved.provider, saved.name) == ("South", "[South]custom")
        assert (saved.temperature, saved.max_tokens, saved.context_window_tokens) == (
            2.375,
            543,
            4096,
        )
        assert saved.vision and saved.web_search
        assert saved.send_temperature is False and saved.force_stream is True
        assert saved.extra_params["reasoning_effort"] == "high"
        assert trace.writes == 1 and trace.probes == ["/api/models/catalog"]


@pytest.mark.parametrize("width", [390, 1280])
def test_extra_params_visual_json_transaction(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await press('添加厂商'); await wait(dialog, '厂商');
change(field('厂商名称'), '参数夹具'); await press('保存厂商');
await wait(() => !dialog() && text('厂商已添加。'), '厂商读回');
await press('添加模型'); await wait(dialog, '模型草稿');
change(field('模型名称'), '参数模型'); change(field('模型标识符'), 'fixture-model');
await press('保存模型'); await wait(() => !dialog() && text('模型已添加。'), '保存初始模型');
await invoke('编辑');
await pressAria('编辑额外参数');
await wait(() => dialog()?.querySelector('h2')?.textContent === '编辑额外参数', '参数弹框');
const json = () => dialog().querySelector('textarea');
const preview = () => dialog().querySelector('[aria-label="额外参数预览"] pre');
await press('JSON 编辑'); change(json(), '{"ignored":1}');
await wait(() => JSON.parse(preview().textContent).ignored === 1, 'JSON 实时预览');
const editBox = json().getBoundingClientRect();
const previewBox = preview().getBoundingClientRect();
check(innerWidth < 821 ? previewBox.top >= editBox.bottom : previewBox.left >= editBox.right,
  '宽屏并排预览，窄屏上下排列');
await press('取消参数修改'); await pressAria('编辑额外参数');
await press('JSON 编辑'); check(json().value === '{}', '取消不应用');
change(json(), '{invalid');
await wait(() => dialog().querySelector('[role=alert]'), '非法 JSON');
check(!preview(), '语法错误时不展示过期解析结果');
check(!button('应用额外参数'), '非法内容不许应用');
const visual = [...dialog().querySelectorAll('button')].find(node =>
    node.textContent === '可视化编辑');
check(visual?.disabled && visual.getAttribute('aria-pressed') === 'false' &&
    !visual.classList.contains('ui-btn-primary'), '非法 JSON 时禁用可视化编辑');
check(button('JSON 编辑').getAttribute('aria-pressed') === 'true' &&
    button('JSON 编辑').classList.contains('ui-btn-primary'), 'JSON 编辑保持选中');
visual.click();
check(json()?.value === '{invalid', '非法 JSON 不许切走');
document.querySelector('.ui-form-dialog form').requestSubmit();
check(dialog().querySelector('h2').textContent === '编辑额外参数', '不提交未应用的参数');
change(json(), '{"nested":{"items":["a",true,null]},"temperature":0.25}');
await press('可视化编辑');
const items = document.querySelector('[data-parameter="items"]');
const rows = items.querySelector('[aria-label="数组参数"]');
const name = items.querySelector('[aria-label="参数名"]');
name.focus(); change(name, 'renamed'); name.blur();
await wait(() => document.querySelector('[data-parameter="renamed"]'), '嵌套键重命名');
const editedSelector = '[data-parameter="renamed"] [aria-label="数组参数"]';
const edited = () => document.querySelector(editedSelector);
check(!rows.isConnected, '更新了嵌套键');
const first = edited().querySelector('[aria-label="参数类型"]');
change(first, 'number');
change(edited().querySelector('input[aria-label="参数值"]'), '7');
edited().querySelector('[aria-label="删除第 2 项"]').click();
await wait(() => edited().querySelectorAll(':scope > [role=group]').length === 2, '删除数组项');
[...edited().querySelectorAll('button')].find(node => node.ariaLabel === '添加项').click();
await wait(() => edited().querySelectorAll(':scope > [role=group]').length === 3, '添加数组项');
const values = edited().querySelectorAll('[aria-label="参数值"]');
change(values[values.length - 1], 'new');
await wait(() => JSON.parse(preview().textContent).nested.renamed[2] === 'new',
  '可视化编辑实时更新预览');
await press('JSON 编辑');
const value = JSON.parse(json().value);
check(JSON.stringify(value.nested.renamed) === '[7,null,"new"]',
  `可视化改动进入 JSON: ${JSON.stringify(value)}`);
change(json(), '{"nested":{"constructor":1}}');
await wait(() => dialog().querySelector('[role=alert]')?.textContent.includes('保留字段名'),
  '嵌套保留键错误');
check(!button('应用额外参数'), '嵌套保留键禁止应用');
change(json(), JSON.stringify(value));
await wait(() => button('应用额外参数'), '有效 JSON 可以应用');
await press('应用额外参数'); await wait(() => !json(), '参数已应用');
""",
        )
        assert trace.writes == 2 and rig.service.read_models()[1].models[0].extra_params == {}
        _evaluate(
            browser,
            CONTROLS
            + """
await press('保存模型');
await wait(() => dialog()?.querySelector('[role=alert]')?.textContent.includes('TOML'),
  '含 null 的配置被后端拒绝');
check(dialog().classList.contains('ui-form-dialog') &&
  dialog().querySelector('[role=alert]'), '失败后保留原草稿');
""",
        )
        assert trace.writes == 3 and rig.service.read_models()[1].models[0].extra_params == {}
        _evaluate(
            browser,
            CONTROLS
            + """
await pressAria('编辑额外参数'); await press('JSON 编辑');
const json = dialog().querySelector('textarea');
const correction = JSON.parse(json.value);
check(correction.nested.renamed[1] === null, '重新打开保留失败的 null');
correction.nested.renamed[1] = false;
change(json, JSON.stringify(correction)); await press('应用额外参数');
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), '修正后模型读回');
await invoke('编辑'); await pressAria('编辑额外参数'); await press('JSON 编辑');
const saved = JSON.parse(dialog().querySelector('textarea').value);
check(JSON.stringify(saved.nested.renamed) === '[7,false,"new"]' && !('ignored' in saved),
  '重读后内容有效且没有取消草稿');
""",
        )
        assert trace.writes == 4


def test_probe_cards_expire_close_individually_and_suppress_duplicate_requests(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, _rig, trace),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        trace.probe_passes = True
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await press('添加厂商'); await wait(dialog, '厂商');
change(field('厂商名称'), '测速厂商'); change(field('请求地址'), 'https://fixture.invalid/v1');
await press('保存厂商'); await wait(() => !dialog(), '厂商读回');
await press('添加模型'); await wait(dialog, '模型');
change(field('模型名称'), '测速模型'); change(field('模型标识符'), 'fixture-model');
await press('保存模型'); await wait(() => !dialog(), '模型读回');
await selectProvider('测速厂商');
await pressAria('测试地址');
window.successfulProviderProbe = await wait(() => [
  ...document.querySelectorAll('[aria-label="测试结果"] [role=status]')
].find(node => /地址可达\\s*测速厂商\\s+[0-9]+ ms/.test(node.textContent)), '厂商成功结果');
await startProbe();
const success = await wait(() => [
  ...document.querySelectorAll('[aria-label="测试结果"] [role=status]')]
  .find(node => node.textContent.includes('模型测试通过')), '模型成功结果');
check(success.style.getPropertyValue('--notice-duration') === '5000ms'
  && success.querySelector('.notice-progress'), '模型成功卡五秒与进度条');
window.successfulModelProbe = success;
await checkProbe(false);
check(!/未发 0|失败 0|待测 0/.test(success.innerText), '通过通知不展示零项');
success.querySelector('button[aria-label="查看详情"]').click();
const detail = await wait(dialog, '成功详情');
check(['文本', '工具调用'].every(label => detail.innerText.includes(label)) &&
  detail.innerText.match(/合成发送内容/g)?.length === 2 &&
  detail.innerText.match(/合成测速回复/g)?.length === 2, '两项发送内容和回复');
await press('关闭详情');
await wait(() => !dialog(), '返回模型列表');
check(document.querySelectorAll('.toast-host .notice-card').length === 2,
  '模型保存回执不占用厂商与模型通知名额');
""",
        )
        trace.hold_probe = "text"
        trace.probe_failure = "第一条合成错误"
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
const probe = await wait(() => action('测试'), '模型测试按钮');
probe.click(); probe.click();
await checkProbe(true);
await sleep(3200);
check(!document.querySelector('.toast-host #console-wait-status:not([hidden])'),
  '普通测试等待不会占用通知位置');
await checkProbe(true);
""",
        )
        assert trace.probing.wait(5)
        assert trace.probes.count("/api/models/test") == 3
        trace.release_probe.set()
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await wait(() => text('第一条合成错误'), '第一张错误卡');
await checkProbe(false);
""",
        )
        trace.probe_failure = "第二条合成错误"
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await invoke('测试');
await wait(() => text('第二条合成错误'), '第二张错误立即显示');
await checkProbe(false);
const group = '[aria-label="测试结果"]';
const errors = [...document.querySelectorAll('[data-corner="bottom"] ' + group + ' [role=alert]')];
check(errors.length === 2, '两张失败回执都在右下角');
check(document.querySelectorAll('[data-corner="top"] ' + group + ' [role=status]').length === 2,
  '两张成功回执仍在右上角');
await wait(() => !window.successfulModelProbe.isConnected, '模型成功卡自动过期');
check(errors.every(card => card.style.getPropertyValue('--notice-duration') === '8000ms'
  && card.querySelector('.notice-progress')), '模型失败卡八秒与进度条');
errors[0].querySelector('button[aria-label="关闭提示"]').click();
await wait(() => !text('第一条合成错误'), '仅关闭第一张');
check(text('第二条合成错误'), '第二张错误仍在');
errors[1].querySelector('button[aria-label="关闭提示"]').click();
await wait(() => !window.successfulProviderProbe.isConnected, '厂商成功卡自动过期');
await wait(() => !document.querySelector('[aria-label="测试结果"]'), '全部手动关闭');
""",
        )
        assert trace.probes.count("/api/models/test") == 4
        assert trace.steps == ["text", "tools", "text", "text"]


@pytest.mark.parametrize("width", [320, 375, 627, 1280])
def test_model_header_readback_does_not_move_directory(
    tmp_path: Path,
    production_console: Path,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=production_console) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="North"\nprotocol="openai"\n'
            '[[models]]\nname="First"\nprovider="North"\nidentifier="first"\n',
            encoding="utf-8",
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
const toggle = await wait(() =>
  document.querySelector('[aria-label="启用模型 First"]'), '模型开关');
const title = await wait(() => heading('模型库') && !heading('模型库').closest('[inert]') &&
  heading('模型库'), '模型库就绪');
await document.fonts.ready;
const search = document.querySelector('input[type=search]');
const start = search.getBoundingClientRect().top;
const slot = title.closest('header').querySelector('[aria-label="模型配置"]');
check(slot?.dataset.phase === 'idle', '页头保留状态区域');
const positions = [];
function sample() {
  positions.push(search.getBoundingClientRect().top);
  frame = requestAnimationFrame(sample);
}
let frame = requestAnimationFrame(sample);
const original = window.fetch;
let wrote = false;
let reads = 0;
let resume;
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/models' && options?.method === 'PUT') wrote = true;
  else if (path === '/api/models' && wrote) {
    if (++reads === 1) return Response.json({detail:'重读失败'}, {status:503});
    await new Promise(resolve => { resume = resolve; });
  }
  return original(input, options);
};
toggle.click();
const retry = await wait(() => button('重新读取模型配置'), '保存后重读失败');
const alert = slot.querySelector('[role=alert]');
check(alert.innerText.includes('不要重复提交') && alert.clientHeight > 0 &&
  alert.scrollHeight <= alert.clientHeight + 1 && alert.scrollWidth <= alert.clientWidth + 1,
  '长回执完整显示');
const label = title.getBoundingClientRect();
const message = alert.getBoundingClientRect();
const actionBox = retry.getBoundingClientRect();
check(message.right <= actionBox.left && actionBox.right <= innerWidth &&
  actionBox.bottom < start && actionBox.width > 0, '重试与错误不重叠');
if (innerWidth >= 627) check(label.right <= message.left && message.top < label.bottom &&
  message.bottom > label.top, '可用空间足够时反馈紧邻标题');
retry.focus();
retry.click();
await wait(() => resume && retry.ariaBusy === 'true', '重新读取中');
check(document.activeElement === retry, '保留重试焦点');
resume();
await wait(() => slot.dataset.phase === 'success' && !button('重新读取模型配置'), '已恢复');
cancelAnimationFrame(frame);
positions.push(search.getBoundingClientRect().top);
check(positions.every(top => top === start), '刷新期间目录位置不变');
""",
        )
        assert trace.writes == 1


@pytest.mark.parametrize("width", [390, 1280, 1600])
def test_models_search_and_provider_counts(
    tmp_path: Path,
    production_console: Path,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=production_console) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            """[[providers]]
name = "North"
protocol = "openai"
[[providers]]
name = "South"
protocol = "openai"
base_url = "https://fixture.invalid/long-unbroken-address-0123456789abcdefghijklmnopqrstuvwxyz"
[[models]]
name = "First"
provider = "North"
identifier = "unique-id-with-long-unbroken-0123456789abcdefghijklmnopqrstuvwxyz0123456789"
[[models]]
name = "Second"
provider = "South"
identifier = "other-id"
""",
            encoding="utf-8",
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
const directory = await wait(() => document.querySelector(
  '[aria-label="模型厂商"][role=group] button[aria-pressed=true]')?.closest('[role=group]'),
  '已加载的厂商目录');
const counts = () => [...directory.querySelectorAll('button')]
  .map(node =>
    [node.firstElementChild.firstChild.textContent, node.lastElementChild.textContent].join(':'))
  .join(';');
const search = document.querySelector('input[type=search]');
const empty = () => document.querySelector('.ui-directory-editor .ui-empty[data-compact]');
check(counts() === '全部:2;North:1;South:1', '初始目录计数');
for (const label of ['添加厂商', '添加模型']) {
  const add = await wait(() => button(label), label);
  check(add.getBoundingClientRect().height < 56, label + ' 保持单行');
}
const table = document.querySelector('table[aria-label="模型列表"]');
check(table.querySelectorAll('[role=switch]').length === 2, '每条记录只有一份控件');
await checkStaticModel('First');
await document.fonts.ready;
check(table.parentElement.scrollWidth <= table.parentElement.clientWidth &&
  table.getBoundingClientRect().right <= innerWidth, '长标识符留在列表区域');
const badges = [...table.querySelectorAll('tbody .ui-badge')];
check(badges.some(node => node.textContent === '语言模型') &&
  badges.some(node => node.textContent === '未开启'), '模型类型和视觉状态齐全');
for (const badge of badges) {
  const textRange = document.createRange();
  textRange.selectNodeContents(badge);
  const lines = textRange.getClientRects();
  const box = badge.getBoundingClientRect();
  check(lines.length === 1 && lines[0].left >= box.left && lines[0].right <= box.right,
    '短标签完整单行显示 ' + badge.textContent);
}
const css = getComputedStyle(table);
const sample = document.createElement('span');
sample.style.borderRadius = 'var(--mat-card-radius)';
sample.style.backgroundColor = 'var(--surface-summary)';
sample.style.color = 'var(--mat-card-bg)';
sample.style.borderColor = 'var(--shell-stitch)';
table.parentElement.append(sample);
const {borderTopLeftRadius: radius, backgroundColor, color, borderColor} = getComputedStyle(sample);
sample.remove();
const rounded = node => ['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight']
  .every(side => getComputedStyle(node)['border' + side + 'Radius'] === radius);
check(parseFloat(radius) > 0, '卡片圆角有效');
if (innerWidth <= 390) check(css.display === 'grid', '窄屏切换卡片');
if (innerWidth >= 1600) check(css.display === 'table', '宽屏保留表格');
if (css.display === 'grid') {
  check([...table.tBodies].every(rounded) && css.overflow === 'visible', '卡片各自保留圆角');
} else {
  check(rounded(table) && css.overflow === 'hidden' && css.borderCollapse === 'separate',
    '表格四角按卡片圆角裁切');
}
const summary = () => document.querySelector('[role=group][aria-label="当前厂商"]');
const directoryTop = () => directory.querySelector('button').getBoundingClientRect().top;
const originalTop = directoryTop();
const glyph = node => node.querySelector('svg path')?.getAttribute('d');
const icons = [glyph(action('测试')), glyph(action('编辑'))];
check(!summary(), '全部厂商不显示操作栏');
await selectProvider('South');
check(counts() === '全部:2;North:1;South:1', '选择单个厂商不改变全部计数');
const sidebar = directory.closest('.ui-editor-sidebar');
check(directoryTop() === originalTop &&
  sidebar.querySelectorAll('button:not([aria-pressed])').length === 1 &&
  sidebar.contains(button('添加厂商')), '选择后目录不下移，侧栏只保留添加厂商');
const panel = summary();
check(panel?.querySelector('h2')?.innerText === 'South' &&
  panel.innerText.includes('https://fixture.invalid/long-unbroken-address-0123456789abcdefghijklmnopqrstuvwxyz'),
  '显示当前厂商名称和地址');
const providerTitleStyle = getComputedStyle(panel.querySelector('h2'));
const address = getComputedStyle(panel.querySelector('.ui-text'));
const bodySize = parseFloat(getComputedStyle(document.body).fontSize);
check(getComputedStyle(panel).backgroundColor === backgroundColor &&
  getComputedStyle(panel).borderColor === borderColor &&
  getComputedStyle(sidebar).backgroundColor === color,
  '厂商操作栏使用摘要底色与加深边框，目录保留卡片底色');
check(parseFloat(providerTitleStyle.fontSize) > bodySize &&
  Number(providerTitleStyle.fontWeight) >= 700,
  '厂商名称大于正文且加粗');
check(parseFloat(address.fontSize) < bodySize &&
  address.color === getComputedStyle(directory.querySelector('[aria-pressed=true] small')).color,
  '厂商地址小于正文且与目录地址同色');
const box = panel.getBoundingClientRect();
const results = document.querySelector('table[aria-label="模型列表"]');
check(box.top >= search.closest('[role=search]').getBoundingClientRect().bottom &&
  box.bottom <= results.getBoundingClientRect().top &&
  panel.scrollWidth <= panel.clientWidth && document.documentElement.scrollWidth <= innerWidth &&
  box.right <= innerWidth, '操作栏位于搜索和模型列表之间，长地址不溢出');
const probe = button('测试地址');
const edit = button('编辑厂商');
for (const [index, control] of [probe, edit].entries()) {
  const rect = control.getBoundingClientRect();
  check(panel.contains(control) && !control.innerText && control.dataset.tooltip &&
    !control.hasAttribute('title') && icons[index] &&
    glyph(control) === icons[index] && control.contains(document.elementFromPoint(
      rect.left + rect.width / 2, rect.top + rect.height / 2)), '厂商图标和提示可用');
}
const editBox = edit.getBoundingClientRect();
check(probe.offsetTop === edit.offsetTop && probe.getBoundingClientRect().right <= editBox.left &&
  editBox.right > box.left + box.width / 2,
  '测试和编辑在操作栏右侧并排');
change(search, 'UNIQUE-ID');
await wait(() => counts() === '全部:1;North:1;South:0', '唯一标识匹配，不隐藏零结果厂商');
check(empty()?.checkVisibility() && empty().textContent === '没有匹配的模型。', '选中厂商为空');
check(summary()?.contains(probe) && summary().contains(edit), '零结果保留厂商操作');
check(!text('找到 0 个结果'), '选中厂商为空时不重复计数');
await selectProvider('North');
check(directoryTop() === originalTop && summary()?.querySelector('h2')?.innerText === 'North' &&
  !summary().innerText.includes('fixture.invalid'), '切换厂商更新名称并移除旧地址');
await wait(() => [...document.querySelectorAll('table[aria-label="模型列表"] tbody tr')]
  .some(node => node.checkVisibility() && node.innerText.includes('First')), '按厂商显示匹配项');
const result = document.querySelector('[role=status][data-directory-result]');
check(result?.textContent === '找到 1 个结果', '读屏保留实际匹配数');
check((getComputedStyle(result).clipPath === 'none') ===
  (getComputedStyle(directory).flexDirection === 'row'), '窄屏横排目录时显示匹配数');
change(search, 'no-such-model');
await wait(() => counts() === '全部:0;North:0;South:0', '无匹配仍保留所有厂商');
check(empty()?.checkVisibility() && empty().textContent === '没有匹配的模型。', '零结果提示可见');
check(!text('找到 0 个结果'), '空搜索不重复计数');
await selectProvider('全部');
check(directoryTop() === originalTop && !summary() && !button('测试地址') && !button('编辑厂商'),
  '返回全部时收起厂商栏，目录位置不变');
""",
        )
        if width == 1280:
            _check_provider_tooltips(browser)
        assert trace.writes == 0 and trace.probes == []


def _check_provider_tooltips(browser: Browser) -> None:
    points = _evaluate(
        browser,
        CONTROLS
        + """
await selectProvider('South');
const address = document.querySelector('[aria-label=模型厂商] [aria-pressed=true] small');
check(address.closest('[data-tooltip]').dataset.tooltip === address.textContent &&
  !address.closest('[title]'),
  '目录地址保留全文且不触发系统提示');
address.addEventListener('pointerenter', () => performance.mark('address-enter'));
return [address, button('测试地址')].map(node => {
  const rect = node.getBoundingClientRect();
  return {x:rect.x + rect.width / 2, y:rect.y + rect.height / 2};
});
""",
    )
    assert isinstance(points, list)
    address, probe = points
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **address)
    _evaluate(browser, "await sleep(200);")
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **address)
    _evaluate(
        browser,
        CONTROLS
        + """
const address = document.querySelector('[aria-label=模型厂商] [aria-pressed=true] small');
const tip = await wait(() => document.querySelector('[role=tooltip]:popover-open'), '目录地址提示');
const elapsed = performance.now() - performance.getEntriesByName('address-enter').at(-1).startTime;
check(elapsed >= 599 && elapsed < 1200, '重新悬停地址 0.6 秒后显示，实测 ' + elapsed + ' ms');
check(tip.textContent.includes(address.textContent) && tip.scrollWidth <= tip.clientWidth &&
  getComputedStyle(tip).pointerEvents === 'none', '地址完整换行且不拦截鼠标');
""",
    )
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **probe)
    _evaluate(
        browser,
        CONTROLS
        + """
const tips = () => [...document.querySelectorAll('[role=tooltip]:popover-open')];
const expected = button('测试地址').dataset.tooltip;
await wait(() => tips().length === 1 && tips()[0].textContent.includes(expected),
  '仅有地址测试提示');
check(tips()[0].getBoundingClientRect().right <= innerWidth, '右侧提示不超出窗口');
""",
    )


def test_late_key_receipt_never_changes_a_reopened_provider(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
    ):
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        trace.hold_key = True
        _evaluate(
            browser,
            CONTROLS
            + """
await press('添加厂商'); await wait(dialog, '厂商草稿');
change(field('厂商名称'), '即将离开的草稿');
await press('新增 API 密钥');
await wait(() => document.querySelector('dialog[open]:has([name=value][data-key-sensitive])'),
  '内嵌密钥');
""",
        )
        enter_synthetic_key(browser, "晚到的合成密钥")
        _evaluate(browser, CONTROLS + "await press('保存密钥');")
        assert trace.key_written.wait(5)
        _evaluate(
            browser,
            CONTROLS
            + """
await press('离开模型'); await wait(() => !dialog(), '旧表单已销毁');
await press('回到模型'); await press('添加厂商'); await wait(dialog, '新表单');
change(field('厂商名称'), '新的草稿');
""",
        )
        trace.release_key.set()
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(() => performance.getEntriesByType('resource').some(row =>
  row.name.endsWith('/api/keys')), '内嵌写入已响应');
await sleep(50);
check(field('厂商名称').value === '新的草稿' && !field('密钥来源').value, '晚到回执不得修改新草稿');
""",
        )
        assert len(rig.service.view_keys()["entries"]) == 1
        assert trace.writes == 0


@pytest.mark.parametrize("width", [390, 1280])
def test_models_cache_and_denied_reads(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
    ):
        _navigate(browser, "/models-candidate?closed=1", location="/models-candidate")
        _form(browser, GOOD)
        metrics = _evaluate(
            browser,
            CONTROLS
            + """
const open = await wait(() => button('回到模型'), '已登录待打开模型');
const start = performance.now();
open.click();
await wait(() => button('添加厂商'), '模型初读');
const first = performance.now() - start;
const samples = [];
for (let index = 0; index < 20; index++) {
  await press('离开模型');
  await wait(() => !heading('模型库'), '切出');
  const start = performance.now();
  await press('回到模型');
  await wait(() => button('添加厂商'), '缓存模型');
  samples.push(performance.now() - start);
}
samples.sort((left, right) => left - right);
return {first, p95: samples[18]};
""",
        )
        assert isinstance(metrics, dict)
        assert metrics["first"] <= 1000 and metrics["p95"] <= 300, metrics
        assert trace.reads == 1
        print(f"{width}px：首开 {metrics['first']:.1f} ms，缓存 p95 {metrics['p95']:.1f} ms")
        trace.read_status = 403
        _navigate(browser, "/models-candidate", location="/models-candidate")
        _evaluate(
            browser,
            "await wait(() => text('合成读取失败') && !button('添加厂商'), '403 不使用旧快照');",
        )
        _navigate(browser, "/models-candidate", location="/models-candidate")
        _evaluate(
            browser,
            "await wait(() => text('合成读取失败') && !button('添加厂商'), '重新进入仍不回填');",
        )
        trace.read_status = 200
        rig.sessions.revoke_all()
        _navigate(browser, "/models-candidate", location="/models-candidate")
        _evaluate(
            browser,
            "await wait(() => heading('登录候选') && !heading('模型库'), '401 退出会话');",
        )


def test_generation_controls_follow_model_kind_and_provider(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            """[[providers]]
name = "responses"
protocol = "openai_responses"
base_url = "https://fixture.invalid/v1"
[[providers]]
name = "chat"
protocol = "openai"
base_url = "https://fixture.invalid/v1"
[[models]]
name = "fixture-row"
provider = "responses"
identifier = "manual-model"
kind = "embedding"
temperature = 0.4
max_tokens = 121
web_search = true
""",
            encoding="utf-8",
        )
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await selectProvider('responses');
await invoke('编辑');
await wait(dialog, '打开模型');
const canGenerate = () => [...dialog().querySelectorAll('fieldset > legend')]
  .some(label => label.textContent === '生成参数');
const search = () => dialog().querySelector('[name=web_search]');
check(!canGenerate() && !search() && dialog().textContent.includes('已保留旧设置'), '旧设置休眠');
for (const kind of ['image_embedding','transcription','reranker','embedding']) {
  change(field('模型类型'), kind);
  await wait(() => field('模型类型').value === kind, kind);
  check(!canGenerate() && !search() && !field('思考等级'), '非聊天参数');
  check(Boolean(field('图片输入格式')) === (kind === 'image_embedding'), '图片格式仅限图片嵌入');
}
change(field('模型类型'), 'llm');
await wait(() => canGenerate() && search()?.checked && field('思考等级'), '恢复聊天参数');
change(field('模型厂商'), 'chat');
await wait(() => canGenerate() && search()?.disabled && !search().checked, '普通协议禁用原生搜索');
change(field('模型类型'), 'embedding');
await wait(() => !canGenerate(), '切回嵌入');
change(field('模型名称'), 'renamed');
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), '保存并读回');
""",
        )
        [saved] = rig.service.read_models()[1].models
        assert (saved.name, saved.provider, saved.kind) == ("renamed", "chat", "embedding")
        assert (saved.temperature, saved.max_tokens, saved.web_search) == (0.4, 121, True)
        assert trace.writes == 1


def test_model_impact_link_and_resolved_organ_parameters(
    tmp_path: Path,
    production_console: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=production_console) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            """
[[providers]]
name = "synthetic"
protocol = "openai"

[[models]]
name = "only"
provider = "synthetic"
identifier = "fake"
temperature = 0.7
vision = true
reasoning_levels = ["low", "high"]

[[models]]
name = "unused"
provider = "synthetic"
identifier = "unused"

[organs.replyer]
models = ["only", "missing"]
max_tokens = 384
""",
            encoding="utf-8",
        )
        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await checkStaticModel('only');
await invoke('删除');
await wait(() => dialog()?.innerText.includes('将保留失效引用'), 'delete preview');
check(dialog().querySelector('dd')?.textContent === '无可用路线', 'separate route impact');
await press('否');
await wait(() => !dialog(), 'cancel deletion');
""",
        )
        assert trace.writes == 0 and not trace.probes
        _evaluate(
            browser,
            PROBE_CONTROLS
            + """
await startProbe();
await wait(() => text('模型测试 4/5 通过'), '显式测试全部声明能力');
await checkProbe(false);
const table = document.querySelector('table[aria-label="模型列表"]');
check(table.tBodies.length === 2 && !table.querySelector('a, dl') &&
  !/密钥|未验证|分工|本地配置|停用或删除/.test(table.innerText), '绑定模型无额外说明');
await pressAria('查看详情');
const detail = await wait(dialog, '查看绑定模型测速详情');
await wait(() => ['文本', '视觉', '工具调用', '思考等级 低', '思考等级 高', '合成工具失败'].every(
  label => detail.innerText.includes(label)), '各项真实测试结果');
await press('关闭详情');
await wait(() => !dialog(), '关闭绑定模型测速详情');
await checkProbe(false);
""",
        )
        assert trace.steps == ["text", "vision", "tools", "reasoning/low", "reasoning/high"]
        _navigate(browser, "/organs?organ=replyer", location="/organs")
        editor_controls = (
            CONTROLS
            + """
const drawer = () => document.querySelector('dialog.ui-drawer[open]');
const parameters = () => drawer().querySelectorAll('input[type=number]');
const saved = async value => {
  const close = () => drawer()?.querySelector('button[aria-label="关闭编辑"]');
  await wait(() => close()?.disabled, 'editing temperature');
  await wait(() => close()?.matches(':enabled') && parameters()[0].value === value,
    'temperature read back');
  check(!text('撤销上次器官修改') && !text('配置已保存并读回') && !text('配置没有变化'),
    'silent save');
};
"""
        )
        _evaluate(
            browser,
            editor_controls
            + """
await wait(() => drawer()?.querySelector('h2')?.textContent === 'REPLYER', 'replyer drawer');
await wait(() => {
  const inputs = parameters();
  return inputs.length === 2 && inputs[0].value === ''\
 && inputs[1].value === '384' && drawer().innerText.includes('模型不存在');
}, 'routes');
check(!document.querySelector('section[aria-label="路线参数"]')\
 && !text('路线参数') && !text('当前运行的器官'), 'redundant route params removed');
for (const value of ['0.2', '0']) change(parameters()[0], value);
await saved('0');
""",
        )
        assert rig.service.read_models()[1].organs["replyer"].temperature == 0
        assert trace.writes == 1
        _evaluate(
            browser,
            editor_controls
            + """
change(parameters()[0], '');
await saved('');
""",
        )
        route = rig.service.read_models()[1].organs["replyer"]
        assert route.models == ("only", "missing")
        assert route.temperature is None
        assert trace.writes == 2 and trace.probes == ["/api/models/test"] * 5
