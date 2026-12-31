"""3.152 导航、品牌和二级弹层的真实浏览器交互。"""

from collections.abc import Iterator
from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _login_to,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_gallery_browser import _open_gallery
from tests.web.test_console_learning_candidate import WORKBENCH_FIXTURE
from tests.web.test_console_model_editor_appearance import click_element
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Browser]:
    yield from _overview_page(tmp_path, animated=False)


@pytest.fixture
def animated_page(tmp_path: Path) -> Iterator[Browser]:
    yield from _overview_page(tmp_path, animated=True)


def _overview_page(tmp_path: Path, *, animated: bool) -> Iterator[Browser]:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        settings_console(service.origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1440, 900) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        if animated:
            _set_motion_preference(browser, reduced=False)
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览就绪');")
        yield browser


@pytest.mark.parametrize(("width", "theme"), [(1280, "light"), (390, "dark")])
def test_timeline_range_picker(page: Browser, width: int, theme: str) -> None:
    """Check the open native picker independently of the closed field."""
    _set_motion_preference(page, reduced=width < 500)
    page.command(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=844,
        deviceScaleFactor=1,
        mobile=width < 500,
    )
    _navigate(page, "/timeline")
    selector = '.console-route:not([inert]) select[aria-label="时间范围"]'
    _evaluate(
        page,
        f"""
await wait(() => document.querySelector('{selector}')?.value === '24', 'Time range');
document.documentElement.dataset.theme = '{theme}';
await document.fonts.ready;
""",
    )
    click_element(page, selector)
    _evaluate(
        page,
        """
const field = await wait(() => document.querySelector('select:open'), 'Open picker');
const menu = getComputedStyle(field, '::picker(select)');
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
if (menu.animationName !== (reduced ? 'none' : 'motion-panel-reveal'))
  throw Error('Unexpected picker motion');
const optionRadius = parseFloat(getComputedStyle(field.options[0]).borderRadius);
const radius = optionRadius + parseFloat(menu.paddingTop) + parseFloat(menu.borderTopWidth);
if (!(optionRadius > 0) || Math.abs(parseFloat(menu.borderRadius) - radius) > 1 ||
    parseFloat(getComputedStyle(field).borderRadius) < optionRadius)
  throw Error('下拉框圆角应贴合胶囊选项和内边距');
const rows = [...field.options].map(option => option.getBoundingClientRect());
if (!rows.every(row => row.height > 0 && row.top >= 0 && row.bottom <= innerHeight &&
    row.left >= 0 && row.right <= innerWidth)) throw Error('Clipped picker');
if (getComputedStyle(field.selectedOptions[0]).backgroundColor ===
    getComputedStyle(field.options[0]).backgroundColor) throw Error('Missing selection highlight');
""",
    )
    for key, code in (("ArrowDown", 40), ("Enter", 13)):
        for action in ("rawKeyDown", "keyUp"):
            page.command(
                "Input.dispatchKeyEvent", type=action, key=key, code=key, windowsVirtualKeyCode=code
            )
    _evaluate(
        page,
        f"""
await wait(() => document.querySelector('{selector}').value === '72' &&
  !document.querySelector('select:open'), 'Apply the three-day range');
""",
    )


def test_timeline_reading_anchor_and_revoked_retry(page: Browser) -> None:
    """Keep zoomed records readable across prepends and clear denied history before retry."""
    page.command(
        "Emulation.setDeviceMetricsOverride",
        width=375,
        height=480,
        deviceScaleFactor=1,
        mobile=True,
    )
    _evaluate(
        page,
        """
const request = window.fetch;
const older = [];
window.fetch = async (...args) => {
  const url = new URL(args[0], location.href);
  if (url.pathname !== '/api/timeline' || url.searchParams.get('limit') !== '100')
    return request(...args);
  const params = url.searchParams;
  if (params.has('before_id')) {
    older.push(params.get('before_id'));
    if (older.length === 1) return Response.json({detail:'合成翻页失败'}, {status:503});
    if (older.length === 3) return Response.json({detail:'合成撤权'}, {status:403});
  }
  params.delete('before_id');
  const data = await (await request(url, args[1])).json();
  const filtered = params.has('types');
  const start = filtered ? 0 : older.length === 2 ? 11 : older.length >= 3 ? 61 : 31;
  data.records = Array.from({length:filtered ? 0 : 20}, (_, i) => ({
    ...data.records[0], id:start + i, content:'合成归档 ' + (start + i) + '\\n' + '阅读'.repeat(20)
  }));
  data.next_before_id = start || null;
  return Response.json(data);
};
document.documentElement.style.zoom = '1.5';
link('/timeline').click();
const feed = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label=时间线记录]'), '时间线阅读区');
await wait(() => button('加载更早的记录'), '分页');
const row = feed.querySelector('[data-record-id="31"]');
const position = () => row.getBoundingClientRect().top - feed.getBoundingClientRect().top;
feed.scrollTo({top:0,behavior:'instant'});
await new Promise(requestAnimationFrame);
if (feed.clientHeight < 72 || feed.scrollWidth > feed.clientWidth + 1)
  throw Error('短屏无可用阅读区或出现水平溢出');
const top = position();
button('加载更早的记录').click();
await wait(() => text('合成翻页失败') && button('重试'), '显示翻页失败');
if (!row.isConnected || Math.abs(position() - top) > 1) throw Error('翻页失败移动了阅读锚点');
const range = document.createRange();
range.selectNodeContents(row.querySelector('.ui-event-body'));
getSelection().removeAllRanges();
getSelection().addRange(range);
button('重试').click();
await wait(() => feed.querySelector('[data-record-id="11"]') && !text('合成翻页失败'), '历史补入');
if (Math.abs(position() - top) > 1 || !getSelection().toString().includes('合成归档 31'))
  throw Error('补入历史丢失了选区或缩放锚点');
button('加载更早的记录').click();
await wait(() => text('合成撤权') && !feed.querySelector('[data-record-id]'), '撤权清空');
if (older.join(',') !== '31,31,11') throw Error('翻页游标错误');
button('重试').click();
await wait(() => text('合成归档 61'), '恢复后重新读取');
if (text('合成归档 31')) throw Error('恢复后混入已撤权数据');
button('回复').click();
await wait(() => text('这个时间范围里没有记录。'), '筛选空状态');
if (feed.querySelector('.ui-events') || button('回复').getAttribute('aria-pressed') !== 'true')
  throw Error('空状态残留导轨或筛选丢失');
""",
    )


def test_timeline_empty_filter_preserves_distance_from_bottom(page: Browser) -> None:
    """切到空筛选时在上方留白，切回后仍能从原位阅读。"""
    _evaluate(
        page,
        """
const request = window.fetch;
window.fetch = async (...args) => {
  const url = new URL(args[0], location.href);
  const response = await request(...args);
  if (url.pathname !== '/api/timeline' || url.searchParams.get('limit') !== '100') return response;
  const data = await response.json();
  data.records = url.searchParams.has('types') ? [] : Array.from({length:40}, (_, i) => ({
    ...data.records[0], id:i + 1, content:'合成记录 ' + (i + 1)
  }));
  data.next_before_id = null;
  data.summary = {};
  return Response.json(data);
};
link('/timeline').click();
const feed = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label=时间线记录]:has([data-record-id="40"])'), '全部记录');
await document.fonts.ready;
await new Promise(requestAnimationFrame);
const range = () => feed.scrollHeight - feed.clientHeight;
const distance = () => range() - feed.scrollTop;
const ready = selector => !feed.matches('[aria-busy=true]') && feed.querySelector(selector);
feed.scrollTo({top:range() / 3, behavior:'instant'});
await new Promise(requestAnimationFrame);
const top = feed.scrollTop;
const bottom = distance();
if (top <= 0 || bottom <= feed.clientHeight) throw Error('合成记录不足以验证长距离留白');
for (let pass = 0; pass < 2; pass++) {
  button('QQ 申请与邀请').click();
  const empty = await wait(() => ready('.ui-empty-title'), '空筛选');
  await new Promise(requestAnimationFrame);
  if (Math.abs(distance() - bottom) > 1 ||
      empty.getBoundingClientRect().top < feed.getBoundingClientRect().bottom)
    throw Error(`空筛选改变了距底部的距离，原为 ${bottom}，现为 ${distance()}`);
  if (pass === 1) {
    feed.scrollTo({top:range(), behavior:'instant'});
    await new Promise(requestAnimationFrame);
    const title = empty.getBoundingClientRect();
    const bounds = feed.getBoundingClientRect();
    if (title.top < bounds.top || title.bottom > bounds.bottom)
      throw Error('向下滚动无法阅读空状态');
  }
  button('全部').click();
  await wait(() => ready('[data-record-id="40"]'), '恢复全部');
  await new Promise(requestAnimationFrame);
  if (Math.abs(feed.scrollTop - top) > 1) throw Error('切回全部时丢失原阅读位置');
}
""",
    )


def test_timeline_expands_details_and_body(animated_page: Browser) -> None:
    """Measure the native height transition, including rapid re-opening and both opt-outs."""
    _evaluate(
        animated_page,
        """
const send = window.fetch;
window.fetch = async (...args) => {
  const response = await send(...args);
  if (!response.url.includes('/api/timeline?')) return response;
  const data = await response.json();
  data.records[0].content = '合成长消息'.repeat(120);
  data.records[0].metadata = {reason: '合成详情'};
  return Response.json(data);
};
link('/timeline').click();
window.timelineDetails = await wait(() => document.querySelector(
  '.console-route:not([inert]) .ui-event > .ui-disclosure'), 'Timeline details');
""",
    )
    # Chromium runs ::details-content transitions on a native shadow slot. The host's
    # getAnimations({subtree:true}) cannot see them, even while their height is changing.
    host = animated_page.command("Runtime.evaluate", expression="timelineDetails")["result"]
    node = animated_page.command(
        "DOM.describeNode", objectId=host["objectId"], depth=2, pierce=True
    )["node"]
    content = next(
        child
        for shadow in node["shadowRoots"]
        for child in shadow["children"]
        if "details-content" in child.get("attributes", [])
    )
    slot = animated_page.command("DOM.resolveNode", backendNodeId=content["backendNodeId"])
    animated_page.command(
        "Runtime.callFunctionOn",
        objectId=slot["object"]["objectId"],
        functionDeclaration="function(){ window.nativeDetailsBody = this; }",
    )
    _evaluate(
        animated_page,
        """
const details = timelineDetails;
const toggle = () => details.querySelector('summary').click();
const content = () => getComputedStyle(details, '::details-content');
const midpoint = async () => {
  toggle();
  const transitions = nativeDetailsBody.getAnimations().filter(a => a instanceof CSSTransition);
  if (!transitions.some(a => ['height','block-size'].includes(a.transitionProperty)))
    throw Error('Missing details height transition');
  for (const animation of transitions) {
    animation.pause();
    animation.currentTime = animation.effect.getComputedTiming().endTime / 2;
  }
  await new Promise(requestAnimationFrame);
  if (content().overflow !== 'clip' || !(parseFloat(content().height) > 0))
    throw Error('Details not clipped during height change');
  return transitions;
};
const collapsed = details.offsetHeight;
const opening = await midpoint();
const growing = details.offsetHeight;
opening.forEach(animation => animation.play());
await wait(() => content().overflow === 'visible', 'Unclipped details');
const expanded = details.offsetHeight;
if (!(collapsed < growing && growing < expanded)) throw Error('Missing intermediate height');
await midpoint();
if (!(details.offsetHeight < expanded && details.offsetHeight > collapsed))
  throw Error('Missing intermediate collapse height');
toggle();
await wait(() => details.open && details.offsetHeight === expanded &&
  content().overflow === 'visible', 'Re-open during collapse');
toggle();
await wait(() => details.offsetHeight === collapsed, 'Closed details');
const body = details.closest('article').querySelector('.ui-event-body');
const preview = body.offsetHeight;
button('展开正文').click();
await Promise.resolve();
if (!button('收起正文')) throw Error('Full message');
const grow = body.getAnimations().find(a => a.animationName === 'motion-expand');
if (!grow || body.offsetHeight < preview) throw Error('Message lost the preview height');
await grow.finished;
if (body.offsetHeight <= preview) throw Error('Message still clipped');
document.documentElement.dataset.motionControlFeedback = 'instant';
toggle();
if (details.offsetHeight !== expanded || getComputedStyle(details.querySelector('dl'))
    .animationName !== 'none') throw Error('Instant preset animated');
toggle();
if (details.offsetHeight !== collapsed) throw Error('Delayed instant collapse');
document.documentElement.dataset.motionControlFeedback = 'responsive';
""",
    )
    _set_motion_preference(animated_page, reduced=True)
    _evaluate(
        animated_page,
        """
const details = document.querySelector('.ui-event > .ui-disclosure');
details.querySelector('summary').click();
if (getComputedStyle(details.querySelector('dl')).animationName !== 'none' ||
    getComputedStyle(details, '::details-content').transitionDuration !== '0s')
  throw Error('Reduced motion animated');
""",
    )


@pytest.mark.parametrize("width", [375, 1280])
def test_shell_keyboard_and_local_preview(tmp_path: Path, width: int) -> None:
    """Keep keyboard navigation and the gallery independent of native window commands."""
    from tests.web.test_inbox_candidate_browser import app_fixture

    with (
        app_fixture(tmp_path) as (api_origin, fixture, sessions),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _set_motion_preference(browser, reduced=width < 500)
        _navigate(browser, "/overview")
        _exercise_shell_preview(browser)
        assert fixture.config_writes == []


def _exercise_shell_preview(page: Browser) -> None:

    def press(key: str, code: int) -> None:
        for event in ("keyDown", "keyUp"):
            page.command(
                "Input.dispatchKeyEvent", type=event, key=key, code=key, windowsVirtualKeyCode=code
            )

    _evaluate(
        page,
        """
await wait(() => document.querySelector('main .console-route:not([inert])') &&
  !document.getElementById('startup-shell'), 'Ready');
const skip = document.querySelector('a[href="#main-content"]');
skip.focus();
if (skip !== document.activeElement || getComputedStyle(skip).clipPath !== 'none')
  throw Error('Skip link is not keyboard accessible');
""",
    )
    press("Enter", 13)
    _evaluate(
        page,
        """
await wait(() => document.activeElement === document.querySelector('main'), 'Main landmark');
link('/config').click();
""",
    )
    _open_gallery(page)
    _evaluate(
        page,
        """
button('页面').click();
await wait(() => button('外壳'), 'Shell tab');
button('外壳').click();
const preview = await wait(() => button('预览导航与窗口'), 'Local shell');
const start = document.createElement('div');
start.id = 'startup-shell';
document.body.append(start);
const globals = [];
const listen = document.addEventListener;
document.addEventListener = function(type, ...args) {
  if (type === 'pointermove' || type === 'wheel') globals.push(type);
  return listen.call(this, type, ...args);
};
preview.focus();
preview.click();
const dialog = await wait(() => document.querySelector('dialog:modal'), 'Preview dialog');
const command = name => dialog.querySelector('button[aria-label="' + name + '"]');
await wait(() => command('书架')?.ariaCurrent === 'page', 'Local bookshelf');
const strip = dialog.querySelector('.shell-scroll');
if (strip.scrollWidth <= strip.clientWidth && getComputedStyle(strip).maskImage !== 'none')
  throw Error('Non-overflowing preview has faded navigation');
if (!command('后退').disabled || !command('归档').disabled) throw Error('Initial commands');
command('前进').click();
await wait(() => command('笔记').ariaCurrent === 'page' && !command('归档').disabled,
  'Forward');
command('最大化').click();
await wait(() => command('还原窗口'), 'Maximize');
command('归档').click();
await wait(() => dialog.innerText.includes('笔记已归档'), 'Local receipt');
command('后退').click();
await wait(() => command('书架').ariaCurrent === 'page', 'Back');
if (document.querySelectorAll('main').length !== 1 || globals.length ||
    location.pathname !== '/config' || link('/config').ariaCurrent !== 'page' ||
    !start.isConnected || start.className || !dialog.contains(document.activeElement))
  throw Error('Preview took over host navigation, startup, listeners or focus');
document.addEventListener = listen;
start.remove();
""",
    )
    press("Escape", 27)
    _evaluate(
        page,
        """
await wait(() => !document.querySelector('dialog:modal') &&
  document.activeElement === button('预览导航与窗口'), 'Preview focus returned');
""",
    )


def test_bottom_navigation_scroll_edges(page: Browser) -> None:
    """Only the scrollable destinations fade, with focus and pinned actions left clear."""
    page.command(
        "Emulation.setDeviceMetricsOverride",
        width=640,
        height=480,
        deviceScaleFactor=2,
        mobile=False,
    )
    _navigate(page, "/overview")
    _evaluate(
        page,
        """
// 总览加载完成时会自动定位当前导航项，等路由可交互后再手动滚动。
const strip = await wait(() =>
  document.querySelector('.console-route:not([inert]) #console-overview-title') &&
  document.querySelector('.shell-scroll'), 'Bottom navigation');
const pinned = document.querySelector('.shell-foot');
const start = pinned.getBoundingClientRect().left;
const edges = (left, right) => strip.hasAttribute('data-fade-left') === left &&
  strip.hasAttribute('data-fade-right') === right &&
  getComputedStyle(strip).maskImage.includes('linear-gradient');
await wait(() => edges(false, true), 'First item clear');
if (!getComputedStyle(strip).scrollSnapType.startsWith('x')) throw Error('Missing snap points');
strip.scrollLeft = (strip.scrollWidth - strip.clientWidth) / 2;
await wait(() => edges(true, true), 'Both sides overflow');
strip.scrollLeft = strip.scrollWidth;
await wait(() => edges(true, false), 'Last item clear');
if (pinned.getBoundingClientRect().left !== start || getComputedStyle(pinned).maskImage !== 'none')
  throw Error('Pinned controls moved or faded');
const last = link('/config');
last.focus();
await wait(() => last.matches(':focus-visible') && getComputedStyle(strip).maskImage === 'none',
  'Keyboard focus clear');
last.blur();
await wait(() => edges(true, false), 'Restore edge after focus');
""",
    )
    page.command(
        "Emulation.setEmulatedMedia", features=[{"name": "forced-colors", "value": "active"}]
    )
    _evaluate(
        page,
        """
await wait(() => getComputedStyle(document.querySelector('.shell-scroll')).maskImage === 'none',
  'No mask in forced colors');
""",
    )


def test_mobile_navigation_keeps_the_selected_destination_visible(page: Browser) -> None:
    def resize(width: int) -> None:
        page.command(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=844,
            deviceScaleFactor=1,
            mobile=width < 500,
        )

    resize(390)
    _navigate(page, "/learning?tab=overview", location="/learning")
    _evaluate(
        page,
        """
const lane = await wait(() => document.querySelector('.shell-scroll'), 'Navigation');
window.currentVisible = path => {
  const active = lane.querySelector('[aria-current=page]');
  if (active?.getAttribute('href') !== path) return false;
  const item = active.getBoundingClientRect();
  const box = lane.getBoundingClientRect();
  return item.left >= box.left && item.right <= box.right;
};
await wait(() => currentVisible('/learning') &&
  document.querySelector('.console-route:not([inert]) #learning-title'), 'Learning deep link');
lane.scrollLeft = 0;
await new Promise(requestAnimationFrame);
await new Promise(requestAnimationFrame);
if (lane.scrollLeft !== 0) throw Error('Manual navigation was reset');
link('/keys').click();
await wait(() => currentVisible('/keys') && heading('密钥库'), 'Keys route');
await wait(() => lane.hasAttribute('data-fade-left'), 'Route change updates edge');
""",
    )
    resize(1280)
    _evaluate(
        page,
        """
await wait(() => !document.querySelector('.shell-scroll').scrollLeft, 'Desktop lane');
if (getComputedStyle(document.querySelector('.shell-scroll')).maskImage !== 'none')
  throw Error('Desktop rail has a horizontal fade');
document.querySelector('main').focus();
""",
    )
    resize(390)
    _evaluate(
        page,
        """
await wait(() => currentVisible('/keys'), 'Resize to phone');
await wait(() => getComputedStyle(document.querySelector('.shell-scroll'))
  .maskImage.includes('linear-gradient'), 'Mobile edge restored');
if (document.activeElement !== document.querySelector('main')) throw Error('Focus stolen');
""",
    )


@pytest.mark.parametrize(
    ("path", "scope", "content"),
    [
        ("/learning?tab=expression", ".ui-collection-sidebar", ".ui-collection-content"),
        ("/models", ".ui-editor-sidebar", ".ui-editor-columns > .ui-stack"),
    ],
)
def test_card_hover_keeps_directories_sticky(
    animated_page: Browser, path: str, scope: str, content: str
) -> None:
    page = animated_page
    fixture = (
        WORKBENCH_FIXTURE
        if path.startswith("/learning")
        else """
const send = window.fetch;
const models = {config:{providers:[{name:'合成厂商'}], models:[]}, choices:{kinds:[]}, warnings:[]};
window.fetch = (url, options) => url === '/api/models'
  ? Promise.resolve(Response.json(models))
  : send(url, options);
"""
    )
    page.command("Page.addScriptToEvaluateOnNewDocument", source=fixture)
    _navigate(page, path, location=path.partition("?")[0])
    _evaluate(
        page,
        f"""
const route = await wait(() => document.querySelector('.console-route:not([inert]) {scope} button')
  ?.closest('.console-route'), 'Directory');
await wait(() => !route.getAnimations({{subtree:true}}).some(a =>
  a.effect.getTiming().iterations !== Infinity && a.playState === 'running'), 'Route settled');
// Make the synthetic result tall enough to scroll past the sticky threshold.
route.querySelector('{content}').style.minHeight = '200vh';
""",
    )

    def hover(selector: str, position: str, lift: int) -> None:
        page.command("Input.dispatchMouseEvent", type="mouseMoved", x=900, y=4)
        start = _evaluate(
            page,
            f"""
const card = document.querySelector('{selector}');
await wait(() => !card.matches(':hover') && !card.getAnimations().length, 'Card at rest');
const {{left,top}} = card.getBoundingClientRect();
return {{x:left+40, y:top+40, top}};
""",
        )
        assert isinstance(start, dict)
        page.command("Input.dispatchMouseEvent", type="mouseMoved", x=start["x"], y=start["y"])
        result = _evaluate(
            page,
            f"""
const card = document.querySelector('{selector}');
await wait(() => card.matches(':hover') && !card.getAnimations().length, 'Card hovered');
const style = getComputedStyle(card);
if (matchMedia('(prefers-reduced-motion: no-preference)').matches &&
    style.zIndex !== style.getPropertyValue('--layer-local-overlay').trim())
  throw Error('Card no longer stacks above adjacent content');
const frame = card.closest('[data-surface-frame]');
return [getComputedStyle(frame).position, frame.getBoundingClientRect().top - {start["top"]},
  card.getBoundingClientRect().top - {start["top"]}];
""",
        )
        assert result == [position, 0, lift]

    if path.startswith("/learning"):
        hover(".ui-collection-content > [data-surface-frame] > .ui-card", "static", -2)
    hover(scope, "sticky", -2)
    _evaluate(
        page,
        """
const route = document.querySelector(
  '.ui-workbench > .ui-scroll-edge > .ui-tabs > .ui-scroll-edge > .ui-tab-panel:not([hidden])')
  ?? document.querySelector('.console-route');
route.scrollTo({top:500, behavior:'instant'});
await wait(() => route.scrollTop === 500, 'Scroll past scope');
""",
    )
    hover(scope, "sticky", -2)
    page.evaluate("document.documentElement.dataset.motionCardHover = 'none'")
    hover(scope, "sticky", 0)
    page.evaluate("document.documentElement.dataset.motionCardHover = 'lift'")
    _set_motion_preference(page, reduced=True)
    hover(scope, "sticky", 0)


def test_sidebar_brand_and_backdrop(animated_page: Browser) -> None:
    page = animated_page
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    result = _evaluate(
        page,
        """
const nav = document.querySelector('.console-nav');
const mark = nav.querySelector('.shell-brand-link');
const label = nav.querySelector('.shell-brand .shell-label');
const backdrop = document.querySelector('.shell-backdrop');
const first = (node, property) => getComputedStyle(node)[property].split(', ')[0];
const token = name => getComputedStyle(nav).getPropertyValue(name).trim();
const normalize = document.createElement('span').style;
normalize.transitionDelay = token('--motion-nav-logo-delay');
normalize.transitionDuration = token('--motion-nav-logo-reveal');
normalize.transitionTimingFunction = token('--shell-ease');
const logo = {
  actual: [first(mark, 'transitionDelay'), first(mark, 'transitionDuration'),
    getComputedStyle(mark).transitionTimingFunction],
  expected: [normalize.transitionDelay, normalize.transitionDuration,
    normalize.transitionTimingFunction],
};
normalize.transitionDelay = token('--motion-nav-title-delay');
normalize.transitionDuration = token('--motion-nav-title-reveal');
const title = {
  actual: [first(label, 'transitionDelay'), ...new Set(getComputedStyle(label)
    .transitionDuration.split(', '))],
  expected: [normalize.transitionDelay, normalize.transitionDuration],
  initialFilter: getComputedStyle(label).filter,
};
// Opacity can round to 1 before the filter transition finishes.
await wait(() => {
  const style = getComputedStyle(label);
  return style.opacity === '1' && style.filter === 'blur(0px)';
}, '软件名渐显并清晰');
return {logo, title, entries:[...nav.querySelectorAll('.shell-label')].map(e=>e.textContent),
  backdrop:getComputedStyle(backdrop).backdropFilter,color:getComputedStyle(backdrop).backgroundColor,
  edge:getComputedStyle(nav,'::after').pointerEvents,filter:getComputedStyle(label).filter};
""",
    )
    assert isinstance(result, dict)
    assert not {"更多页面", "主题", "修改密码"}.intersection(result["entries"])
    assert result["logo"]["actual"] == result["logo"]["expected"]
    assert result["title"]["actual"] == result["title"]["expected"]
    assert result["title"]["initialFilter"] == "blur(5px)"
    assert result["filter"] == "blur(0px)"
    assert result["backdrop"] == "blur(4px)" and result["color"] == "rgba(0, 0, 0, 0)"
    assert result["edge"] == "none"
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=400, y=200)
    _evaluate(
        page,
        "await wait(() => getComputedStyle(document.querySelector('.shell-backdrop'))"
        ".opacity "
        "=== '0', '背景复原');",
    )


def test_sidebar_program_actions(page: Browser) -> None:
    terminal = '.shell-foot button[aria-label="打开终端"]'
    restart = '.shell-foot button[aria-label="重启"]'
    assert not page.evaluate(f"!!document.querySelector('{terminal}, {restart}')")
    page.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="""
const send = window.fetch.bind(window);
const key = 'sidebar-action-test';
const state = JSON.parse(sessionStorage.getItem(key) || '{}');
state.loads = (state.loads || 0) + 1;
const record = () => sessionStorage.setItem(key, JSON.stringify(state));
record();
window.fetch = async (path, options) => {
  if (path === '/api/terminal/open' && options?.method === 'POST') {
    state.terminal = (state.terminal || 0) + 1;
    record();
    await new Promise(resolve => setTimeout(resolve, 50));
    return Response.json({ok: true});
  }
  if (path === '/api/restart' && options?.method === 'POST') {
    state.restarts = (state.restarts || 0) + 1;
    record();
    return Response.json({instance: 'old-instance'});
  }
  if (path === '/api/status' && state.loads === 1 && state.restarts) {
    state.polls = (state.polls || 0) + 1;
    record();
    if (state.polls === 1) return Response.json({}, {status: 503});
    if (state.polls === 2) return Response.json({restart_instance: 'old-instance'});
    return Response.json({restart_instance: 'new-instance'});
  }
  if (path === '/api/status') {
    const response = await send(path, options);
    return Response.json({...(await response.json()), can_open_terminal: true,
      restart_instance: 'old-instance'}, {status: response.status});
  }
  return send(path, options);
};
""",
    )
    _navigate(page, "/overview")
    result = _evaluate(
        page,
        f"""
const controls = selector => document.querySelector(selector);
const read = () => JSON.parse(sessionStorage.getItem('sidebar-action-test'));
const terminal = await wait(() => controls('{terminal}'), '打开终端按钮');
const restart = await wait(() => controls('{restart}'), '重启按钮');
terminal.click();
await wait(() => terminal.disabled, '终端请求处理中');
await wait(() => read().terminal === 1 && !restart.disabled, '终端请求完成');
restart.click();
const dialog = await wait(() => document.querySelector('dialog:modal'), '重启确认');
const action = label => [...dialog.querySelectorAll('button')]
  .find(node => node.ariaLabel === label);
action('取消').click();
await wait(() => !dialog.open, '取消重启');
const cancelled = !read().restarts;
restart.click();
await wait(() => dialog.open, '再次确认');
action('确定重启').click();
await wait(() => dialog.querySelector('[role=status]') && restart.disabled, '重启等待');
return cancelled;
""",
    )
    assert result is True
    deadline = monotonic() + 5
    while True:
        result = page.evaluate("JSON.parse(sessionStorage.getItem('sidebar-action-test'))")
        assert isinstance(result, dict)
        if result["loads"] == 2:
            break
        assert monotonic() < deadline, "收到新实例后未刷新"
        sleep(0.05)
    assert result == {"loads": 2, "polls": 3, "restarts": 1, "terminal": 1}


def test_shutdown_dialog_closes_only_on_background(page: Browser) -> None:
    selector = '.console-nav button[aria-label="关闭程序"]'
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(
        page,
        "await wait(() => document.querySelector('.console-nav')"
        ".getBoundingClientRect().width === 224, '导航稳定');",
    )
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '关机确认');")
    padding = _evaluate(
        page,
        """
const dialog = document.querySelector('.ui-confirm-dialog');
await Promise.all(dialog.getAnimations().map(animation => animation.finished));
const rect = dialog.getBoundingClientRect();
return {x:rect.left+8,y:rect.top+8};
""",
    )
    assert isinstance(padding, dict)
    for event in ("mousePressed", "mouseReleased"):
        page.command("Input.dispatchMouseEvent", type=event, **padding, button="left", clickCount=1)
    assert page.evaluate("!!document.querySelector('.ui-confirm-dialog:modal')")
    click_element(page, ".ui-confirm-dialog h2")
    assert page.evaluate("!!document.querySelector('.ui-confirm-dialog:modal')")
    page.command(
        "Input.dispatchMouseEvent", type="mousePressed", x=500, y=20, button="left", clickCount=1
    )
    page.command(
        "Input.dispatchMouseEvent", type="mouseReleased", x=500, y=20, button="left", clickCount=1
    )
    _evaluate(page, "await wait(() => !document.querySelector('dialog:modal'), '点击背景取消');")
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(
        page,
        "await wait(() => document.querySelector('.console-nav')"
        ".getBoundingClientRect().width === 224, '导航再次稳定');",
    )
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '重新打开确认框');")


def test_overview_reveals_and_retries_sections_independently(page: Browser) -> None:
    page.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="""
const send = window.fetch.bind(window);
window.reads = {snapshot: [], recent: []};
window.fetch = (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/overview') {
    return new Promise(resolve => reads.snapshot.push(resolve));
  }
  if (url.pathname === '/api/timeline') {
    if (location.pathname === '/timeline') {
      return new Promise(resolve => { window.releaseTimeline = resolve; })
        .then(() => send(path, options));
    }
    return new Promise(resolve => reads.recent.push(resolve));
  }
  return send(path, options);
};
""",
    )
    _navigate(page, "/overview")
    _evaluate(
        page,
        """
const ready = () => document.querySelector('.console-route:not([data-route-waiting]):not([inert])');
const refreshRecent = () => document.querySelector('button[aria-label="刷新最近动态"]:enabled');
const retry = name => document.querySelector(`button[aria-label="重试${name}"]`);
const inspect = async (name, detail) => {
  const trigger = await wait(() => document.querySelector(`button[aria-label="${name}详情"]`),
    name + '失败详情');
  trigger.click();
  await wait(() => document.querySelector(':popover-open')?.innerText.includes(detail), detail);
  trigger.click();
};
const records = id => Response.json({records: [{id, actor: 'user', event_type: 'message',
  content: '合成消息正文' + id, metadata: {}, time: `2026-01-01T00:0${id}:00Z`}]});
const activity = id => {
  if (text('合成消息正文')) throw Error('总览不应显示消息正文');
  const list = ready()?.querySelector('ul[aria-label="最近动态"]');
  if (!id) return !list;
  const row = list?.querySelector(':scope > li:only-child');
  return row?.querySelector('span')?.textContent === '对话' &&
    row.querySelector('time')?.dateTime === `2026-01-01T00:0${id}:00Z`;
};
const timeout = detail => Response.json({detail}, {status: 504});
await wait(() => reads.snapshot.length && reads.recent.length && ready() &&
  !document.querySelector('#startup-shell') && text('正在读取动态'), '两区首读期间开壳');
reads.recent[0](records(1));
await wait(() => activity(1) && refreshRecent(), '总览快照挂起时动态可操作');
refreshRecent().click();
await wait(() => reads.recent.length === 2, '刷新最近动态');
reads.recent[1](timeout('动态超时'));
await wait(() => activity(1) && text('未更新') && retry('最近动态'),
  '刷新失败保留动态');
await inspect('最近动态', '动态超时');
retry('最近动态').click();
await wait(() => reads.recent.length === 3, '单独重试动态');
if (reads.snapshot.length !== 1) throw Error('动态重试重复请求快照');
reads.snapshot[0](timeout('状态超时'));
await wait(() => text('读取失败') && retry('运行状态'), '运行状态独立报错');
await inspect('运行状态', '状态超时');
retry('运行状态').click();
await wait(() => reads.snapshot.length === 2, '单独重试快照');
if (reads.recent.length !== 3) throw Error('快照重试重复请求动态');
reads.snapshot[1](Response.json({thinking: false, state_text: '合成运行状态'}));
await wait(() => text('合成运行状态') && !retry('运行状态'), '动态挂起时恢复运行状态');
reads.recent[2](records(2));
await wait(() => activity(2) && !retry('最近动态') && refreshRecent(), '动态恢复');
refreshRecent().click();
await wait(() => reads.recent.length === 4, '动态权限复核');
reads.recent[3](Response.json({detail: '不可读取动态'}, {status: 403}));
await wait(() => retry('最近动态') && activity(0) && text('合成运行状态'),
  '撤权清除动态');
await inspect('最近动态', '不可读取动态');
retry('最近动态').click();
await wait(() => reads.recent.length === 5, '撤权后重试');
reads.recent[4](timeout('重试超时'));
await inspect('最近动态', '重试超时');
if (!activity(0)) throw Error('重试超时恢复已撤权记录');
link('/monitor').click();
await wait(() => reads.snapshot.length === 3 && ready()?.querySelector('#monitor-status-panel'),
  '观察页在快照挂起时入场');
link('/timeline').click();
await wait(() => window.releaseTimeline, '时间线首读');
const pending = await wait(() => ready()?.querySelector('.ui-loading-dots'),
  '时间线应在首读期间独立入场');
if (!pending.textContent.includes('正在读取时间线') || !heading('时间线'))
  throw Error('时间线首读隐藏了页面结构');
releaseTimeline();
await wait(() => ready() && !pending.isConnected && text('合成控制台活动记录'), '时间线完成');
""",
    )


def test_route_top_down_blur_and_reduced_motion(animated_page: Browser) -> None:
    page = animated_page
    result = _evaluate(
        page,
        """
const viewport = document.querySelector('.console-route-viewport');
const route = viewport.querySelector('.console-route');
await wait(() => !route.inert, '总览内容出现');
// Warm the cache first. A cold read can replace the animated pending region mid-scan.
const send = window.fetch;
window.fetch = async (...args) => {
  const response = await send(...args);
  const url = new URL(response.url);
  if (url.pathname !== '/api/timeline' || url.searchParams.get('limit') !== '100') return response;
  const data = await response.json();
  data.records = Array.from({length:4}, (_, index) => ({
    ...data.records[0], id:index + 1, content:'合成时间线记录 ' + (index + 1),
  }));
  data.since_id = data.records.length;
  return Response.json(data);
};
const records = () => route.querySelectorAll('[aria-label=时间线记录] [data-record-id]');
link('/timeline').click();
await wait(() => heading('时间线') && !route.inert && records().length === 4, '预热时间线记录');
window.fetch = send;
link('/overview').click();
await wait(() => heading('总览') && !route.inert && !records().length, '离开时间线');
link('/timeline').click();
await wait(() => location.pathname === '/timeline' && heading('时间线') &&
  !route.inert && !route.hasAttribute('data-route-waiting') && records().length === 4 &&
  route.querySelector('h1')?.getAnimations().length,
  '缓存内容原位入场开始');
const noSkeleton = !viewport.querySelector('.console-route-skeleton');
const rootsStatic = [document.querySelector('.console-nav'), viewport, route].every(node =>
  !node.getAnimations().length && getComputedStyle(node).filter === 'none'
  && getComputedStyle(node).maskImage === 'none');
const blurs = [...document.querySelectorAll('svg[data-aureus-route-blur] feGaussianBlur')];
const animations = route.getAnimations({subtree: true})
  .filter(animation => !(animation instanceof CSSAnimation || animation instanceof CSSTransition));
const effects = animations.map(animation => animation.effect);
const titleBlock = route.querySelector('#console-timeline-title');
const title = effects.find(effect => effect.target === titleBlock);
const {duration, delay, easing} = title.getTiming();
const focus = title.getKeyframes().map(frame => [
  frame.computedOffset, Number(frame.opacity), frame.filter,
]);
const bounded = effects.every(effect => effect.getKeyframes().every(frame =>
  !frame.scale && !frame.transform && !frame.clipPath &&
  (!frame.translate || ['0px 12px', '0px', '0px 0px'].includes(frame.translate))));
const bodyEffects = effects.filter(effect =>
  effect !== title && effect.getTiming().duration === 600);
const bodyDelays = bodyEffects.map(effect => effect.getTiming().delay);
const refresh = route.querySelector('button[aria-label="刷新时间线"]');
const action = animations.find(animation => animation.effect.target.contains(refresh));
if (!action) throw Error('Missing animated Timeline action');
for (const effect of new Set([...bodyEffects, action.effect])) {
  const [first, last] = effect.getKeyframes();
  if (effect.getTiming().fill !== 'backwards' || Number(last.opacity) <= 0 ||
      Number(first.opacity) !== 0 || first.filter !== 'blur(8px)' || last.filter !== 'none')
    throw Error('切页内容应逐行聚焦并淡入');
}
action.currentTime = 0;
const bounds = () => {
  const {x, y, width, height} = refresh.getBoundingClientRect();
  return [x, y, width, height];
};
const before = bounds();
const timing = action.effect.getTiming();
action.currentTime = timing.delay + timing.duration / 2;
const middle = bounds();
await wait(() => animations.every(a => a.playState !== 'running'), '切页动画结束');
const after = bounds();
if (!refresh.isConnected || [before, middle].some(rect => rect.some((v, i) => v !== after[i])))
  throw Error(JSON.stringify({before, middle, after}));
const [x, y, w, h] = after;
if (!refresh.contains(document.elementFromPoint(x + w / 2, y + h / 2)))
  throw Error('Timeline refresh target is obscured');
return {
  noSkeleton,
  bounded,
  rootsStatic,
  blurPools: blurs.length,
  title: {duration, delay, easing, focus},
  bodyCount: bodyEffects.length,

  delayRange: [Math.min(...bodyDelays), Math.max(...bodyDelays)],
  bodyWaveCount: new Set(bodyDelays).size,
};
""",
    )
    assert isinstance(result, dict)
    assert result["noSkeleton"]
    assert result["bounded"]
    assert result["rootsStatic"]
    assert result["blurPools"] == 0
    assert result["title"] == {
        "duration": 600,
        "delay": 0,
        "easing": "cubic-bezier(0.22, 0.8, 0.3, 1)",
        "focus": [[0, 0, "blur(8px)"], [1, 1, "none"]],
    }
    assert result["bodyCount"] >= 4
    assert result["delayRange"][0] == 50 and result["delayRange"][1] <= 300
    assert result["bodyWaveCount"] > 1
    _set_motion_preference(page, reduced=True)
    result = _evaluate(
        page,
        """
const viewport = document.querySelector('.console-route-viewport');
const route = viewport.querySelector('.console-route');
link('/overview').click();
await wait(() => location.pathname === '/overview' && heading('总览') && !route.inert, '总览出现');
return {
  animations: viewport.getAnimations({subtree: true}).length,
  blurPools: document.querySelectorAll('svg[data-aureus-route-blur]').length,
};
""",
    )
    assert result == {"animations": 0, "blurPools": 0}


def test_settings_panel_switch_and_interruption(tmp_path: Path) -> None:
    from tests.web.test_inbox_candidate_browser import app_fixture

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1440, 900) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        _login_to(browser, "/config")
        _evaluate(
            browser,
            """
const panel = await wait(() => document.querySelector('.console-route:not([inert]) #cf-details'),
  'initial route settled');
const route = panel.closest('.console-route');
const [first, second] = document.querySelectorAll('#cf-sidebar .cfg-tabs button');
const animations = () => route.getAnimations({subtree:true}).filter(a =>
  !(a instanceof CSSTransition) && a.effect.getTiming().iterations !== Infinity);
const change = async tab => {
  tab.focus();
  tab.click();
  await wait(() => tab.ariaCurrent === 'true' &&
    panel.querySelector('.cfg-section-body').ariaLabel === tab.textContent, 'panel selected');
  if (tab !== document.activeElement || route.inert || !panel.isConnected)
    throw Error('panel switch disturbed focus or route');
};
if (animations().length) throw Error('panel replayed on initial route');
await change(second);
const reveals = () => animations().filter(a => panel.contains(a.effect.target) &&
  a.effect.getKeyframes()[0].filter === 'blur(8px)');
const initial = reveals();
if (!initial.length || new Set(initial.map(a => a.effect.target)).size !== initial.length)
  throw Error('设置内容没有逐项聚焦或重复播放');
await wait(() => !animations().length, '设置入场结束');
await change(first);
const current = reveals()[0];
if (!current) throw Error('reverse switch failed');
current.pause();
window.interruptedPanel = {panel, first, second, change, animations, current, reveals};
""",
        )
        _set_motion_preference(browser, reduced=True)
        _evaluate(
            browser,
            """
const {panel, second, change, animations, current} = interruptedPanel;
await wait(() => current.playState === 'idle' && !animations().length, 'panel interrupted');
await change(second);
if (animations().length || getComputedStyle(panel).opacity !== '1')
  throw Error('reduced switch did not settle');
""",
        )
        _set_motion_preference(browser, reduced=False)
        _evaluate(
            browser,
            """
const {panel, first, second, change, animations, reveals} = interruptedPanel;
await new Promise(requestAnimationFrame);
if (animations().length) throw Error('restoring motion replayed a completed switch');
await change(first);
const previous = reveals();
await change(second);
if (!previous.length || !reveals().length || previous.some(a => a.playState !== 'idle'))
  throw Error('rapid reversal did not replace the previous reveal');
await wait(() => !animations().length, 'rapid switches settled');
if (second.ariaCurrent !== 'true' || getComputedStyle(panel).opacity !== '1')
  throw Error('rapid switch left stale or invisible content');
""",
        )


def test_brand_partial_reveal_and_quick_hover_reset(animated_page: Browser) -> None:
    page = animated_page
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(page, "await sleep(100);")
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=500, y=100)
    _evaluate(
        page,
        """
await wait(() => document.querySelector('.console-nav').getBoundingClientRect().width === 56,
  '快速移出收起');
await wait(() => getComputedStyle(document.querySelector('.shell-brand .shell-label'))
  .opacity === '0',
  '文字复位');
""",
    )
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    result = _evaluate(
        page,
        """
const label = document.querySelector('.shell-brand .shell-label');
await wait(() => Number(getComputedStyle(label).opacity) > .05, '文字开始淡入');
const style = getComputedStyle(label);
return {opacity:Number(style.opacity),filter:style.filter,transform:style.transform};
""",
    )
    assert isinstance(result, dict)
    assert 0 < result["opacity"] < 1
    assert result["filter"] not in {"none", "blur(0px)", "blur(5px)"}
    assert result["transform"] != "none"


@pytest.mark.parametrize("width,height,theme", [(1280, 800, "light"), (375, 812, "dark")])
def test_platform_gesture_and_settings_heading(
    tmp_path: Path, width: int, height: int, theme: str
) -> None:
    from tests.web.test_console_browser import _wait_head
    from tests.web.test_inbox_candidate_browser import app_fixture, open_settings

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _login_to(browser, "/inbox")
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=\"进入 QQ 会话\"]'), 'QQ 图标');",
        )
        assert not browser.evaluate(
            "[...document.querySelectorAll('button')].filter(b=>"
            "b.ariaLabel==='QQ 设置').length!==1 || "
            "[...document.querySelectorAll('button')].some(b=>"
            "(b.ariaLabel || b.textContent.trim())==='打开 QQ 设置')"
        )
        open_settings(browser, width)
        _navigate(browser, "/config")
        _wait_head(browser, "设置")
        browser.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        assert (
            browser.evaluate(
                "getComputedStyle(document.querySelector('.full-config-head-row')).backgroundColor"
            )
            == "rgba(0, 0, 0, 0)"
        )


def test_organ_name_in_flow_and_drawer(tmp_path: Path) -> None:
    from tests.web.test_console_organs_candidate import _service

    with (
        _service(tmp_path, None) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _login_to(browser, "/organs")
        name = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('button[data-node=replyer]'), '回复器节点');
node.click();
const drawer = await wait(() => document.querySelector('dialog.ui-drawer:modal'), '器官详情');
return [node.getAttribute('aria-label'), drawer.querySelector('h2').textContent.trim()];
""",
        )
        assert name == ["REPLYER", "REPLYER"]


def test_learning_alert_dialog_backdrop_cancels(tmp_path: Path) -> None:
    """用原工作台组件和真实 Radix 弹层验证取消状态回传。"""
    import os
    import subprocess
    from contextlib import suppress

    root = Path(__file__).resolve().parents[2] / "frontend" / "maibot-learning"
    program = """
import { createServer } from 'vite';
import { fileURLToPath } from 'node:url';
const entry = `import React from 'react';
import {createRoot} from 'react-dom/client';
import {AlertDialog,AlertDialogTrigger,AlertDialogContent,AlertDialogTitle,
 AlertDialogDescription,AlertDialogCancel} from '/src/components/ui/alert-dialog';
function App(){const [open,setOpen]=React.useState(false);return <AlertDialog open={open}
 onOpenChange={setOpen}><AlertDialogTrigger>打开确认</AlertDialogTrigger><AlertDialogContent
 style={{position:'fixed',left:300,top:200,width:400,padding:30,background:'white',zIndex:20}}>
 <AlertDialogTitle>合成确认</AlertDialogTitle><AlertDialogDescription>合成资料</AlertDialogDescription>
 <AlertDialogCancel>取消</AlertDialogCancel></AlertDialogContent></AlertDialog>}
createRoot(document.getElementById('root')).render(<App/>);`;
const server = await createServer({root:process.cwd(),configFile:false,base:'/',
 resolve:{alias:{'@':process.cwd()+'/src'}},esbuild:{jsx:'automatic'},cacheDir:process.env.ALERT_CACHE,
 plugins:[{name:'synthetic-alert-page',configureServer(server){server.middlewares.use('/synthetic-alert.html',
 (req,res)=>{res.setHeader('Content-Type','text/html');res.end(`<html><head><style>
 [data-state][aria-hidden=true]{position:fixed;inset:0;background:#aaa;z-index:10}
 </style></head><body><div id="root"></div><script type="module" src="/@vite/client"></script>
 <script type="module" src="/src/__alert_fixture.tsx"></script></body></html>`)})},
 resolveId(id){if(id.endsWith('__alert_fixture.tsx'))
   return process.cwd()+'/src/__alert_fixture.tsx'},
 load(id){if(id.endsWith('/src/__alert_fixture.tsx'))return entry}}],
 server:{host:'127.0.0.1',port:Number(process.env.ALERT_PORT),strictPort:false}});
await server.listen();console.log('ALERT_ORIGIN='+server.resolvedUrls.local[0]);
process.stdin.once('data',async()=>{await server.close();process.exit(0)});
"""
    process = subprocess.Popen(
        ["node", "--input-type=module", "-e", program],
        cwd=root,
        env={**os.environ, "ALERT_CACHE": str(tmp_path / "vite-cache"), "ALERT_PORT": "5173"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        assert process.stdout is not None
        startup_output: list[str] = []
        while True:
            line = process.stdout.readline()
            assert line, "合成学习弹层服务启动失败\n" + "".join(startup_output)
            if line.startswith("ALERT_ORIGIN="):
                origin = line.partition("=")[2].strip().rstrip("/")
                break
            startup_output.append(line)
        with _console_browser(tmp_path / "browser", origin, 1280, 800) as browser:
            _navigate(browser, "/synthetic-alert.html")
            _evaluate(
                browser,
                "(await wait(() => button('打开确认'), '合成入口')).click();"
                " await wait(() => document.querySelector('[role=alertdialog]'), '确认弹层');",
            )
            click_element(browser, "[role=alertdialog] h2")
            assert browser.evaluate("!!document.querySelector('[role=alertdialog]')")
            for event in ("mousePressed", "mouseReleased"):
                browser.command(
                    "Input.dispatchMouseEvent", type=event, x=20, y=20, button="left", clickCount=1
                )
            _evaluate(
                browser,
                "await wait(() => !document.querySelector('[role=alertdialog]'), '遮罩取消');",
            )
            _evaluate(
                browser,
                "await wait(() => document.activeElement.textContent === '打开确认', "
                "'焦点返回入口');",
            )
    finally:
        if process.poll() is None:
            assert process.stdin is not None
            with suppress(OSError):
                process.stdin.write("\n")
                process.stdin.flush()
            process.wait(timeout=10)
