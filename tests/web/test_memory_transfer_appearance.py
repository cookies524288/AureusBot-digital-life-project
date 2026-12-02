"""只测交换页：配对实际字体、颜色和控件，登记超过 2px 的矩形差异。"""

import base64
import json
from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.memory_transfer_target import transfer_target
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_memory_region_matrix import pin_legacy
from tests.web.test_resource_browser import Browser
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
SAMPLE = """
const root=document.querySelector(legacy?'#memory-panel-transfer':'.console-transfer');
const title=root.querySelector(legacy?'.memory-section-head h3':'.console-transfer-heading h3');
const grid=root.querySelector(legacy?'.memory-transfer-grid':'.console-transfer-grid');
const [archive,bundle]=grid.children;
const find=(scope,selector,text)=>[...scope.querySelectorAll(selector)]
  .find(node=>node.innerText.trim()===text);
await wait(()=>root.innerText.includes('没有安装记录') && root.innerText.includes('没有可选择'),
  '待读取两个初始目录完成');
await document.fonts.ready;
await Promise.all(document.getAnimations().filter(animation=>animation.playState==='running' &&
  animation.effect.getComputedTiming().iterations!==Infinity).map(animation=>animation.finished));
await new Promise(requestAnimationFrame);
const rect=node=>{const {x,y,width,height}=node.getBoundingClientRect();return [x,y,width,height]};
const ctx=document.createElement('canvas').getContext('2d');
const rgba=color=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=color;ctx.fillRect(0,0,1,1);
  return [...ctx.getImageData(0,0,1,1).data]};
const nodes={heading:title,note:title.parentElement.querySelector('p'),
  archiveTitle:archive.querySelector('h4'),archiveBody:archive.querySelector('p'),
  download:find(archive,'a','导出文字记忆包'),confirm:find(archive,'button','确认追加导入'),
  cancel:find(archive,'button','取消'),bundleTitle:bundle.querySelector('h4'),
  sources:find(bundle,'button','刷新可信来源'),review:find(bundle,'button','预检生成范围'),
  installations:find(bundle,'button','刷新安装记录')};
const styles={};for(const [key,node] of Object.entries(nodes)){
  if(!node?.checkVisibility())throw Error('未显示控件：'+key);
  node.setAttribute('data-transfer-font',key);
  const style=getComputedStyle(node);
  styles[key]={text:node.innerText.trim(),font:style.font,foreground:rgba(style.color),
    background:rgba(style.backgroundColor),border:rgba(style.borderColor),radius:style.borderRadius,
    opacity:style.opacity};
}
return {theme:document.documentElement.dataset.theme,styles,
  geometry:{heading:rect(title),grid:rect(grid),archive:rect(archive),bundle:rect(bundle)},
  scripts:performance.getEntriesByType('resource').map(entry=>new URL(entry.name).pathname)
    .filter(path=>path.startsWith('/console/assets/'))};
"""


def sample(browser: Browser, legacy: bool) -> dict:
    result = _evaluate(browser, f"const legacy={json.dumps(legacy)};" + SAMPLE)
    assert isinstance(result, dict)
    browser.command("DOM.enable")
    browser.command("CSS.enable")
    root = browser.command("DOM.getDocument")["root"]["nodeId"]
    for key, style in result["styles"].items():
        selector = f'[data-transfer-font="{key}"]'
        node = browser.command("DOM.querySelector", nodeId=root, selector=selector)["nodeId"]
        fonts = browser.command("CSS.getPlatformFontsForNode", nodeId=node)["fonts"]
        style["renderedFonts"] = sorted(
            (font["familyName"], font["isCustomFont"], font["glyphCount"]) for font in fonts
        )
    return result


@pytest.mark.parametrize("width,height", [(1280, 800), (390, 844)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_transfer_controls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, height: int, theme: str
) -> None:
    pin_legacy(monkeypatch, tmp_path)
    with (
        transfer_target(tmp_path, monkeypatch) as (service, origin),
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=f"localStorage.setItem('aureus-theme',{json.dumps(theme)});",
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            media="",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        records = {}
        for variant in ("legacy", "candidate"):
            if variant == "legacy":
                _navigate(browser, "/legacy#memory", location="/legacy")
                _evaluate(
                    browser,
                    "await wait(()=>document.querySelector('#page-memory.active'),'记忆页');"
                    "document.querySelector('[data-memory-tab=transfer]').click();"
                    "await wait(()=>document.querySelector('.memory-transfer-card'),'交换页');",
                )
            else:
                _navigate(browser, "/memory/transfer")
                _evaluate(
                    browser, "await wait(()=>document.querySelector('#transfer-title'),'交换页');"
                )
            records[variant] = sample(browser, variant == "legacy")
            (tmp_path / f"{variant}.png").write_bytes(
                base64.b64decode(browser.command("Page.captureScreenshot")["data"])
            )
        original, candidate = records["legacy"], records["candidate"]
        deltas = {
            key: [
                round(after - before, 2)
                for before, after in zip(rect, candidate["geometry"][key], strict=True)
            ]
            for key, rect in original["geometry"].items()
        }
        report = {"width": width, "height": height, "theme": theme, **records, "delta": deltas}
        (tmp_path / "transfer.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        assert original["theme"] == candidate["theme"] == theme
        assert all(style["renderedFonts"] for style in candidate["styles"].values())
        for key, expected in original["styles"].items():
            actual = candidate["styles"][key]
            for property_name, value in expected.items():
                if property_name != "opacity":
                    assert actual[property_name] == value, (
                        key,
                        property_name,
                        value,
                        actual[property_name],
                    )
