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
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
HTML_FILE = "src/routes/models/browser-fixture.html"
CONTROLS = r"""
const dialog = () => [...document.querySelectorAll('dialog[open]')].at(-1);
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
// 原版把「读取目录」和「编辑额外参数」放在 aria-label 上，按钮可见文字是「刷新」和
// 「未配置额外参数」；同时接受旧文案，避免只在某一次构建上按文字匹配。
const pressAria = async (label, fallback = label) => (await wait(() => [
  ...document.querySelectorAll('button:enabled')].find(node =>
    (node.ariaLabel === label || node.textContent.trim() === fallback) &&
    node.getClientRects().length), `按钮：${label}`)).click();
const action = verb => [...document.querySelectorAll('.models-icon-action')]
  .find(node => node.ariaLabel.startsWith(`${verb}模型 `) && node.checkVisibility());
const selectProvider = async name => {
  const target = await wait(() => [...document.querySelectorAll('button.models-provider')]
    .find(node => node.checkVisibility() && node.querySelector('strong')?.textContent === name),
    '厂商入口');
  target.click();
  await wait(() => target.ariaPressed === 'true', '选中指定厂商');
};
const invoke = async verb => (await wait(() => {
  const target = action(verb);
  return target && !target.disabled ? target : null;
}, verb)).click();
const check = (condition, label) => { if (!condition) throw Error(label); };
"""


@dataclass
class Trace:
    reads: int = 0
    writes: int = 0
    write_status: int = 200
    fail_readback: bool = False
    read_status: int = 200
    probes: list[str] = field(default_factory=list)
    transport: list[tuple[str, str]] = field(default_factory=list)
    hold_key: bool = False
    key_written: Event = field(default_factory=Event)
    release_key: Event = field(default_factory=Event)
    hold_probe: bool = False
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
            if trace.hold_probe:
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
        "Runtime.evaluate", expression="document.querySelector('.key-dialog[open]')"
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
  const rect = control.getBoundingClientRect(), svg = control.firstElementChild;
  check(control.getAttribute('aria-label') === `${verb}模型 fixture-row`, '名称包含具体模型');
  const touch = innerWidth <= 820 ? 44 : 36;
  check(rect.width >= touch && rect.height >= touch, '按钮触控规格');
  check(svg.getAttribute('aria-hidden') === 'true', '图标对读屏隐藏');
  const iconRect = svg.getBoundingClientRect();
  check(iconRect.width === 16 && iconRect.height === 16, '像素图标规格');
}
check(action('删除').classList.contains('models-icon-delete'), '危险按钮样式');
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
const shift = () => getComputedStyle(action('编辑')).transform;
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
const shift = () => getComputedStyle(action('编辑')).transform;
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
await pressAria('读取目录'); await press('选择厂商模型');
await wait(() => document.activeElement?.getAttribute('role') === 'combobox', '搜索框取得焦点');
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
check(document.activeElement === button('选择厂商模型') &&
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
check(document.activeElement === button('选择厂商模型') &&
  document.activeElement.getAttribute('aria-expanded') === 'false', '确认后复焦');
check(document.documentElement.scrollWidth <= innerWidth, '窄屏无横向溢出');
""",
        )
        assert trace.probes == ["/api/models/catalog"] and trace.writes == 0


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
const track = input.nextElementSibling;
const bounds = track.getBoundingClientRect();
const cell = input.closest('td, .models-model-card-head').getBoundingClientRect();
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
await press('添加厂商');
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
check(!field('名称').value && !field('当前密码').value, '重开无旧草稿');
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
await press('取消'); await wait(() => !dialog(), '取消厂商草稿');
await press('添加厂商'); await wait(dialog, '重开空白草稿');
check(!field('厂商名称').value && !field('密钥来源').value, '没有沿用已取消的引用');
const existing = [...field('密钥来源').options].find(option => option.text === '合成密钥名称');
check(!!existing, '取消后已创建的密钥仍然可选');
change(field('密钥来源'), existing.value);
change(field('厂商名称'), '合成厂商');
change(field('请求地址'), 'https://fixture.invalid/v1');
await press('保存厂商');
await wait(() => !dialog() && text('厂商已添加。'), '厂商读回');
await selectProvider('合成厂商');
await press('测试地址');
await wait(() => /地址可达 · 合成厂商 · [0-9]+ ms/.test(document.body.innerText),
  '厂商网络回执');
check(text('HTTP 401') && text('未验证密钥或推理能力'), '可达不等于可调用');
await press('添加模型');
await wait(dialog, '模型草稿');
dialog().querySelector('details').open = true;
(await wait(() => button('选择厂商模型'), '自动读取厂商目录')).click();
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
const name = await wait(() => document.querySelector('.models-name-link'), 'Model name');
check(name.ariaExpanded === 'false' && text('可能收费') &&
  !document.querySelector('.models-impact, .models-probe-plan') &&
  !text('HEAD 请求'), 'Compact library with a single fee warning');
name.click();
await wait(() => name.ariaExpanded === 'true', 'Open local model details');
check(text('测试约 2 次') && text('可能收费') && text('未绑定器官'), '预览与未绑定');
name.click();
await wait(() => name.ariaExpanded === 'false' && !text('测试约 2 次'), 'Close local details');
""",
        )
        assert not trace.steps
        trace.hold_probe = True
        _evaluate(browser, CONTROLS + "await invoke('测试'); await press('暂停后续测试');")
        assert trace.probing.wait(5)
        assert trace.steps == ["text"]
        trace.release_probe.set()
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(() => text('已暂停') && text('待测 1'), '暂停');
await press('继续测试（1 项）');
await wait(() => text('模型测试 1/2 通过'), '模型探测摘要');
await pressAria('查看详情');
await wait(() => text('合成测速回复') && text('合成工具失败'), '模型探测结果');
check(dialog().innerText.includes('合成发送内容') && dialog().innerText.includes('fixture_tool'),
  '输入详情');
await press('关闭详情');
check(text('已发 1') && text('未发 1') && text('失败 1'), '按发送与结果分别统计');
await press('仅重试失败项（1 项）');
await wait(() => !action('测试').disabled, '重试失败项');
await invoke('编辑');
await wait(dialog, '重开模型');
change(field('模型名称'), '改名后的模型');
await press('保存模型');
await wait(() => !dialog() && text('改名后的模型') && text('模型已保存。'), '改名后读回');
await invoke('删除');
await press('否');
check(text('改名后的模型'), '取消保留原模型');
await invoke('删除');
await press('是');
await wait(() => text('模型已删除。'), '删除读回');
await press('编辑厂商');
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
        ]
        assert trace.steps == ["text", "tools", "tools"]
        assert trace.transport == [("HEAD", "/v1"), ("GET", "/v1/models")]
        assert not rig.service.read_models()[1].providers
        entries = rig.service.view_keys()["entries"]
        assert [(item["name"], item["kind"]) for item in entries] == [("合成密钥名称", "api_key")]


def test_models_save_failure_and_readback_retry_never_repeat_write(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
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
""",
        )
        assert trace.writes == 2 and rig.service.read_models()[1].providers[0].name == "只保存一次"
        trace.read_status = 200
        _evaluate(
            browser,
            CONTROLS
            + """
(await wait(() => [...dialog().querySelectorAll('button')]
  .find(node => node.textContent.trim() === '重新读取配置'), '重读按钮')).click();
await wait(() => !dialog() && text('配置已保存并重新读取。'), '只重读，不重写');
""",
        )
        assert trace.writes == 2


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
await wait(() => dialog()?.classList.contains('models-extra-editor'), '参数弹框');
const json = () => dialog().querySelector('textarea');
await press('JSON 编辑'); change(json(), '{"ignored":1}');
await press('取消参数修改'); await pressAria('编辑额外参数');
await press('JSON 编辑'); check(json().value === '{}', '取消不应用');
change(json(), '{invalid');
await wait(() => dialog().querySelector('[role=alert]'), '非法 JSON');
check(!button('应用额外参数'), '非法内容不许应用');
await press('可视化编辑'); check(json()?.value === '{invalid', '非法 JSON 不许切走');
document.querySelector('.models-editor form').requestSubmit();
check(dialog().classList.contains('models-extra-editor'), '不提交未应用的参数');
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
await wait(() => edited().querySelectorAll('.models-extra-row').length === 2, '删除数组项');
[...edited().querySelectorAll('button')].find(node => node.textContent === '添加项').click();
await wait(() => edited().querySelectorAll('.models-extra-row').length === 3, '添加数组项');
const values = edited().querySelectorAll('[aria-label="参数值"]');
change(values[values.length - 1], 'new');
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
check(dialog().classList.contains('models-editor') &&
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
            CONTROLS
            + """
await press('添加厂商'); await wait(dialog, '厂商');
change(field('厂商名称'), '测速厂商'); change(field('请求地址'), 'https://fixture.invalid/v1');
await press('保存厂商'); await wait(() => !dialog(), '厂商读回');
await press('添加模型'); await wait(dialog, '模型');
change(field('模型名称'), '测速模型'); change(field('模型标识符'), 'fixture-model');
await press('保存模型'); await wait(() => !dialog(), '模型读回');
await selectProvider('测速厂商');
await press('测试地址');
window.successfulProviderProbe = await wait(() => [
  ...document.querySelectorAll('.models-probes [role=status]')
].find(node => /地址可达 · 测速厂商 · [0-9]+ ms/.test(node.textContent)), '厂商成功结果');
await invoke('测试');
const success = await wait(() => [...document.querySelectorAll('.models-probes [role=status]')]
  .find(node => node.textContent.includes('模型测试通过')), '模型成功结果');
check(success.style.getPropertyValue('--notice-duration') === '5000ms'
  && success.querySelector('.notice-progress'), '模型成功卡五秒与进度条');
window.successfulModelProbe = success;
""",
        )
        trace.hold_probe = True
        trace.probe_failure = "第一条合成错误"
        _evaluate(
            browser,
            CONTROLS
            + """
const probe = await wait(() => action('测试'), '模型测试按钮');
probe.click(); probe.click();
await wait(() => probe.disabled && probe.getAttribute('aria-busy') === 'true', '禁用重复请求');
""",
        )
        assert trace.probing.wait(5)
        assert trace.probes.count("/api/models/test") == 3
        trace.release_probe.set()
        _evaluate(browser, CONTROLS + "await wait(() => text('第一条合成错误'), '第一张错误卡');")
        trace.probe_failure = "第二条合成错误"
        _evaluate(
            browser,
            CONTROLS
            + """
await invoke('测试'); await wait(() => text('第二条合成错误'), '第二张错误卡');
const results = document.querySelector('[aria-label="测试结果"]');
await wait(() => !window.successfulModelProbe.isConnected, '模型成功卡自动过期');
const errors = [...results.querySelectorAll('[role=alert]')];
check(errors.length === 2, '所有错误卡保留');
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


@pytest.mark.parametrize("width", [390, 1280])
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
[[models]]
name = "First"
provider = "North"
identifier = "unique-id"
[[models]]
name = "Second"
provider = "South"
identifier = "other-id"
""",
            encoding="utf-8",
        )
        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
const directory = await wait(() => document.querySelector('.models-provider-list'), '厂商目录');
const counts = () => [...directory.querySelectorAll('button')]
  .map(node => [node.firstElementChild.textContent, node.lastElementChild.textContent].join(':'))
  .join(';');
const search = document.querySelector('input[type=search]');
const empty = () => document.querySelector('.models-main .ui-empty[data-compact]');
check(counts() === '全部:2;North:1;South:1', '初始目录计数');
await selectProvider('South');
check(counts() === '全部:2;North:1;South:1', '选择单个厂商不改变全部计数');
change(search, 'UNIQUE-ID');
await wait(() => counts() === '全部:1;North:1;South:0', '唯一标识匹配，不隐藏零结果厂商');
check(empty()?.checkVisibility() && empty().textContent === '没有匹配的模型。', '选中厂商为空');
await selectProvider('North');
await wait(() => [...document.querySelectorAll('.models-table tbody tr, .models-model-card')]
  .some(node => node.checkVisibility() && node.innerText.includes('First')), '按厂商显示匹配项');
change(search, 'no-such-model');
await wait(() => counts() === '全部:0;North:0;South:0', '无匹配仍保留所有厂商');
check(empty()?.checkVisibility() && empty().textContent === '没有匹配的模型。', '零结果提示可见');
""",
        )
        assert trace.writes == 0 and trace.probes == []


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
await wait(() => document.querySelector('.key-dialog[open]'), '内嵌密钥');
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
const canGenerate = () => !!dialog().querySelector('[aria-label="生成参数"]');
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
await wait(() => canGenerate() && !search(), '普通协议无原生搜索');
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
await press('only');
await wait(() => text('停用或删除后 · 无可用路线') && text('测试约 5 次'), 'impact');
check(text('思考·低') && text('思考·高') && text('视觉'), 'declared capabilities');
await invoke('删除');
await wait(() => dialog()?.innerText.includes('将保留失效引用'), 'delete preview');
await press('否');
document.querySelector('a[href="/organs?organ=replyer"]').click();
""",
        )
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(() => {
  const inputs = document.querySelectorAll('dialog.organ-dialog[open] input[type=number]');
  return inputs.length === 2 && inputs[0].value === ''\
 && inputs[1].value === '384' && text('模型不存在');
}, 'routes');
check(!document.querySelector('section[aria-label="路线参数"]')\
 && !text('路线参数') && !text('当前运行的器官'), 'redundant route params removed');
const input = document.querySelectorAll('dialog input[type=number]')[0];
for (const value of ['0.2', '0']) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}
await wait(() => {
  const undo = button('撤销上次器官修改');
  return undo && !undo.disabled\
 && document.querySelectorAll('dialog input[type=number]')[0].value === '0';
}, 'coalesced');
button('撤销上次器官修改').click();
await wait(() => {
  const undo = button('撤销上次器官修改');
  return undo && !undo.disabled\
 && document.querySelectorAll('dialog input[type=number]')[0].value === '';
}, 'undo');
""",
        )
        route = rig.service.read_models()[1].organs["replyer"]
        assert route.models == ("only", "missing")
        assert route.temperature is None
        assert trace.writes == 2 and not trace.probes
