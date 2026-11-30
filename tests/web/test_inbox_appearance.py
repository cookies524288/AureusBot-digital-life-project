"""以同一份临时会话目录对照原版与新壳平台页。"""

import json
from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate, _wait_head
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import GOOD, app_fixture

pytestmark = pytest.mark.browser


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 800)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_platform_tiles_match_original(
    tmp_path: Path, built_console: None, width: int, height: int, theme: str
) -> None:
    with (
        app_fixture(tmp_path, original_page=True) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        samples = []
        for path, selectors in [
            (
                "/legacy#inbox",
                ["#inbox-heading", "#inbox-desktop p", "#inbox-open-qq", "#inbox-open-qq svg"],
            ),
            (
                "/inbox",
                [
                    "#inbox-catalog-title",
                    ".inbox-catalog-tiles p",
                    ".inbox-catalog-tiles button",
                    ".inbox-catalog-tiles button svg",
                ],
            ),
        ]:
            _navigate(browser, path)
            samples.append(
                _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {theme!r};
const nodes = {json.dumps(selectors)};
await wait(() => nodes.every(key => document.querySelector(key)?.getClientRects().length), '平台桌面');
await document.fonts.ready;
return nodes.map(key => {{const el = document.querySelector(key), rect = el.getBoundingClientRect();
return [rect.x, rect.y, rect.width, rect.height, getComputedStyle(el).fontSize];}});
""",
                )
            )
        assert samples[0] == samples[1]
