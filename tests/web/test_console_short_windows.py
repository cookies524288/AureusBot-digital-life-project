"""Check the compact navigation and the minimum desktop timeline with the built console."""

from pathlib import Path

import pytest

from aureus.timeline import ActorType, VisibilityScope
from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_gallery_browser import _exercise, _find, _gallery

pytestmark = pytest.mark.browser


def test_compact_brand_fits_navigation_and_gallery(tmp_path: Path, built_console: None) -> None:
    with _gallery(tmp_path, 1280) as browser:
        _set_motion_preference(browser, reduced=True)
        _find(browser, "AppShell")
        _exercise(
            browser,
            """
async function checkBrand(root) {
  const link = root.querySelector('.shell-brand-link');
  function checkBounds() {
    const box = link.getBoundingClientRect();
    const slot = link.parentElement.getBoundingClientRect();
    if (box.width < 44 || box.height < 44 || box.top < slot.top || box.bottom > slot.bottom ||
        box.left < slot.left || box.right > slot.right) throw Error('品牌按钮超出导航栏');
  }
  checkBounds();
  link.focus();
  await frame();
  focused(link);
  const style = getComputedStyle(link);
  if (!link.matches(':focus-visible') || !parseFloat(style.outlineWidth) ||
      parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset) > 0)
    throw Error('品牌按钮焦点环不可见或被裁切');
  checkBounds();
  link.blur();
}
await checkBrand(document);
const open = await wait(() => action('预览导航与窗口', preview), '加载导航示例');
open.click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '外壳预览');
await frame();
await checkBrand(dialog);
action('退出预览', dialog).click();
await wait(() => !dialog.open, '退出外壳预览');
""",
        )


def test_minimum_desktop_timeline_fits_event_and_filters(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 627, 474) as browser,
    ):
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
window.__AUREUS_DESKTOP__ = true;
window.chrome.webview = new EventTarget();
chrome.webview.postMessage = () => {};
""",
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/timeline")
        _evaluate(
            browser,
            """
const feed = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label="时间线记录"][aria-busy=false]:has(.ui-event)'),
  '时间线加载');
await document.fonts.ready;
if (document.querySelector('.desktop-titlebar').offsetHeight !== 36) throw Error('缺少桌面标题栏');
const filters = document.querySelector('.ui-event-filters');
const nav = document.querySelector('.console-nav');
if (feed.scrollHeight > feed.clientHeight || !filters.querySelector('select') ||
    filters.querySelectorAll('button').length < 2 ||
    filters.scrollHeight > filters.clientHeight || filters.scrollWidth > filters.clientWidth ||
    filters.getBoundingClientRect().bottom > nav.getBoundingClientRect().top)
  throw Error('最小窗口中事件正文或筛选被裁切');
""",
        )
        for index in range(10):
            service.timeline.append(
                "woke_up",
                f"合成事件{index}",
                ActorType.SYSTEM,
                visibility=VisibilityScope.USER_ONLY,
            )
        _evaluate(
            browser,
            """
const feed = document.querySelector('[aria-label="时间线记录"]');
document.querySelector('[aria-label="刷新时间线"]').click();
await wait(() => feed.querySelectorAll('.ui-event').length === 11, '加载长列表');
const latest = feed.querySelector('.ui-event:last-child').getBoundingClientRect();
const bounds = feed.getBoundingClientRect();
if (!feed.scrollTop || latest.top < bounds.top || latest.bottom > bounds.bottom + 1)
  throw Error('长列表未定位到最新事件');
feed.scrollTop = 0;
if (feed.querySelector('.ui-event').getBoundingClientRect().top < bounds.top)
  throw Error('无法滚动至第一条事件');
""",
        )
