"""用 Vite 内存源码模块测量器官图板，不生成发布静态包。"""

# ruff: noqa: E501

import json
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_model_editor_appearance import source_console
from tests.web.test_console_organs_candidate import JS, _service

pytestmark = pytest.mark.browser


def mount_legacy_source(app: FastAPI) -> None:
    root = Path(__file__).resolve().parents[2]
    html = subprocess.run(
        ["git", "show", "9bcf9bc4:aureus/web/static/index.html"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    app.mount("/", StaticFiles(directory=root / "aureus" / "web" / "static"))

    async def legacy_page() -> HTMLResponse:
        return HTMLResponse(html)

    app.add_api_route("/legacy", legacy_page, methods=["GET"], include_in_schema=False)
    app.router.routes.insert(0, app.router.routes.pop())


@pytest.mark.parametrize(
    ("width", "height", "theme"),
    [(390, 844, "light"), (390, 844, "dark"), (1280, 800, "light"), (1280, 800, "dark")],
)
def test_organ_board_source_geometry_matches_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, height: int, theme: str
) -> None:
    with _service(tmp_path, None) as (api_origin, rig, _):
        mount_legacy_source(rig.client.app)
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(tmp_path / "chrome", origin, width, height) as browser,
        ):
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            _navigate(browser, "/organs")
            samples = {}
            for version, path in (("legacy", "/legacy#organs"), ("source", "/organs")):
                browser.evaluate(f"localStorage.setItem('aureus-theme',{json.dumps(theme)})")
                _navigate(browser, path, location="/legacy" if version == "legacy" else None)
                samples[version] = _evaluate(
                    browser,
                    JS
                    + """
await wait(()=>document.documentElement.dataset.theme===localStorage.getItem('aureus-theme'),'主题应用');
const stage=await wait(()=>document.querySelector('#og-grid,.organ-flow-stage'),'器官图板');
await wait(()=>stage.querySelectorAll('.og-node,.organ-flow-node').length===13,'13 个器官节点');
await document.fonts.ready;
const rect=element=>{const {x,y,width,height}=element.getBoundingClientRect();return [x,y,width,height]};
const node=stage.querySelector('[data-organ="replyer"]');
const face=node.querySelector('.og-tile,.organ-flow-tile');
return {stage:rect(stage),nodes:[...stage.querySelectorAll('.og-node,.organ-flow-node')].map(node=>[
  node.dataset.organ ?? 'core',rect(node)]),tile:{background:getComputedStyle(face,'::before').borderImageSource,
  ink:getComputedStyle(face).color,tint:getComputedStyle(face,'::before').filter,
  shadow:getComputedStyle(node,'::before').backgroundColor,font:getComputedStyle(face.querySelector('strong')).font}};
""",
                )
            legacy_nodes = {name: rect for name, rect in samples["legacy"]["nodes"]}
            source_nodes = {
                "core" if name == "null" else name: rect
                for name, rect in samples["source"]["nodes"]
            }
            assert samples["source"]["stage"] == pytest.approx(samples["legacy"]["stage"], abs=2), (
                samples
            )
            assert source_nodes.keys() == legacy_nodes.keys(), samples
            for name, rect in source_nodes.items():
                assert rect == pytest.approx(legacy_nodes[name], abs=2), (name, samples)
            assert samples["source"]["tile"] == samples["legacy"]["tile"], samples
            assert rig.client.cookies.get("aureus_session") == cookie


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 800)])
def test_organ_board_source_drag_keyboard_reset_and_hover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, height: int
) -> None:
    with _service(tmp_path, None) as (api_origin, rig, _):
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(tmp_path / "chrome", origin, width, height) as browser,
        ):
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            _navigate(browser, "/organs")
            original = _evaluate(
                browser,
                JS
                + """
const node=await wait(()=>card('replyer'),'回复器官');
await document.fonts.ready;
let prior='',stable=0;
await wait(()=>{const rect=node.getBoundingClientRect();const next=[rect.x,rect.y].join(',');
stable=next===prior?stable+1:0;prior=next;return stable>=3?true:null},'器官位置稳定');
const rect=node.getBoundingClientRect();return {x:rect.x,y:rect.y,width:rect.width,height:rect.height};
""",
            )
            point = {
                "x": original["x"] + original["width"] * 0.7,
                "y": original["y"] + original["height"] * 0.4,
            }
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
            _evaluate(
                browser,
                JS
                + "await wait(()=>card('replyer').querySelector('.organ-flow-tile').style.getPropertyValue('--organ-tilt'),'悬停倾角');",
            )
            browser.command(
                "Input.dispatchMouseEvent",
                type="mousePressed",
                button="left",
                clickCount=1,
                **point,
            )
            end = {"x": point["x"] + 34, "y": point["y"] + 26}
            browser.command(
                "Input.dispatchMouseEvent", type="mouseMoved", button="left", buttons=1, **end
            )
            browser.command("Input.dispatchMouseEvent", type="mouseReleased", button="left", **end)
            dragged = _evaluate(
                browser,
                JS
                + """
const node=await wait(()=>card('replyer'),'拖动后器官');const rect=node.getBoundingClientRect();
return {x:rect.x,y:rect.y,saved:JSON.parse(localStorage.getItem('aureus.organ-layout.v1'))};
""",
            )
            assert dragged["x"] == pytest.approx(original["x"] + 34, abs=2)
            assert dragged["y"] == pytest.approx(original["y"] + 26, abs=2)
            assert any(item[0] == "replyer" for item in dragged["saved"])
            browser.command(
                "Input.dispatchKeyEvent",
                type="keyDown",
                key="ArrowRight",
                code="ArrowRight",
                windowsVirtualKeyCode=39,
            )
            browser.command(
                "Input.dispatchKeyEvent",
                type="keyUp",
                key="ArrowRight",
                code="ArrowRight",
                windowsVirtualKeyCode=39,
            )
            keyboard = _evaluate(
                browser,
                JS
                + "const rect=card('replyer').getBoundingClientRect();return {x:rect.x,saved:JSON.parse(localStorage.getItem('aureus.organ-layout.v1'))};",
            )
            assert keyboard["x"] == pytest.approx(dragged["x"] + 8, abs=2)
            assert any(item[0] == "replyer" for item in keyboard["saved"])
            _evaluate(browser, JS + "button('复位布局').click();")
            reset = _evaluate(
                browser,
                JS
                + "const rect=card('replyer').getBoundingClientRect();return {x:rect.x,y:rect.y,saved:localStorage.getItem('aureus.organ-layout.v1')};",
            )
            assert [reset["x"], reset["y"]] == pytest.approx([original["x"], original["y"]], abs=2)
            assert reset["saved"] == "[]"
