"""Exercise shared vertical edge hints against rendered content and nested scroll areas."""

from pathlib import Path

import pytest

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
from tests.web.test_inbox_candidate_browser import app_fixture

pytestmark = pytest.mark.browser

EDGES = """
const edge = (node, side) => getComputedStyle(node.parentElement, '::' + side);
const shown = (node, side) => edge(node, side).backdropFilter.includes('blur(');
const state = (node, top, bottom, label) =>
  wait(() => shown(node, 'before') === top && shown(node, 'after') === bottom, label);
"""


def test_settings_scroll_edges_and_horizontal_directory(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, sessions),
        _console_browser(tmp_path / "chrome", origin, 627, 474) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/config")
        _evaluate(
            browser,
            EDGES
            + """
const details = await wait(() => document.querySelector(
  '.console-route:not([inert]) #cf-details:has(> fieldset:enabled)'), 'Settings loaded');
await document.fonts.ready;
const tabs = document.querySelector('.cfg-tabs');
await state(tabs, false, true, 'Vertical directory');
await state(details, false, true, 'First view with content below');
const bottom = edge(details, 'after');
// 设置正文的轨道在底卡之外，渐隐应铺到卡片边缘且不覆盖轨道。
const outside = details.getBoundingClientRect().right -
  details.parentElement.getBoundingClientRect().right;
if (bottom.bottom !== '0px' || bottom.pointerEvents !== 'none' || bottom.right !== '0px' ||
    outside < parseFloat(bottom.getPropertyValue('--ui-scrollbar-width')) ||
    !bottom.maskImage.includes('to top')) throw Error('Bottom mask or scrollbar clearance');
details.scrollTop = (details.scrollHeight - details.clientHeight) / 2;
await state(details, true, true, 'Middle');
const top = edge(details, 'before');
if (top.height !== bottom.height || top.backgroundColor !== bottom.backgroundColor ||
    top.backdropFilter !== bottom.backdropFilter || top.maskImage === bottom.maskImage)
  throw Error('Mirrored material');
details.scrollTop = details.scrollHeight;
await state(details, true, false, 'End');
if (shown(details.closest('.console-route'), 'before') || shown(tabs, 'before'))
  throw Error('Nested scroll leaked into the page or directory');
details.scrollTop = 0;
await state(details, false, true, 'Back to start');
""",
        )
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=390,
            height=844,
            deviceScaleFactor=1.25,
            mobile=True,
        )
        _evaluate(
            browser,
            EDGES
            + """
const tabs = document.querySelector('.cfg-tabs');
await wait(() => tabs.scrollWidth > tabs.clientWidth &&
  getComputedStyle(tabs).overflowY === 'hidden', 'Horizontal directory');
await state(tabs, false, false, 'Resize clears the vertical fade');
tabs.firstElementChild.style.minHeight = '200px';
for (const [overflow, height] of [['hidden', '50px'], ['visible', '60px']]) {
  tabs.style.overflow = overflow;
  tabs.style.height = height;
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  if (tabs.scrollHeight <= tabs.clientHeight || shown(tabs, 'after'))
    throw Error('Non-scrolling overflow: ' + overflow);
}
""",
        )


def test_settings_keep_top_when_content_shrinks(tmp_path: Path, built_console: None) -> None:
    """切换分区和同分区收起内容时，保留距顶部的距离，滚回后释放空白。"""
    with (
        app_fixture(tmp_path) as (origin, _, sessions),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/config")
        _evaluate(
            browser,
            """
const details = await wait(() => document.querySelector(
  '.console-route:not([inert]) #cf-details:has(> fieldset:enabled)'), '设置加载');
await document.fonts.ready;
const frame = () => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
const range = () => details.scrollHeight - details.clientHeight;
const original = range();
const style = document.createElement('style');
style.textContent =
  '#cf-details:has(section[aria-label="基础设置"]) > fieldset { min-height: 20000px }';
document.head.append(style);
details.scrollTo({top: range() - 120, behavior: 'instant'});
await frame();
const top = details.scrollTop;
if (top <= original) throw Error('未生成足够长的分区');
button('模型与用量').click();
await wait(() => details.querySelector('section[aria-label="模型与用量"]'), '切换短分区');
await frame();
if (Math.abs(details.scrollTop - top) > 1 || Math.abs(range() - top) > 1)
  throw Error('切换短分区时移动或留下过多空白');
button('基础设置').click();
await wait(() => range() > top, '切回长分区');
style.remove();
await frame();
if (Math.abs(details.scrollTop - top) > 1) throw Error('同一分区缩短时移动');
details.scrollTo({top: 0, behavior: 'instant'});
await frame();
if (details.scrollTop || Math.abs(range() - original) > 1) throw Error('滚回后残留空白');
""",
        )


def test_scroll_edges_follow_dynamic_content_and_forced_colors(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/timeline")
        _evaluate(
            browser,
            EDGES
            + """
const feed = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label="时间线记录"][aria-busy=false]:has(.ui-event)'),
  'Timeline loaded');
await document.fonts.ready;
if (feed.scrollHeight > feed.clientHeight) throw Error('Expected a short feed');
await state(feed, false, false, 'No overflow');
const block = document.createElement('div');
block.style.minHeight = '200vh';
feed.append(block);
await state(feed, false, true, 'Asynchronous insertion');
block.style.minHeight = '1px';
await state(feed, false, false, 'Content shrinks');
block.style.minHeight = '200vh';
await state(feed, false, true, 'Content grows');
block.remove();
await state(feed, false, false, 'Content removed');
// The scroll range can shrink while both observed boxes retain their dimensions.
block.style.height = block.style.minHeight = '1px';
const inner = document.createElement('div');
inner.style.height = '300vh';
block.append(inner);
feed.append(block);
await state(feed, false, true, 'Overflow inside a fixed-height box');
const previous = feed.scrollHeight;
inner.style.height = '200vh';
if (feed.scrollHeight >= previous || block.offsetHeight !== 1)
  throw Error('Expected shorter overflow without a resize');
feed.scrollTop = feed.scrollHeight;
await state(feed, true, false, 'No stale fade at the new end');
feed.scrollTop = 100;
await state(feed, true, true, 'Both edges before forced colors');
""",
        )
        browser.command(
            "Emulation.setEmulatedMedia", features=[{"name": "forced-colors", "value": "active"}]
        )
        _evaluate(
            browser,
            EDGES
            + """
const feed = document.querySelector('[aria-label="时间线记录"]');
await state(feed, false, false, 'Forced colors');
if (edge(feed, 'before').content !== 'none' || edge(feed, 'after').content !== 'none')
  throw Error('Forced colors still paints an overlay');
""",
        )
