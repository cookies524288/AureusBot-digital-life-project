"""用同源合成资料比较原版和实际新壳的卡片及翻页。"""

import base64
import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

from aureus.web import server as web_server
from aureus.web.console_assets import register_console_assets
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import CONSOLE, _seed
from tests.web.test_resource_browser import Browser
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def text_assets(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    output = tmp_path_factory.mktemp("text-console")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({build:{outDir:process.env.OUTPUT}});",
        ],
        cwd=CONSOLE,
        env={**os.environ, "OUTPUT": str(output)},
        check=True,
        timeout=60,
    )
    reference = tmp_path_factory.mktemp("reference")
    for name in (
        "index.html",
        "organ-graph.js",
        "resource-management.js",
        "memory-graph.js",
        "memory-flow-transfer.js",
        "inbox-retention.js",
        "timeline-live.js",
        "memory-bundles.js",
        "organ-tile.png",
        "ark-pixel.woff2",
        "aureus.ico",
    ):
        (reference / name).write_bytes(
            subprocess.check_output(
                ["git", "show", f"dc224ded:aureus/web/static/{name}"], cwd=CONSOLE
            )
        )
    return output, reference / "index.html"


def _metrics(browser: Browser, width: int, height: int) -> None:
    browser.command(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=1,
        mobile=False,
    )


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 800)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_text_card_legacy_geometry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text_assets: tuple[Path, Path],
    width: int,
    height: int,
    theme: str,
) -> None:
    bundle, reference = text_assets
    monkeypatch.setattr(
        web_server,
        "register_console_assets",
        lambda app, root, *, default: register_console_assets(app, bundle, default=default),
    )
    monkeypatch.setattr(web_server, "INDEX_PAGE", reference)
    evidence = Path(os.environ.get("AUREUS_TEXT_EVIDENCE", str(tmp_path / "evidence")))
    evidence.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=f"localStorage.setItem('aureus-theme','{theme}');",
        )
        for variant, route, listing, card, title, summary, meta, pager in (
            (
                "legacy",
                "/legacy#memory",
                "#memory-query-text .resource-list",
                ".memory-card",
                ".memory-card-title",
                ".memory-card-summary",
                ".memory-card-meta",
                "#memory-query-text .resource-pagination",
            ),
            (
                "console",
                "/memory/text",
                ".console-text-list",
                ".console-text-list article",
                ".console-text-card-head button",
                "p",
                "small",
                '[aria-label="文字记忆分页"]',
            ),
        ):
            _metrics(browser, width, height)
            _navigate(browser, route)
            selectors = json.dumps(
                dict(
                    listing=listing, card=card, title=title, summary=summary, meta=meta, pager=pager
                )
            )
            setup = (
                "const selectors="
                + selectors
                + ";"
                + """
const list=()=>document.querySelector(selectors.listing);
const pager=()=>document.querySelector(selectors.pager);
const rows=()=>[...(list()?.querySelectorAll(selectors.card) || [])];
const state=()=>({titles:rows().map(row=>row.querySelector(selectors.title).innerText),
  page:pager()?.querySelector('[role=status]')?.innerText});
"""
            )
            metrics = cast(
                dict[str, Any],
                _evaluate(
                    browser,
                    setup
                    + """
await wait(()=>rows().length===4 && state().page==='第 1 / 5 页','首屏4条');
await document.fonts.ready;
await new Promise(requestAnimationFrame);
const card=rows()[0];
const animated=card.getAnimations({subtree:true});
await Promise.all(animated.filter(item=>item.effect.getComputedTiming().iterations!==Infinity)
  .map(item=>item.finished.catch(()=>{})));
const rect=node=>{const bounds=node.getBoundingClientRect();return {x:bounds.x,y:bounds.y,
  width:bounds.width,height:bounds.height,color:getComputedStyle(node).color}};
return {theme:document.documentElement.dataset.theme,list:rect(list()),card:rect(card),
  title:rect(card.querySelector(selectors.title)),summary:rect(card.querySelector(selectors.summary)),
  meta:rect(card.querySelector(selectors.meta)),initial:state(),
  overflow:list().scrollHeight>list().clientHeight};
""",
                ),
            )
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (evidence / f"{width}-{theme}-{variant}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            metrics["second"] = _evaluate(
                browser,
                setup
                + """
pager().querySelector('button:last-child').click();
await wait(()=>rows().length===4 && state().page==='第 2 / 5 页','第二页');
return state();
""",
            )
            if variant == "console":
                metrics["detail_return"] = _evaluate(
                    browser,
                    setup
                    + """
rows()[0].querySelector(selectors.title)?.click();
await wait(()=>document.querySelector('dialog[open]'),'打开文字详情');
document.querySelector('dialog[open]').querySelectorAll('button').length;
const close=[...document.querySelectorAll('dialog[open] button')]
  .find(button=>button.innerText.trim()==='关闭');
if(!close) throw Error('详情关闭按钮未找到');
close.click();
await wait(()=>!document.querySelector('dialog[open]'),'关闭文字详情');
return state();
""",
                )
            _metrics(browser, width, 500)
            metrics["resized"] = _evaluate(
                browser,
                setup
                + """
await wait(()=>rows().length===2 && state().page==='第 1 / 9 页','缩窗回第一页');
if(list().clientHeight!==300) throw Error('列表未随视口缩高');
return state();
""",
            )
            results[variant] = metrics
        (evidence / f"{width}-{theme}.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        legacy, candidate = results["legacy"], results["console"]
        assert legacy["theme"] == candidate["theme"] == theme
        for key in ("initial", "second", "resized"):
            assert candidate[key] == legacy[key]
        assert candidate["detail_return"] == candidate["second"]
        assert candidate["list"]["height"] == legacy["list"]["height"] == 440
        assert not legacy["overflow"] and not candidate["overflow"]
        for part in ("card", "title", "summary", "meta"):
            for axis in ("width", "height", "x"):
                assert abs(candidate[part][axis] - legacy[part][axis]) < 1, (part, axis, results)
            if part != "card":
                assert candidate[part]["color"] == legacy[part]["color"]
            assert (
                abs(
                    (candidate[part]["y"] - candidate["card"]["y"])
                    - (legacy[part]["y"] - legacy["card"]["y"])
                )
                < 1.5
            ), (part, results)
