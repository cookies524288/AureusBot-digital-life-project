"""以隔离源码服务对照模型编辑器，不构建或改动静态发布文件。"""

import base64
import json
import os
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_console_models_candidate import CONTROLS, models_service
from tests.web.test_resource_browser import Browser

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
SOURCE_COMMIT = "dc224ded"


@contextmanager
def source_console(origin: str, output: Path) -> Iterator[str]:
    with socket.socket() as reservation:
        _bind_browser_listener(reservation)
        port = reservation.getsockname()[1]
    program = """
import {createServer} from 'vite';
const server = await createServer({configFile:false, root:process.env.MODEL_SOURCE_ROOT,
  cacheDir:process.env.MODEL_SOURCE_CACHE, esbuild:{jsx:'automatic'},
  server:{host:'127.0.0.1',port:Number(process.env.MODEL_SOURCE_PORT),strictPort:true,proxy:Object.fromEntries(
    ['/api','/legacy','/assets'].map(path=>[path,{target:process.env.MODEL_API_ORIGIN,ws:true}]))}});
await server.listen();
console.log('MODEL_SOURCE_ORIGIN=' + server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=FRONTEND,
        env={
            **os.environ,
            "MODEL_SOURCE_ROOT": str(FRONTEND),
            "MODEL_SOURCE_CACHE": str(output / "vite-cache"),
            "MODEL_API_ORIGIN": origin,
            "MODEL_SOURCE_PORT": str(port),
        },
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        while True:
            line = process.stdout.readline()
            assert line, f"隔离源码服务启动失败：{process.stdout.read()}"
            if line.startswith("MODEL_SOURCE_ORIGIN="):
                yield line.partition("=")[2].strip().rstrip("/")
                break
    finally:
        if process.poll() is None:
            assert process.stdin is not None
            process.stdin.write("\n")
            try:
                process.stdin.flush()
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
                process.wait(timeout=5)
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        if process.stdout is not None:
            try:
                process.stdout.close()
            except OSError:
                pass


def mount_legacy_source(app: FastAPI) -> None:
    html = subprocess.run(
        ["git", "show", f"{SOURCE_COMMIT}:aureus/web/static/index.html"],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    original = Path(__file__).resolve().parents[2] / "aureus" / "web" / "static"
    app.mount("/", StaticFiles(directory=original))

    async def legacy_page() -> HTMLResponse:
        return HTMLResponse(html)

    app.add_api_route("/legacy", legacy_page, methods=["GET"], include_in_schema=False)
    app.router.routes.insert(0, app.router.routes.pop())


def click_element(browser: Browser, selector: str) -> None:
    expression = (
        f"(() => {{const r=document.querySelector({json.dumps(selector)})?.getBoundingClientRect();"
        "return r && {x:r.x+r.width/2,y:r.y+r.height/2}})()"
    )
    point = browser.evaluate(expression)
    assert isinstance(point, dict)
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
    browser.command(
        "Input.dispatchMouseEvent", type="mousePressed", **point, button="left", clickCount=1
    )
    browser.command(
        "Input.dispatchMouseEvent", type="mouseReleased", **point, button="left", clickCount=1
    )


def click_button_text(browser: Browser, text: str) -> str:
    expression = (
        "(() => {const element=[...document.querySelectorAll('button')].find(button=>"
        f"button.innerText.trim()==={json.dumps(text)});if(!element)return null;"
        "element.dataset.parityTrigger='true';const r=element.getBoundingClientRect();"
        "return {x:r.x+r.width/2,y:r.y+r.height/2}})()"
    )
    point = browser.evaluate(expression)
    assert isinstance(point, dict)
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
    browser.command(
        "Input.dispatchMouseEvent", type="mousePressed", **point, button="left", clickCount=1
    )
    browser.command(
        "Input.dispatchMouseEvent", type="mouseReleased", **point, button="left", clickCount=1
    )
    return "button[data-parity-trigger='true']"


@pytest.mark.parametrize("width,dark", [(1280, False), (1280, True), (390, False), (390, True)])
def test_model_editor_source_matches_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, dark: bool
) -> None:
    with models_service(tmp_path, None, monkeypatch) as (api_origin, rig, trace):
        mount_legacy_source(rig.client.app)
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="fixture-provider"\nprotocol="openai"\n'
            'base_url="https://fixture.invalid/v1"\n\n[[models]]\n'
            'name="fixture-row"\nprovider="fixture-provider"\nidentifier="manual-model"\n'
            "vision=true\nprice_in=2.5\nprice_out=7.0\n",
            encoding="utf-8",
        )
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(
                tmp_path / "chrome", origin, width, 844 if width == 390 else 800
            ) as browser,
        ):
            browser.command("Network.enable")
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            _navigate(browser, "/legacy#models", location="/legacy")
            _evaluate(
                browser,
                f"""
await wait(() => document.querySelector('#md-add-model:not(:disabled)'), '旧版模型');
document.documentElement.dataset.theme = {json.dumps("dark" if dark else "light")};
""",
            )
            click_element(browser, "#md-add-model")
            _evaluate(
                browser,
                "await wait(() => document.querySelector('#model-editor-dialog[open]'), '旧版模型弹窗');",
            )
            metrics = {}
            source_trigger = ""
            for version in ["legacy", "source"]:
                if version == "source":
                    _navigate(browser, "/models")
                    _evaluate(
                        browser,
                        f"""
await wait(() => button('添加模型'), '源码模型页');
document.documentElement.dataset.theme = {json.dumps("dark" if dark else "light")};
await wait(() => button('添加模型'), '源码模型按钮');
""",
                    )
                    source_trigger = click_button_text(browser, "添加模型")
                    _evaluate(
                        browser,
                        "await wait(() => document.querySelector('.models-model-dialog[open]'), '源码模型弹窗');",
                    )
                metrics[version] = _evaluate(
                    browser,
                    """
await document.fonts.ready;
const dialog = document.querySelector('dialog[open]');
await Promise.all(dialog.getAnimations().map(animation => animation.finished));
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
const source = dialog.classList.contains('models-model-dialog');
const node = label => [...dialog.querySelectorAll('label')].find(node =>
  node.textContent.trim().startsWith(label))?.control;
const rect = element => {const r = element.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
const style = getComputedStyle(dialog);
const body = dialog.querySelector(source ? '.models-model-body' : '.dialog-body');
const save = dialog.querySelector(source ? '[type=submit]' : '#model-editor-footer .primary');
return {dialog:rect(dialog),head:rect(dialog.querySelector('header')),body:rect(body),
  foot:rect(dialog.querySelector('footer')),name:rect(node('模型名称')),
  provider:rect(node('API 提供商')),identifier:rect(node('模型标识符')),
  kind:rect(node('模型类型')),price:rect(node('输入价格')),save:rect(save),
  focus:document.activeElement === node('模型名称'),surface:style.backgroundColor,
  border:style.borderColor,shadow:style.boxShadow,radius:style.borderRadius,
  motion:style.animationDuration,backdrop:getComputedStyle(dialog,'::backdrop').backgroundColor,
  bodyScroll:body.scrollHeight > body.clientHeight};
""",
                )
                (tmp_path / f"{version}-{width}-{'dark' if dark else 'light'}.png").write_bytes(
                    base64.b64decode(browser.command("Page.captureScreenshot")["data"])
                )
                trigger = "#md-add-model" if version == "legacy" else source_trigger
                interaction = _evaluate(
                    browser,
                    f"""
const trigger = document.querySelector({json.dumps(trigger)});
const dialog = document.querySelector('dialog[open]');
const source = dialog.classList.contains('models-model-dialog');
const name = source ? dialog.querySelector('[name=model_name]') : dialog.querySelector('#model-editor-body input');
if (document.activeElement !== name) throw Error('打开时焦点不在模型名称');
""",
                )
                del interaction
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=8, y=8)
                browser.command(
                    "Input.dispatchMouseEvent",
                    type="mousePressed",
                    x=8,
                    y=8,
                    button="left",
                    clickCount=1,
                )
                browser.command(
                    "Input.dispatchMouseEvent",
                    type="mouseReleased",
                    x=8,
                    y=8,
                    button="left",
                    clickCount=1,
                )
                assert browser.evaluate("document.querySelector('dialog[open]') !== null"), (
                    "点击遮罩不关闭编辑器"
                )
                browser.command(
                    "Input.dispatchKeyEvent",
                    type="keyDown",
                    key="Escape",
                    code="Escape",
                    windowsVirtualKeyCode=27,
                )
                browser.command(
                    "Input.dispatchKeyEvent",
                    type="keyUp",
                    key="Escape",
                    code="Escape",
                    windowsVirtualKeyCode=27,
                )
                returned = _evaluate(
                    browser,
                    f"""
await wait(() => !document.querySelector('dialog[open]'), 'Escape 关闭模型编辑器');
const trigger = document.querySelector({json.dumps(trigger)});
return {{focusReturned:document.activeElement === trigger,active:document.activeElement?.outerHTML?.slice(0,160),trigger:trigger?.outerHTML?.slice(0,160)}};
""",
                )
                assert isinstance(returned, dict) and returned["focusReturned"], (version, returned)
                browser.command(
                    "Emulation.setEmulatedMedia",
                    media="",
                    features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
                )
                _evaluate(
                    browser,
                    f"""
await wait(() => document.querySelector({json.dumps(trigger)}), '减少动态下模型入口');
""",
                )
                click_element(browser, trigger)
                _evaluate(
                    browser,
                    """
await wait(() => document.querySelector('dialog[open]'), '减少动态下打开编辑器');
const dialog = document.querySelector('dialog[open]');
if (getComputedStyle(dialog).animationName !== 'none') throw Error('减少动态效果仍在运行弹窗动画');
if (getComputedStyle(dialog,'::backdrop').animationName !== 'none') throw Error('减少动态效果仍在运行遮罩动画');
""",
                )
                close_selector = (
                    ".models-model-head button" if version == "source" else "#model-editor-close"
                )
                click_element(browser, close_selector)
                closed_focus = browser.evaluate(
                    f"!document.querySelector('dialog[open]') && document.activeElement === document.querySelector({json.dumps(trigger)})"
                )
                assert closed_focus is True, f"{version} 关闭按钮后焦点回到打开按钮"
                browser.command("Emulation.setEmulatedMedia", media="", features=[])
            (tmp_path / "geometry.json").write_text(
                json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(tmp_path)
            for name in [
                "dialog",
                "head",
                "body",
                "foot",
                "name",
                "provider",
                "identifier",
                "kind",
                "price",
                "save",
            ]:
                assert metrics["source"][name] == pytest.approx(
                    metrics["legacy"][name], abs=1.25
                ), name
            for name in [
                "focus",
                "surface",
                "border",
                "shadow",
                "radius",
                "backdrop",
                "bodyScroll",
            ]:
                assert metrics["source"][name] == metrics["legacy"][name], name
            assert trace.writes == 0


@pytest.mark.parametrize("default_enabled", [True, False])
def test_model_editor_preserves_enabled_on_save_readback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, default_enabled: bool
) -> None:
    """弹窗不编辑启用状态：已有值不变，新模型采用 API 提供的默认值。"""
    with models_service(tmp_path, None, monkeypatch) as (api_origin, rig, trace):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="fixture-provider"\nprotocol="openai"\n'
            'base_url="https://fixture.invalid/v1"\n\n[[models]]\n'
            'name="fixture-row"\nprovider="fixture-provider"\nidentifier="manual-model"\n'
            "enabled=false\n",
            encoding="utf-8",
        )
        view_models = rig.service.view_models

        def view_with_default() -> dict:
            data = view_models()
            data["defaults"]["models"]["enabled"] = default_enabled
            return data

        monkeypatch.setattr(rig.service, "view_models", view_with_default)
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        ):
            browser.command("Network.enable")
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            _navigate(browser, "/models")
            _evaluate(
                browser,
                CONTROLS
                + """
await invoke('编辑');
await wait(dialog, '编辑停用模型');
change(field('模型标识符'), 'renamed-identifier');
""",
            )
            reads = trace.reads
            _evaluate(
                browser,
                CONTROLS
                + """
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), '模型保存读回');
check(!document.querySelector('[aria-label="启用模型 fixture-row"]').checked, '读回停用状态');
""",
            )
            assert trace.reads > reads
            assert trace.writes == 1
            edited = rig.service.read_models()[1].models[0]
            assert (edited.identifier, edited.enabled) == ("renamed-identifier", False)

            _evaluate(
                browser,
                CONTROLS
                + """
await press('添加模型');
await wait(dialog, '新增模型');
change(field('模型名称'), 'fixture-new');
change(field('模型标识符'), 'new-identifier');
""",
            )
            reads = trace.reads
            _evaluate(
                browser,
                CONTROLS
                + f"""
await press('保存模型');
await wait(() => !dialog() && text('模型已添加。'), '新增模型保存读回');
check(document.querySelector('[aria-label="启用模型 fixture-new"]').checked === {json.dumps(default_enabled)},
  '读回新增模型的启用默认值');
""",
            )
            assert trace.reads > reads
            assert trace.writes == 2
            saved = {model.name: model.enabled for model in rig.service.read_models()[1].models}
            assert saved == {"fixture-row": False, "fixture-new": default_enabled}
