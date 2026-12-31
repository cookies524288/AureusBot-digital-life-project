"""Check populated Memory cards with normal pointer motion and a real scroll viewport."""

from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI, Response

from tests.web.audit_pages import _login
from tests.web.browser_harness import Browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_image_memory import CONTROL
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import _seed

pytestmark = pytest.mark.browser


def _thumbnail(app: FastAPI) -> None:
    @app.get("/api/resources/media/card-image")
    def image() -> Response:
        return Response(
            '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="800">'
            '<rect width="400" height="800" fill="#456"/></svg>',
            media_type="image/svg+xml",
        )

    app.router.routes.insert(0, app.router.routes.pop())


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Browser]:
    with (
        _picture_service(tmp_path, None, _thumbnail) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1560, 955) as browser,
    ):
        _seed(service)
        _set_motion_preference(browser, reduced=False)
        _login(browser, service.origin)
        yield browser


def _hover(browser: Browser, selector: str) -> dict[str, float]:
    point = cast(
        dict[str, float],
        _evaluate(
            browser,
            f"""
const node = await wait(() => document.querySelector('{selector}'), 'Card ready');
await document.fonts.ready;
await wait(() => !node.closest('[inert]') && !document.getElementById('startup-shell'), 'Ready');
const box = node.getBoundingClientRect();
return {{x:box.left + box.width/2, y:box.top + box.height/2}};
""",
        ),
    )
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
    _evaluate(
        browser,
        f"""
const card = await wait(() => document.querySelector('{selector}:hover'), 'Pointer over card');
await Promise.all(card.getAnimations({{subtree:true}}).map(animation => animation.finished));
""",
    )
    return point


_TEXT_CHECK = """
const card = document.querySelector('.ui-preview-card');
const body = card.querySelector('.ui-preview-open');
const css = getComputedStyle(card);
const inner = getComputedStyle(body);
if (css.borderImageSource !== 'none' ||
    css.borderRadius !== css.getPropertyValue('--mat-card-radius').trim())
  throw Error('Card outline is not rounded');
if (css.backgroundColor.startsWith('rgba') || inner.backgroundColor !== 'rgba(0, 0, 0, 0)' ||
    inner.boxShadow !== 'none' || inner.transform !== 'none')
  throw Error('Card and action area have different surfaces');
"""


def test_text_card_interaction_surface(page: Browser) -> None:
    _navigate(page, "/memory")
    point = _hover(page, ".ui-preview-card:first-child .ui-preview-open")
    _evaluate(page, _TEXT_CHECK)
    page.command(
        "Input.dispatchMouseEvent", type="mousePressed", button="left", clickCount=1, **point
    )
    _evaluate(page, _TEXT_CHECK + "if (!body.matches(':active')) throw Error('Not pressed');")
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=200, y=100, buttons=1)
    page.command("Input.dispatchMouseEvent", type="mouseReleased", button="left", x=200, y=100)
    _evaluate(
        page,
        """
const select = document.querySelector('.ui-preview-card .ui-asset-check:enabled');
if (select.checked || !select.ariaLabel) throw Error('Missing named, unselected checkbox');
select.focus();
""",
    )
    for event in ("keyDown", "keyUp"):
        page.command(
            "Input.dispatchKeyEvent", type=event, key=" ", code="Space", windowsVirtualKeyCode=32
        )
    _evaluate(
        page,
        _TEXT_CHECK
        + """
await wait(() => card.querySelector('.ui-asset-check:checked'), 'Space selects');
// 勾选先于背景色过渡完成，首帧仍可能显示未选中的颜色。
await wait(() => !card.getAnimations().some(a => a.transitionProperty === 'background-color'),
  '选中卡片的背景色过渡结束');
const other = document.querySelectorAll('.ui-preview-card')[1];
if (css.backgroundColor === getComputedStyle(other).backgroundColor ||
    document.querySelector('dialog:modal'))
  throw Error('Selection did not highlight only the chosen card');
body.focus();
if (document.activeElement !== body) throw Error('Preview lost focus');
body.click();
await wait(() => document.querySelector('dialog:modal'), 'Independent preview');
""",
    )


_IMAGES = (
    CONTROL
    + """
const read = window.fetch;
window.fetch = async (...args) => {
  const response = await read(...args);
  const url = new URL(args[0] instanceof Request ? args[0].url : args[0], location.href);
  if (url.pathname !== base + 'items') return response;
  const data = await response.json();
  const item = data.items[0];
  data.items = Array.from({length:20}, (_, i) => ({
    ...item, handle:i ? 'asset-' + i : item.handle, thumbnail:i % 2 ? null : 'card-image',
    conversation:i ? '合成会话' : item.conversation
  }));
  return Response.json({...data, total:21, counts:{...data.counts, assets:21}});
};
"""
)
_IMAGE_CHECK = """
const box = node => node.getBoundingClientRect();
const grid = document.querySelector('.ui-media-grid');
const modes = document.querySelector('[aria-label=图片浏览方式]');
const form = document.querySelector('input[aria-label=搜索图片记忆]');
const cards = [...grid.querySelectorAll('.ui-media-card')];
const problems = [];
if (box(form).top - box(modes).bottom < 6) problems.push('Missing filter gap');
if (cards.some(card => box(card).top < box(grid).top)) problems.push('Top clipped');
if (cards.some(card => card.scrollHeight > card.clientHeight + 1 ||
  box(card.lastElementChild).bottom > box(card).bottom ||
  box(card.querySelector('.ui-media-label')).bottom > box(card).bottom))
  problems.push('Clipped preview or caption');
if (grid.scrollWidth > grid.clientWidth + 1) problems.push('Grid overflow');
const origin = card => card.querySelector('.ui-media-description').firstElementChild;
const [source, conversation, sender] = origin(cards[0]).children;
if (conversation.scrollWidth <= conversation.clientWidth ||
    getComputedStyle(conversation).textOverflow !== 'ellipsis' ||
    [source, sender, ...origin(cards[1]).children]
      .some(part => part.scrollWidth > part.clientWidth) ||
    origin(cards[0]).clientHeight !== origin(cards[1]).clientHeight)
  problems.push('Unexpected source clipping or wrapping');
if (problems.length) throw Error(problems.join(', '));
"""


def test_image_card_bounds_after_hover_and_resize(page: Browser) -> None:
    page.command("Page.addScriptToEvaluateOnNewDocument", source=_IMAGES)
    _navigate(page, "/memory/images")
    _hover(page, "[data-surface-frame=media]:nth-child(3) > .ui-media-card")
    _evaluate(
        page,
        """
await wait(() => document.querySelector('.ui-media-card img')?.naturalHeight === 800,
  'Portrait loaded');
"""
        + _IMAGE_CHECK,
    )
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=200, y=100)
    page.command(
        "Emulation.setDeviceMetricsOverride",
        width=390,
        height=844,
        deviceScaleFactor=1,
        mobile=True,
    )
    _evaluate(
        page,
        _IMAGE_CHECK
        + """
const first = cards[0];
first.focus();
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
const style = getComputedStyle(first);
const ring = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
if (!first.matches(':focus-visible') || box(first).left - ring < box(grid).left ||
    box(first).top - ring < box(grid).top || box(first).bottom + ring > box(grid).bottom)
  throw Error('Clipped focus ring');
if (grid.scrollTop || grid.hasAttribute('data-scrolled')) throw Error('First card under fade');
grid.scrollTop = grid.scrollHeight;
await wait(() => box(cards.at(-1)).bottom <= box(grid).bottom + 1, 'Reach final card');
grid.scrollTop = 0;
first.click();
await wait(() => document.querySelector('dialog.ui-drawer[open]')?.innerText
  .includes(conversation.textContent), 'Complete conversation name in detail');
""",
    )
