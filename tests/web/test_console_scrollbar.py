"""在同一合成会话验证移动导航与总览的原版滚动条。"""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_chat import _chat_service, _open_chat

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_mobile_scrollbar_geometry_and_pointer(
    tmp_path: Path, built_console: None, theme: str
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _open_chat(browser, service.origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const requestOverview = window.fetch;
window.fetch = (input, init) => new URL(input, location.href).pathname === '/api/overview'
  ? Promise.resolve(Response.json({version:'test', state_text:'测试状态', thinking:false,
      energy_level:null, energy_tier:'', current_task:'同一合成任务', working_memory_capacity:null,
      reply_reference:null, restart_required:false})) : requestOverview(input, init);
""",
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        samples = []
        for path, selector in [("/legacy#overview", "nav.side"), ("/overview", ".console-nav")]:
            _navigate(browser, path)
            samples.append(
                _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {theme!r};
await wait(() => document.querySelector('.ov-slot')?.innerText.includes('同一合成任务'), '总览卡片');
await document.fonts.ready;
const nav = document.querySelector({selector!r});
const rect = node => Array.from(['x','y','width','height'], key => node.getBoundingClientRect()[key]);
return [rect(nav),rect(document.querySelector('.ov-slot')),getComputedStyle(nav,'::-webkit-scrollbar').height];
""",
                )
            )
            for y, near_edge in [(819, False), (820, True), (819, False)]:
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=150, y=y)
                assert (
                    browser.evaluate(
                        f"document.querySelector({selector!r}).classList.contains('scrollbar-edge')"
                    )
                    is near_edge
                )
        assert samples[0] == samples[1]
        assert samples[1][0] == [0, 767.40625, 390, 76.59375]
        assert samples[1][2] == "12px"
        browser.command(
            "Emulation.setEmulatedMedia", features=[{"name": "forced-colors", "value": "active"}]
        )
        assert (
            browser.evaluate(
                "getComputedStyle(document.querySelector('nav'), '::-webkit-scrollbar').height"
            )
            == "auto"
        )
        browser.command("Emulation.setEmulatedMedia", features=[])
        _navigate(browser, "/people")
        assert (
            _evaluate(
                browser,
                "const route = await wait(() => document.querySelector('[data-page=people]'), '人际页'); return getComputedStyle(route, '::-webkit-scrollbar').width;",
            )
            == "auto"
        )
