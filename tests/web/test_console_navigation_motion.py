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
    _navigate,
    _set_motion_preference,
)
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
if (parseFloat(menu.borderRadius) <= 0 ||
    menu.borderRadius !== getComputedStyle(field).borderRadius)
  throw Error('Picker corners do not match the field');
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
const details = await wait(() => document.querySelector(
  '.console-route:not([inert]) .console-record-disclosure'), 'Timeline details');
const toggle = () => details.querySelector('summary').click();
const content = () => getComputedStyle(details, '::details-content');
const collapsed = details.offsetHeight;
toggle();
const growing = await wait(() => content().overflow === 'clip' &&
  parseFloat(content().height) > 0 && details.offsetHeight, 'Growing details');
await wait(() => content().overflow === 'visible', 'Unclipped details');
const expanded = details.offsetHeight;
if (!(collapsed < growing && growing < expanded)) throw Error('Missing intermediate height');
toggle();
await wait(() => details.offsetHeight < expanded && details.offsetHeight > collapsed,
  'Shrinking details');
toggle();
await wait(() => details.open && details.offsetHeight === expanded &&
  content().overflow === 'visible', 'Re-open during collapse');
toggle();
await wait(() => details.offsetHeight === collapsed, 'Closed details');
const body = details.closest('article').querySelector('.console-record-content');
const preview = body.offsetHeight;
button('展开正文').click();
await wait(() => button('收起正文'), 'Full message');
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
const details = document.querySelector('.console-record-disclosure');
details.querySelector('summary').click();
if (getComputedStyle(details.querySelector('dl')).animationName !== 'none' ||
    getComputedStyle(details, '::details-content').transitionDuration !== '0s')
  throw Error('Reduced motion animated');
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
""",
    )
    resize(1280)
    _evaluate(
        page,
        """
await wait(() => !document.querySelector('.shell-scroll').scrollLeft, 'Desktop lane');
document.querySelector('main').focus();
""",
    )
    resize(390)
    _evaluate(
        page,
        """
await wait(() => currentVisible('/keys'), 'Resize to phone');
if (document.activeElement !== document.querySelector('main')) throw Error('Focus stolen');
""",
    )


@pytest.mark.parametrize(
    ("path", "scope", "content"),
    [
        ("/learning?tab=expression", ".learning-scope-panel", ".learning-browser-main"),
        ("/models", ".models-vendors", ".models-main"),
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
const models = {config:{providers:[], models:[]}, choices:{kinds:[]}, warnings:[]};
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
return [style.position, card.getBoundingClientRect().top - {start["top"]}];
""",
        )
        assert result == [position, lift]

    if path.startswith("/learning"):
        hover(".learning-browser-main > .ui-card", "relative", -2)
    hover(scope, "sticky", -2)
    _evaluate(
        page,
        """
const route = document.querySelector('.console-route');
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
    assert result["backdrop"] == "blur(2px)" and result["color"] == "rgba(0, 0, 0, 0)"
    assert result["edge"] == "none"
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=400, y=200)
    _evaluate(
        page,
        "await wait(() => getComputedStyle(document.querySelector('.shell-backdrop'))"
        ".backdropFilter "
        "=== 'blur(0px)', '背景复原');",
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
  .find(node => node.innerText === label);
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
const records = content => Response.json({records: [{id: 1, actor: 'user', event_type: 'message',
  content, metadata: {}, time: '2026-01-01T00:00:00Z'}]});
const timeout = detail => Response.json({detail}, {status: 504});
await wait(() => reads.snapshot.length && reads.recent.length && ready() &&
  !document.querySelector('#startup-shell') && text('正在读取动态'), '两区首读期间开壳');
reads.recent[0](records('首条合成消息'));
await wait(() => text('首条合成消息') && refreshRecent(), '总览快照挂起时动态可操作');
refreshRecent().click();
await wait(() => reads.recent.length === 2, '刷新最近动态');
reads.recent[1](timeout('动态超时'));
await wait(() => text('首条合成消息') && text('动态超时') && button('重试最近动态'),
  '刷新失败保留动态');
button('重试最近动态').click();
await wait(() => reads.recent.length === 3, '单独重试动态');
if (reads.snapshot.length !== 1) throw Error('动态重试重复请求快照');
reads.snapshot[0](timeout('状态超时'));
await wait(() => text('状态超时') && button('重试运行状态'), '运行状态独立报错');
button('重试运行状态').click();
await wait(() => reads.snapshot.length === 2, '单独重试快照');
if (reads.recent.length !== 3) throw Error('快照重试重复请求动态');
reads.snapshot[1](Response.json({thinking: false, state_text: '合成运行状态'}));
await wait(() => text('合成运行状态') && !text('状态超时'), '动态挂起时恢复运行状态');
reads.recent[2](records('重试后的合成消息'));
await wait(() => text('重试后的合成消息') && !text('动态超时') && refreshRecent(), '动态恢复');
refreshRecent().click();
await wait(() => reads.recent.length === 4, '动态权限复核');
reads.recent[3](Response.json({detail: '不可读取动态'}, {status: 403}));
await wait(() => text('不可读取动态') && !text('重试后的合成消息') && text('合成运行状态'),
  '撤权清除动态');
button('重试最近动态').click();
await wait(() => reads.recent.length === 5, '撤权后重试');
reads.recent[4](timeout('重试超时'));
await wait(() => text('重试超时') && !text('重试后的合成消息'), '重试超时仍隐藏已撤权记录');
link('/monitor').click();
await wait(() => reads.snapshot.length === 3 && ready()?.dataset.page === 'monitor',
  '观察页在快照挂起时入场');
link('/timeline').click();
await wait(() => window.releaseTimeline, '时间线首读');
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
if (!document.querySelector('.console-route[data-route-waiting][inert]')) {
  throw Error('时间线绕过了整页首读等待');
}
releaseTimeline();
await wait(() => ready() && text('合成控制台活动记录'), '时间线完成后入场');
""",
    )


def test_route_top_down_blur_and_reduced_motion(animated_page: Browser) -> None:
    page = animated_page
    result = _evaluate(
        page,
        """
const viewport = document.querySelector('.console-route-viewport');
const route = viewport.querySelector('.console-route');
const skeleton = viewport.querySelector('.console-route-skeleton');
await wait(() => !route.inert, '总览内容出现');
link('/timeline').click();
await wait(
  () => location.pathname === '/timeline' && route.hasAttribute('data-route-waiting'),
  '等待时间线就绪');
await wait(() => !route.hasAttribute('data-route-waiting'), '内容原位入场开始');
const skeletonHidden = skeleton.hidden;
const rootsStatic = [document.querySelector('.console-nav'), viewport, route].every(node =>
  !node.getAnimations().length && getComputedStyle(node).filter === 'none'
  && getComputedStyle(node).maskImage === 'none');
const blurs = [...document.querySelectorAll('svg[data-aureus-route-blur] feGaussianBlur')];
const effects = route.getAnimations({subtree: true})
  .filter(animation => !(animation instanceof CSSAnimation || animation instanceof CSSTransition))
  .map(animation => animation.effect);
const title = effects.find(effect => effect.target.id === 'console-timeline-title');
const {duration, delay, easing} = title.getTiming();
const focus = title.getKeyframes().map(frame => [
  frame.offset, Number(frame.opacity), frame.filter, Number(frame.scale), frame.translate,
]);
const bodyEffects = effects.filter(effect => {
  const frame = effect.getKeyframes()[0] ?? {};
  return frame.translate && !frame.scale && !frame.clipPath;
});
const bodyDelays = bodyEffects.map(effect => effect.getTiming().delay);
const bodySharp = bodyEffects.every(effect =>
  effect.getTiming().duration === 400 && effect.getTiming().easing === easing &&
  effect.getKeyframes().every(frame => !frame.filter));
await wait(() => !route.inert, '动画结束后恢复交互');
return {
  skeletonHidden,
  rootsStatic,
  blurPools: blurs.length,
  title: {duration, delay, easing, focus},
  bodyCount: bodyEffects.length,
  bodySharp,
  delayRange: [Math.min(...bodyDelays), Math.max(...bodyDelays)],
  bodyWaveCount: new Set(bodyDelays).size,
};
""",
    )
    assert isinstance(result, dict)
    assert result["skeletonHidden"]
    assert result["rootsStatic"]
    assert result["blurPools"] == 0
    assert result["title"] == {
        "duration": 460,
        "delay": 0,
        "easing": "cubic-bezier(0.28, 0.2, 0.23, 1)",
        "focus": [
            [0, 0, "blur(5px)", 0.997, "0px 11px"],
            [0.84, 0.88, "blur(1.4px)", 0.999, "0px 1px"],
            [1, 1, "none", 1, "0px"],
        ],
    }
    assert result["bodyCount"] > 0
    assert result["bodySharp"]
    assert result["delayRange"] == [70, 210]
    assert 1 < result["bodyWaveCount"] <= 5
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
    from tests.web.test_console_browser import _form, _wait_head
    from tests.web.test_inbox_candidate_browser import app_fixture, open_settings

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=\"进入 QQ 会话\"]'), 'QQ 图标');",
        )
        assert not browser.evaluate(
            "!!document.querySelector('.inbox-settings-button') || "
            "[...document.querySelectorAll('button')].some(b=>"
            "b.textContent.trim()==='打开 QQ 设置')"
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
    from tests.web.test_console_browser import _form
    from tests.web.test_console_organs_candidate import _service

    with (
        _service(tmp_path, None) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/organs")
        _form(browser, GOOD)
        name = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('button[data-organ=replyer]'), '回复器节点');
node.click();
const drawer = await wait(() => document.querySelector('dialog.organ-dialog:modal'), '器官详情');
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
