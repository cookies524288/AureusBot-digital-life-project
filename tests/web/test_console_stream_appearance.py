"""同一合成会话中对照新旧私聊与时间线，不启动正式实例。"""

import base64
import json
from pathlib import Path
from typing import cast

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_chat import _chat_service, _open_chat

pytestmark = pytest.mark.browser

SELECTORS = {
    "chat": {
        "heading": [".chat-head h2", ".console-chat-header h1"],
        "pages": ["#chat-pages", ".console-chat-pages"],
        "composer": [".composer", ".console-chat-compose"],
        "field": ["#chat-text", "#console-chat-text"],
        "send": ["#chat-send", ".console-chat-compose button"],
        "bubble": ["#chat-log .msg:last-child .bubble", "[data-chat-entry]:last-child p"],
    },
    "timeline": {
        "heading": ["#page-timeline h2", "#console-timeline-title"],
        "summary": ["#page-timeline .summary-card", ".console-summary-card"],
        "row": ["#tl-list .tl-item:last-child", ".console-timeline-item:last-child"],
        "toolbar": [".tl-toolbar-bottom", ".console-timeline-toolbar"],
        "filter": ["#tl-chips button", ".console-timeline-toolbar .console-filter"],
    },
}


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (390, 844)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_console_stream_appearance(
    tmp_path: Path, built_console: None, width: int, height: int, theme: str
) -> None:
    with (
        _chat_service(tmp_path, incremental_updates=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        _open_chat(browser, service.origin)
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        mismatches = []
        for route, selectors in SELECTORS.items():
            samples = []
            for index, page in enumerate((f"/legacy#{route}", f"/{route}")):
                _navigate(browser, page)
                scroll_selectors = (
                    ("#chat-log", ".console-chat-log")
                    if route == "chat"
                    else ("#tl-scroll", ".console-timeline-scroll")
                )
                sample = _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {theme!r};
const selectors = {json.dumps({key: pair[index] for key, pair in selectors.items()})};
const node = key => document.querySelector(selectors[key]);
await wait(() => Object.keys(selectors).every(key => node(key)?.getClientRects().length),
  '页面数据');
await document.fonts.ready;
const scroll = document.querySelector({scroll_selectors[index]!r});
scroll.scrollTop = scroll.scrollHeight;
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
return Object.fromEntries(Object.keys(selectors).map(key => {{
  const rect = node(key).getBoundingClientRect(), style = getComputedStyle(node(key));
  return [key, [rect.x, rect.y, rect.width, rect.height, style.backgroundColor, style.fontSize]];
}}));
""",
                )
                samples.append(cast(dict[str, list], sample))
                name = f"{route}-{'legacy' if index == 0 else 'console'}-{width}-{theme}"
                (tmp_path / f"{name}.png").write_bytes(
                    base64.b64decode(
                        browser.command("Page.captureScreenshot", format="png")["data"]
                    )
                )
            (tmp_path / f"{route}-geometry.json").write_text(json.dumps(samples), encoding="utf-8")
            for key, before in samples[0].items():
                after = samples[1][key]
                if (
                    any(
                        abs(left - right) > 2
                        for left, right in zip(before[:4], after[:4], strict=True)
                    )
                    or before[4:] != after[4:]
                ):
                    mismatches.append((route, key, before, after))
        assert not mismatches, mismatches
