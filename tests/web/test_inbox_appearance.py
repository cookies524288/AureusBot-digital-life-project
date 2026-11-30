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
await wait(() => nodes.every(key => document.querySelector(key)?.getClientRects().length),
  '平台桌面');
await document.fonts.ready;
return nodes.map(key => {{const el = document.querySelector(key), rect = el.getBoundingClientRect();
return [rect.x, rect.y, rect.width, rect.height, getComputedStyle(el).fontSize];}});
""",
                )
            )
        assert samples[0] == samples[1]


@pytest.mark.parametrize(("width", "height"), [(390, 820), (1280, 800)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_selected_thread_matches_original(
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
                [
                    "#inbox-thread",
                    "#inbox-retention",
                    "#inbox-messages",
                    "#inbox-messages figure",
                    "#inbox-activity",
                ],
            ),
            (
                "/inbox",
                [
                    ".inbox-catalog-thread",
                    ".inbox-retention",
                    ".inbox-message-scroll",
                    ".inbox-private-image",
                    ".inbox-activity",
                ],
            ),
        ]:
            _navigate(browser, path)
            samples.append(
                _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {theme!r};
(await wait(() => document.querySelector('button[aria-label="进入 QQ 会话"]'), 'QQ')).click();
const keys = {json.dumps(selectors)};
await wait(() => keys.every(key => document.querySelector(key)?.getClientRects().length) &&
  document.querySelector(keys[3] + ' img')?.naturalWidth && text('待机中'), '群聊、原件和活动');
await document.fonts.ready;
return keys.map(key => {{const rect = document.querySelector(key).getBoundingClientRect();
  return [rect.x,rect.y,rect.width,rect.height];}});
""",
                )
            )
        (tmp_path / "thread-geometry.json").write_text(json.dumps(samples), encoding="utf-8")
        assert samples[0] == samples[1]


@pytest.mark.parametrize(("width", "height"), [(390, 820), (1280, 800)])
def test_image_preview_matches_original_modal_and_close_behaviour(
    tmp_path: Path, built_console: None, width: int, height: int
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
        geometries = []
        for path in ["/legacy#inbox", "/inbox"]:
            _navigate(browser, path)
            geometries.append(
                _evaluate(
                    browser,
                    """
(await wait(() => document.querySelector('button[aria-label="进入 QQ 会话"]'), 'QQ')).click();
const opener = await wait(() => document.querySelector(
  location.pathname === '/legacy' ? '#inbox-messages img[role=button]' :
    '.inbox-message-scroll button[aria-label^="查看图片"]'), '可放大原图');
opener.focus(); opener.click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '原图预览');
const close = dialog.querySelector('header button');
await wait(() => dialog.querySelector('img')?.naturalWidth, '预览图已解码');
await wait(() => document.activeElement === close, '关闭按钮获得焦点');
if (dialog.querySelector('h3')?.innerText !== '图片 1') throw Error('预览标题错误');
const rect = dialog.getBoundingClientRect();
return [rect.x,rect.y,rect.width,rect.height];
""",
                )
            )
            if width == 390:
                for next_width, next_height in [(height, width), (width, height)]:
                    browser.command(
                        "Emulation.setDeviceMetricsOverride",
                        width=next_width,
                        height=next_height,
                        deviceScaleFactor=1,
                        mobile=True,
                    )
                    _evaluate(
                        browser,
                        """
await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
const img = document.querySelector('dialog[open] img');
if (!img?.naturalWidth || !img.complete) throw Error('旋转屏幕后原图预览丢失');
""",
                    )
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=4, y=height / 2)
            browser.command(
                "Input.dispatchMouseEvent",
                type="mousePressed",
                x=4,
                y=height / 2,
                button="left",
                buttons=1,
                clickCount=1,
            )
            browser.command(
                "Input.dispatchMouseEvent",
                type="mouseReleased",
                x=4,
                y=height / 2,
                button="left",
                buttons=0,
                clickCount=1,
            )
            restored = """
await wait(() => !document.querySelector('dialog[open]'), '关闭预览');
const opener = document.querySelector(location.pathname === '/legacy'
  ? '#inbox-messages img[role=button]' : '.inbox-message-scroll button[aria-label^="查看图片"]');
if (document.activeElement !== opener) throw Error('未恢复缩略图焦点');
"""
            _evaluate(browser, restored + "opener.click();")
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
            _evaluate(browser, restored)
        assert geometries[0] == geometries[1]
