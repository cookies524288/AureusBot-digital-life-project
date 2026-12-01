"""同源真实新壳与原版文字记忆卡片几何对照。"""

import base64
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest

from aureus.memory.history import HistoricalMemory, MemorySource
from aureus.web import server as web_server
from aureus.web.console_assets import register_console_assets
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import CONSOLE
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser


@pytest.fixture(scope="module")
def text_console_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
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
    return output


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 800)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_text_card_legacy_geometry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text_console_bundle: Path,
    width: int,
    height: int,
    theme: str,
) -> None:
    monkeypatch.setattr(
        web_server,
        "register_console_assets",
        lambda app, root, *, default: register_console_assets(
            app, text_console_bundle, default=default
        ),
    )
    reference = tmp_path / "reference"
    reference.mkdir()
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
        contents = subprocess.check_output(
            ["git", "show", f"dc224ded:aureus/web/static/{name}"], cwd=CONSOLE
        )
        (reference / name).write_bytes(contents)
    monkeypatch.setattr(web_server, "INDEX_PAGE", reference / "index.html")
    evidence = Path(os.environ.get("AUREUS_TEXT_EVIDENCE", str(tmp_path / "evidence")))
    evidence.mkdir(parents=True, exist_ok=True)
    results = {}
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        service.memory.publish(
            [
                HistoricalMemory(
                    MemorySource("synthetic", "memory", "paragraphs", (index,)),
                    f"合成段落 {index:02}",
                    actor_label=f"合成段落 {index:02}",
                    recorded_at=NOW,
                )
                for index in range(4)
            ]
            + [
                HistoricalMemory(
                    MemorySource("synthetic", "memory", "relations", (1,)),
                    "关系原文",
                    actor_label="合成关系",
                    recorded_at=NOW.replace(year=2027),
                )
            ]
        )
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=f"localStorage.setItem('aureus-theme', '{theme}');",
        )
        for variant, route, card, listing, title, summary, meta in (
            (
                "legacy",
                "/legacy#memory",
                ".memory-card",
                "#memory-query-text .resource-list",
                ".memory-card-title",
                ".memory-card-summary",
                ".memory-card-meta",
            ),
            (
                "console",
                "/memory/text",
                ".console-text-list article",
                ".console-text-list",
                ".console-text-card-head button",
                "p",
                "small",
            ),
        ):
            _navigate(browser, route)
            selectors = json.dumps(
                dict(card=card, listing=listing, title=title, summary=summary, meta=meta)
            )
            results[variant] = _evaluate(
                browser,
                f"""
const selectors = {selectors};
await wait(() => document.querySelector(selectors.card)?.innerText
  .includes('合成关系'), '文字首卡');
const list = document.querySelector(selectors.listing);
const firstCard = list.querySelector(selectors.card);
for (const node of [...list.querySelectorAll(selectors.card)].slice(1)) node.remove();
for (let index = 1; index < 5; index++) list.append(firstCard.cloneNode(true));
await document.fonts.ready;
await Promise.all(document.getAnimations().filter(animation => animation.effect?.getComputedTiming()
  .iterations !== Infinity).map(animation => animation.finished.catch(() => {{}})));
const card = document.querySelector(selectors.card);
const rect = node => {{const value=node.getBoundingClientRect();
  return {{x:value.x,y:value.y,width:value.width,height:value.height,
    color:getComputedStyle(node).color}};}};
return {{card:rect(card),list:rect(list),scroll:{{client:list.clientHeight,height:list.scrollHeight,
  overflow:getComputedStyle(list).overflowY}},
  title:rect(card.querySelector(selectors.title)),summary:rect(card.querySelector(selectors.summary)),
  meta:rect(card.querySelector(selectors.meta)),text:card.innerText,
  theme:document.documentElement.dataset.theme}};
""",
            )
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (evidence / f"{width}-{theme}-{variant}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
        (evidence / f"{width}-{theme}.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        legacy, candidate = results["legacy"], results["console"]
        assert candidate["list"]["height"] == legacy["list"]["height"] == 440
        assert candidate["scroll"]["height"] > candidate["scroll"]["client"]
        assert legacy["scroll"]["height"] > legacy["scroll"]["client"]
        assert candidate["card"]["width"] == legacy["card"]["width"]
        for part in ("card", "title", "summary", "meta"):
            if part != "card" or candidate["scroll"]["height"] <= candidate["scroll"]["client"]:
                assert abs(candidate[part]["width"] - legacy[part]["width"]) < 1, (part, results)
            assert abs(candidate[part]["height"] - legacy[part]["height"]) < 1, (part, results)
            assert (
                abs(
                    (candidate[part]["y"] - candidate["card"]["y"])
                    - (legacy[part]["y"] - legacy["card"]["y"])
                )
                < 1.5
            ), (part, results)
        cap = _evaluate(
            browser,
            """
const list=document.querySelector('.console-text-list');
return parseFloat(getComputedStyle(list).maxHeight);
""",
        )
        assert cap <= height * 0.6
        assert _evaluate(browser, "return document.documentElement.scrollWidth <= innerWidth")
