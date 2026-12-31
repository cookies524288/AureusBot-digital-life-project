"""已发布新壳的人际与画像维护联合路由，使用合成数据和独立 Chromium。"""

import base64
import json
from pathlib import Path
from time import monotonic
from typing import cast

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_profiles import _profiles_service
from tests.web.test_console_scroll_edges import EDGES
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser


CONTROL = r"""
window.profileReads = [];
window.profileFrames = [];
window.forbidProfiles = false;
const NativeSocket = window.WebSocket;
window.WebSocket = class extends NativeSocket {
  set onmessage(handler) {
    super.onmessage = event => {
      profileFrames.push(JSON.parse(event.data)); handler.call(this, event);
    };
  }
};
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (/^\/api\/(people|resources\/profiles)/.test(url.pathname)) {
    profileReads.push(url.pathname + url.search);
  }
  if (forbidProfiles && url.pathname === '/api/resources/profiles') {
    return Promise.resolve(Response.json({detail:'合成画像访问已撤回'}, {status:403}));
  }
  return originalFetch(input, init);
};
window.profileReadCount = () => profileReads.filter(url =>
  url.startsWith('/api/resources/profiles')).length;
"""


def _login_cookie(browser: Browser, origin: str) -> None:
    with httpx.Client(base_url=origin, trust_env=False) as client:
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )


PEOPLE_READY = """
await wait(() => heading('人际') && document.querySelector('.ui-preview-name'), '人际概览');
"""
PEOPLE_FIRST_PAINT = """
localStorage.setItem('aureus-theme', expectedTheme);
if (location.hash === '#people') {
  const phases = window.peopleFirstPaintPhases = {
    skeleton: null, revealing: null, titleVisible: null, cardVisible: null,
  };
  const visible = element => {
    if (!element?.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
    const rect = element.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight
      && rect.right > 0 && rect.left < innerWidth;
  };
  const sample = () => {
    if (phases.skeleton === null &&
        document.querySelector('.console-route-skeleton:not([hidden])')) {
      phases.skeleton = performance.now();
    }
    const route = document.querySelector(
      '.console-route[data-page="people"]:not([data-route-waiting])');
    if (route && location.pathname === '/people' &&
        document.documentElement.dataset.theme === expectedTheme) {
      phases.revealing ??= performance.now();
      const title = route.querySelector('h1');
      const card = route.querySelector('.ui-preview-name');
      const titleVisible = title?.textContent.trim() === '人际' && visible(title);
      const cardVisible = visible(card);
      const now = performance.now();
      if (titleVisible) phases.titleVisible ??= now;
      if (cardVisible) phases.cardVisible ??= now;
      if (titleVisible && cardVisible) {
        window.peopleFirstPaint = now;
        return;
      }
    }
    requestAnimationFrame(sample);
  };
  requestAnimationFrame(sample);
}
"""
OPEN_PROFILES = """
const card = await wait(() => document.querySelector('.ui-preview-name'), '合成人物卡片');
card.click();
const destination = await wait(() => document.querySelector('dialog[open] a'), '详情记忆入口');
if (destination.getAttribute('href') !== '/memory/profiles') throw Error('画像维护目的地不精确');
destination.click();
await wait(() => heading('维护人物画像') && button('下一页'), '画像首读');
"""
PROFILES_VISIBLE = """
await wait(() => heading('维护人物画像') && button('下一页'), '画像维护');
"""
PROFILES_FOCUSED = """
await wait(() => {
  const search = document.querySelector('input[type=search]');
  return search && document.activeElement === search && !search.value;
}, '空搜索获得焦点');
if (!document.querySelector('input[type=checkbox]').checked) throw Error('默认未展示最近三份画像');
if (document.querySelectorAll('[aria-label=人物画像结果] .ui-preview-card').length !== 12) {
  throw Error('进入时按当前人物过滤或未保留默认分页');
}
"""
PROFILES_READY = PROFILES_VISIBLE + PROFILES_FOCUSED


PAGER_PAINT = """
const checkPaint = async (node, depth) => {
  // 内层按钮面随按压移动并绘制阴影，外层命中区固定并持有键盘焦点框。
  const face = node.querySelector(':scope > [data-button-face]');
  await Promise.all(node.getAnimations({subtree:true}).map(animation => animation.finished));
  const shadow = getComputedStyle(face).boxShadow;
  const expected = {0:'0px 2px 3px 0px inset', 2:'0px 1px 3px 0px,', 3:'0px 2px 5px 0px,'};
  if (!shadow.includes('inset') || !shadow.includes(expected[depth]))
    throw Error(`${node.ariaLabel} 按钮面阴影不符，预留 ${depth}px，实际 ${shadow}`);
  const css = getComputedStyle(node);
  const ring = parseFloat(css.outlineWidth) + parseFloat(css.outlineOffset);
  const rect = node.getBoundingClientRect();
  const paint = face.getBoundingClientRect();
  for (let parent = node.parentElement; parent; parent = parent.parentElement) {
    const style = getComputedStyle(parent);
    // clientHeight and clientWidth round to the closest whole CSS pixel.
    const clip = parent.getBoundingClientRect();
    const left = clip.left + parent.clientLeft, top = clip.top + parent.clientTop;
    if (style.overflowY !== 'visible' && (Math.min(rect.top - ring, paint.top) < top - .5 ||
        Math.max(rect.bottom + ring, paint.bottom + depth) > top + parent.clientHeight + .5))
      throw Error(`${parent.className} clips ${node.ariaLabel} vertically at depth ${depth}`);
    if (style.overflowX !== 'visible' && (Math.min(rect.left - ring, paint.left) < left - .5 ||
        Math.max(rect.right + ring, paint.right) > left + parent.clientWidth + .5))
      throw Error(`${parent.className} clips ${node.ariaLabel} horizontally`);
  }
};
"""


@pytest.mark.parametrize("route", ["/people", "/memory/profiles"])
@pytest.mark.parametrize(("width", "height"), [(1560, 990), (390, 844)])
def test_pager_paint_inside_scroll_boundaries(
    tmp_path: Path, built_console: None, route: str, width: int, height: int
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=2,
            mobile=width < 500,
        )
        _login_cookie(browser, service.origin)
        _navigate(browser, route)
        for label in ("下一页", "上一页"):
            point = cast(
                dict[str, float],
                _evaluate(
                    browser,
                    PAGER_PAINT
                    + f"""
const action = await wait(() => button('{label}'), 'Pager ready');
await wait(() => !action.closest('[inert]') && !document.getElementById('startup-shell'), 'Ready');
await document.fonts.ready;
const list = document.querySelector('.ui-toolbar-body');
if (innerWidth === 390 && '{label}' === '下一页' && list.scrollHeight <= list.clientHeight)
  throw Error('Expected a scrollable list');
list.scrollTop = list.scrollHeight;
await checkPaint(action, 2);
const box = action.getBoundingClientRect();
return {{x:box.left + box.width / 2, y:box.top + box.height / 2}};
""",
                ),
            )
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
            _evaluate(
                browser,
                PAGER_PAINT
                + f"""
const action = button('{label}');
await wait(() => action.matches(':hover'), 'Hover action');
await checkPaint(action, 3);
""",
            )
            mouse = dict(button="left", clickCount=1, **point)
            browser.command("Input.dispatchMouseEvent", type="mousePressed", **mouse)
            _evaluate(
                browser,
                PAGER_PAINT
                + "await checkPaint(document.querySelector('.ui-pager button:active'), 0);",
            )
            browser.command("Input.dispatchMouseEvent", type="mouseReleased", **mouse)
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=0, y=0)
        _evaluate(
            browser,
            "await wait(() => button('下一页'), 'First page');"
            "document.querySelector('.ui-pager-jump').focus();",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent", type=event, key="Tab", code="Tab", windowsVirtualKeyCode=9
            )
        _evaluate(
            browser,
            PAGER_PAINT
            + """
const action = button('下一页');
if (!action.matches(':focus-visible')) throw Error('Missing keyboard focus');
await checkPaint(action, 2);
""",
        )


@pytest.mark.parametrize("width", [375, 390, 1280, 1440])
def test_people_directory_fixed_cards_full_details_and_shared_scrollbar(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(
            tmp_path / "chrome", service.origin, width, 540 if width == 375 else 844
        ) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch;
const summary = '合成画像'.repeat(100);
window.fetch = async (input, options) => {
  const response = await original(input, options);
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (!path.startsWith('/api/people/')) return response;
  const data = await response.json();
  if (path.endsWith('/overview')) {
    Object.assign(data.others[0], {name:'W'.repeat(80), affinity:12, profile_summary:summary});
  } else {
    Object.assign(data, {name:'W'.repeat(80), profile_summary:summary,
      profile_platforms:[{platform:'qq',summary}]});
  }
  return Response.json(data);
};
""",
        )
        _navigate(browser, "/people")
        _evaluate(
            browser,
            PEOPLE_READY
            + """
const list = document.querySelector('.ui-toolbar-body');
const route = await wait(() => document.querySelector('.console-route:not([inert])'),
  'People route interactive');
const cards = [...list.querySelectorAll('.ui-preview-card')];
if (new Set(cards.map(card => card.offsetHeight)).size !== 1 ||
    new Set(cards.map(card => card.offsetWidth)).size !== 1 ||
    list.scrollWidth > list.clientWidth || route.scrollHeight > route.clientHeight + 1)
  throw Error('Unstable cards or competing scrolling');
const preview = cards[0].querySelector('.ui-preview-body');
if (preview.scrollHeight <= preview.clientHeight) throw Error('Long summary must be clamped');
const opener = cards[0].querySelector('button');
opener.focus();
if (document.activeElement !== opener) throw Error('Cannot focus card');
preview.click();
await wait(() =>
  document.querySelector('dialog[open]')?.textContent.includes('合成画像'.repeat(100)),
  'Full summary on activation');
const dialog = document.querySelector('dialog[open]');
if (dialog.scrollWidth > dialog.clientWidth) throw Error('Dialog overflow');
dialog.querySelector('[aria-label=关闭人物详情]').click();
await wait(() => document.activeElement === opener, 'Card focus restored');
""",
        )
        if width == 1440:
            # All three rows fit at full height. Resize the same list to exercise overflow.
            _evaluate(
                browser,
                EDGES
                + """
const list = document.querySelector('.ui-toolbar-body');
if (list.scrollHeight > list.clientHeight) throw Error('Expected three rows to fit');
await state(list, false, false, 'Clear edges when all cards fit');
""",
            )
            browser.command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=740,
                deviceScaleFactor=1,
                mobile=False,
            )
        _evaluate(
            browser,
            EDGES
            + """
const list = document.querySelector('.ui-toolbar-body');
await wait(() => list.scrollHeight > list.clientHeight, 'People list overflows');
// Restoring focus to the first card may have scrolled it into view.
list.scrollTo({top:0, behavior:'instant'});
await wait(() => list.scrollTop === 0, 'Return to the first row');
await state(list, false, true, 'Bottom fade before scrolling');
const bounds = list.getBoundingClientRect();
list.dispatchEvent(new PointerEvent('pointermove', {
  bubbles:true, clientX:bounds.right - 8, clientY:bounds.top + 30
}));
// 隐藏正文原生滚动条时，由同级轨道绘制并接收拖动。
const separate = getComputedStyle(list).scrollbarWidth === 'none';
const owner = separate ? list.parentElement.querySelector(':scope > [data-edge-rail]') : list;
if (!owner || owner.hidden || list.hasAttribute('data-edge-owner') !== separate)
  throw Error('滚动条归属错误');
const range = node => node.scrollHeight - node.clientHeight;
const aligned = () => Math.abs(owner.scrollTop - list.scrollTop) <= 1 &&
  Math.abs(range(owner) - range(list)) <= 1;
await wait(() => owner.classList.contains('scrollbar-edge'), 'Shared edge tracking');
list.scrollTop = 40;
await wait(() => list.hasAttribute('data-scrolled') && aligned(), 'Shared scroll edge');
await state(list, true, true, 'Both fades in the middle');
list.scrollTop = list.scrollHeight;
await state(list, true, false, 'Clear bottom edge at the last card');
await wait(aligned, '末条人物卡片和滚动条同步');
""",
        )


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1366, 768)])
def test_people_default_to_populated_tab_and_keep_explicit_empty_tab(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    from tests.web.test_console_layout_stability import _MEASURE, _REQUESTS

    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        _login_cookie(browser, service.origin)
        probe = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=_REQUESTS + "window.people = hold('/api/people/overview');",
        )
        _navigate(browser, "/people")
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=probe["identifier"])
        _evaluate(
            browser,
            _MEASURE
            + """
await wait(() => people.request && find('.ui-toolbar-body .ui-loading-dots'), '等待人物概览');
await settle(find('.console-route'));
const pagerControls = [...document.querySelectorAll(
  'select[aria-label="每页条数"], .ui-pager button:not([hidden]), .ui-pager-jump'
)].filter(node => node.getClientRects().length);
if (pagerControls.length !== 4) throw Error('人物首读缺少分页控件');
const check = track(...pagerControls);
people.resolve();
"""
            + PEOPLE_READY
            + """
await settle(find('.console-route'));
await check();
pagerControls.forEach(hit);
const selected = () => document.querySelector('[role=tab][aria-selected=true]')?.textContent;
if (!selected()?.startsWith('其他用户')) throw Error('默认未打开有数据的分类');
if (document.querySelectorAll('.ui-preview-card').length !== 12) throw Error('默认分页不正确');
(await wait(() => button('下一页'), '人物下一页')).click();
await wait(() => text('第 2 / 2 页') && document.querySelectorAll('.ui-preview-card').length === 2,
  '人物第二页');
""",
        )
        _navigate(browser, "/people?peopleTab=special", location="/people")
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('[role=tab][aria-selected=true]')?.textContent
  .startsWith('特别关心') && text('没有符合条件的人物'), '显式选择空分类');
if (document.querySelector('.ui-preview-card')) throw Error('空分类展示了其他人物');
if (text('可切换分类或调整搜索词')) throw Error('人物空分类重复提示搜索条件');
""",
        )


@pytest.mark.parametrize(
    ("width", "dark"), [(1280, False), (1280, True), (390, False), (390, True)]
)
def test_people_details_open_profiles_and_cached_routes_meet_budget(
    tmp_path: Path, built_console: None, width: int, dark: bool
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
    ):
        cache_clear_started = monotonic()
        browser.command("Network.clearBrowserCache")
        cache_clear_ms = (monotonic() - cache_clear_started) * 1000
        _login_cookie(browser, service.origin)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        theme = "dark" if dark else "light"
        probe = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=f"const expectedTheme = {json.dumps(theme)};" + PEOPLE_FIRST_PAINT,
        )
        assert not service.home_requested.is_set()
        _navigate(browser, "/#people", location="/people")
        assert service.home_requested.is_set()
        people_elapsed = cast(
            float,
            _evaluate(browser, "return await wait(() => window.peopleFirstPaint, '人际首屏可见');"),
        )
        cold_metrics = _evaluate(
            browser,
            """
const resourceTimings = performance.getEntriesByType('resource');
const reads = resourceTimings.filter(entry =>
  new URL(entry.name).origin === location.origin
  && new URL(entry.name).pathname === '/api/people/overview');
const requests = [];
for (const entry of resourceTimings) {
  const url = new URL(entry.name);
  if (url.origin !== location.origin) continue;
  const path = url.pathname;
  if (path === '/api/theme-packs/active') {
    requests.push({category: 'theme-pack', start: entry.startTime, end: entry.responseEnd});
  } else if (path === '/api/status') {
    requests.push({category: 'auth-status', start: entry.startTime, end: entry.responseEnd});
  } else if (path === '/api/people/overview') {
    requests.push({category: 'people-overview', start: entry.startTime, end: entry.responseEnd});
  } else if (path.startsWith('/console/assets/')) {
    const filename = path.slice(path.lastIndexOf('/') + 1);
    if (!/^[a-zA-Z0-9._-]+$/.test(filename)) continue;
    if (entry.initiatorType === 'script' && filename.endsWith('.js')) {
      requests.push({category: 'script', filename, start: entry.startTime, end: entry.responseEnd});
    } else if (entry.initiatorType === 'link' && filename.endsWith('.css')) {
      requests.push({category: 'stylesheet', filename, start: entry.startTime,
        end: entry.responseEnd});
    }
  }
}
const navigation = performance.getEntriesByType('navigation').map(entry => ({
  category: 'document', start: entry.startTime, end: entry.responseEnd,
  requestStart: entry.requestStart, responseStart: entry.responseStart,
  responseEnd: entry.responseEnd,
}));
return {phases: window.peopleFirstPaintPhases, navigation, requests,
  overviewReads: reads.map(entry => ({start: entry.startTime, end: entry.responseEnd}))};
""",
        )
        assert isinstance(cold_metrics, dict)
        cold_report = {
            "width": width,
            "dark": dark,
            "cacheClearMs": cache_clear_ms,
            "first": people_elapsed,
            **cold_metrics,
        }
        (tmp_path / "people-first-paint-metrics.json").write_text(
            json.dumps(cold_report), encoding="utf-8"
        )
        print(json.dumps(cold_report))
        assert people_elapsed <= 1000, f"{width}px 人际首屏 {people_elapsed:.1f} ms"
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=probe["identifier"])
        _evaluate(
            browser,
            PEOPLE_READY
            + r"if (profileReads.some(url => /resources\/profiles|people\/\d/.test(url))) "
            "throw Error('概览预读了详情或画像');",
        )
        people_image = tmp_path / f"people-{width}-{'dark' if dark else 'light'}.png"
        people_image.write_bytes(
            base64.b64decode(browser.command("Page.captureScreenshot")["data"])
        )
        _evaluate(browser, OPEN_PROFILES + PROFILES_READY)
        requests = cast(list[str], _evaluate(browser, "return profileReads;"))
        profile_request = next(url for url in requests if "/api/resources/profiles?" in url)
        assert "q=&" in profile_request and "include_versions=true" in profile_request
        assert not any("person_id=" in url for url in requests)
        _evaluate(
            browser,
            """
if (document.querySelector('dialog[open]')) throw Error('离页残留详情');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('画像横向溢出');
const oldLinks = [...document.querySelectorAll('nav a')].map(link => link.getAttribute('href'));
if (!oldLinks.includes('/memory')) throw Error('长期记忆入口消失');
if (!oldLinks.includes('/inbox') || oldLinks.includes('/legacy#inbox')) {
  throw Error('平台导航未迁移');
}
if (oldLinks.includes('/legacy#people')) throw Error('人际导航仍指向旧版');
""",
        )
        screenshot = tmp_path / f"profiles-{width}-{'dark' if dark else 'light'}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        metrics = cast(
            dict[str, object],
            _evaluate(
                browser,
                """
const samples = [];
const navigate = async (path, ready) => {
  const start = performance.now();
  let detailReady = null;
  if (path === '/people') link(path).click();
  else {
    document.querySelector('.ui-preview-name').click();
    const destination = await wait(() => document.querySelector('dialog[open] a'), '详情缓存');
    detailReady = performance.now();
    destination.click();
  }
  await wait(ready, path);
  const routeReady = performance.now();
  await new Promise(requestAnimationFrame);
  const frame = performance.now();
  samples.push({path, start, detailReady, routeReady, frame, duration: frame - start});
};
const peopleReady = () => heading('人际') && document.querySelector('.ui-preview-name');
const profilesReady = () => heading('维护人物画像') &&
  document.querySelectorAll('[aria-label=人物画像结果] .ui-preview-card').length === 12;
await navigate('/people', peopleReady);
await navigate('/memory/profiles', profilesReady);
const count = profileReads.length;
samples.length = 0;
const cacheStart = performance.now();
for (let index = 0; index < 10; index++) {
  await navigate('/people', peopleReady);
  await navigate('/memory/profiles', profilesReady);
}
const durations = samples.map(sample => sample.duration).sort((left, right) => left - right);
const resources = performance.getEntriesByType('resource').filter(entry =>
  entry.startTime >= cacheStart).map(entry => ({path: new URL(entry.name).pathname,
    start: entry.startTime, end: entry.responseEnd}));
return {p95: durations[Math.ceil(durations.length * .95) - 1],
  requests: profileReads.length - count, gets: profileReads.slice(count), samples, resources};
""",
            ),
        )
        report = {"width": width, "dark": dark, **metrics}
        (tmp_path / "people-cache-metrics.json").write_text(json.dumps(report), encoding="utf-8")
        print(json.dumps(report))
        cached_p95 = cast(float, metrics["p95"])
        assert metrics["requests"] == 0, "缓存切页额外读取人际、详情或画像"
        assert cached_p95 <= 300, f"{width}px 缓存往返 p95 {cached_p95:.1f} ms"
        _navigate(browser, "/memory/profiles")
        profiles_elapsed = cast(
            float, _evaluate(browser, PROFILES_VISIBLE + "return performance.now();")
        )
        assert profiles_elapsed <= 1000, f"{width}px 画像首屏 {profiles_elapsed:.1f} ms"
        _evaluate(browser, PROFILES_FOCUSED)
        print(
            f"{width}px dark={dark}: people {people_elapsed:.1f}ms; "
            f"profiles {profiles_elapsed:.1f}ms; "
            f"cached p95 {cached_p95:.1f}ms; screenshots {people_image}; {screenshot}"
        )


@pytest.mark.parametrize(
    ("path", "title"), [("/people", "人际"), ("/memory/profiles", "维护人物画像")]
)
def test_people_and_profiles_401_preserve_their_own_destination(
    tmp_path: Path, built_console: None, path: str, title: str
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _navigate(browser, path, location="/auth")
        _evaluate(
            browser,
            f"await wait(() => heading('登录 Aureus') && "
            f"new URLSearchParams(location.search).get('next') === '{path}', '首次认证目的地');",
        )
        _form(browser, GOOD)
        ready = PEOPLE_READY if path == "/people" else PROFILES_READY
        _evaluate(browser, ready)
        service.sessions.revoke_all()
        action = "刷新人物列表" if path == "/people" else "查询人物画像"
        _evaluate(
            browser,
            f"(await wait(() => document.querySelector('button[aria-label={action}]:enabled'), "
            f"'{action}')).click();",
        )
        _evaluate(
            browser,
            f"await wait(() => heading('登录 Aureus') && "
            f"new URLSearchParams(location.search).get('next') === '{path}', '401认证目的地');"
            "const privateNodes = '.ui-preview-card, dialog[open]';"
            "if (document.querySelector(privateNodes)) "
            "throw Error('失效后残留私人内容');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser, ready + f"if (location.pathname !== '{path}') throw Error('重登目的地错误');"
        )


@pytest.mark.parametrize("topic", ["resources", "resync"])
def test_profile_resource_frames_refresh_active_page_preserve_draft_and_stop_off_page(
    tmp_path: Path, built_console: None, topic: str
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, "/memory/profiles")
        _evaluate(browser, PROFILES_READY)
        deadline = NOW.timestamp() + 100
        service.people.publish_history(
            [
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key="live-profile",
                    subject_key="person-0",
                    account=("qq", "synthetic-0"),
                    name="合成实时画像",
                    summary="资源帧后的真实画像",
                    profile_version=3,
                    occurred_at=deadline,
                    expires_at=deadline + 3600,
                ),
            ]
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(browser, "await wait(() => text('资源帧后的真实画像'), '真实资源帧未刷新画像');")
        _evaluate(
            browser,
            """
const card = [...document.querySelectorAll('[aria-label=人物画像结果] .ui-preview-card')]
  .find(card => card.innerText.includes('资源帧后的真实画像'));
card.querySelector('button').click();
(await wait(() => button('检修画像'), '画像详情操作')).click();
const field = await wait(() => document.querySelectorAll('textarea')[1], '别名编辑器');
Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')
  .set.call(field, '资源更新时保留的草稿');
field.dispatchEvent(new Event('input', {bubbles:true}));
await sleep(16);
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => profileReads.length > readCount, '活动页面未后台刷新');
await sleep(100);
if (document.querySelectorAll('textarea')[1]?.value !== '资源更新时保留的草稿') {
  throw Error('资源事件抹掉编辑草稿');
}
if (!document.getElementById('console-wait-status').hidden) throw Error('后台刷新触发主动等待');
(await wait(() => document.querySelector('[aria-label=关闭编辑]'), '关闭编辑器')).click();
await wait(() => !document.querySelector('dialog[open]'), '关闭编辑器');
link('/people').click();
"""
            + PEOPLE_READY
            + "window.readCount = profileReadCount();",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReadCount() !== readCount) throw Error('离页仍读画像');
"""
            + OPEN_PROFILES
            + """
await wait(() => profileReadCount() > readCount, '重入未读失效缓存');
window.forbidProfiles = true;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => text('合成画像访问已撤回'), '403 未显示明确原因');
if (document.querySelector('[aria-label=人物画像结果] .ui-preview-card'))
  throw Error('403 保留旧画像');
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReads.length !== readCount) throw Error('撤权后自动重读');
const logout = await wait(() => document.querySelector('nav button[aria-label="退出登录"]:enabled'),
  '退出登录');
logout.click();
await wait(() => heading('登录 Aureus'), '退出登录');
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReads.length !== readCount) throw Error('退出后仍读画像');
""",
        )
