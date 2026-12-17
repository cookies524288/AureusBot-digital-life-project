"""用合成配置与独立 Chromium 验收控制台排版。"""

from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate, _wait_for_reload
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [390, 1600])
def test_layout_density_and_route_entrance(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        httpx.Client(base_url=origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "no-preference"}],
        )
        _navigate(browser, "/config")
        # 窄屏固定页面留白，选用三档都变化的可见区块间距验证密度。
        density_control = """
const densityControl = name => [...document.querySelectorAll('.cfg-appearance select')].find(
  field => field.getAttribute('aria-label') === name ||
    [...field.labels].some(label => label.textContent.trim() === name));
const readyDensity = () => {
  const field = densityControl('排版密度');
  return field && !field.closest('[inert]') && field;
};
const select = (field, value) => {
  field.value = value;
  field.dispatchEvent(new Event('change', { bubbles: true }));
};
const sampleGap = () => parseFloat(getComputedStyle(
  document.querySelector('.ui-layout-sample .ui-stack')).rowGap);
"""
        gaps = cast(
            list[float],
            _evaluate(
                browser,
                density_control
                + """
const field = await wait(readyDensity, '设置外观排版密度可选');
if (field.value !== 'comfortable') throw Error('新配置未采用舒适档');
const measure = async value => {
  select(field, value);
  await wait(() => document.documentElement.dataset.density === value, `应用排版 ${value}`);
  return sampleGap();
};
return [sampleGap(), await measure('compact'), await measure('spacious')];
""",
            ),
        )
        assert gaps == [12, 8, 16]
        assert fixture.config_writes == []
        browser.command("Page.reload")
        _wait_for_reload(browser)
        assert _evaluate(
            browser,
            density_control
            + """
const field = await wait(readyDensity, '刷新后的排版密度控件');
const preview = densityControl('预览密度');
select(preview, 'compact');
await wait(() => sampleGap() === 8, '画廊单独预览紧凑档');
const globalDensity = [field.value, document.documentElement.dataset.density];
select(preview, '');
await wait(() => sampleGap() === 16, '画廊重新跟随全局宽松档');
return globalDensity;
""",
        ) == ["spacious", "spacious"]

        routes = cast(
            list[dict[str, float]],
            _evaluate(
                browser,
                """
const metrics = node => {
  const {x, width} = node.getBoundingClientRect();
  return {x, width};
};
const route = document.querySelector('.console-route');
const viewport = route.parentElement;
const skeleton = document.querySelector('.console-route-skeleton');
const visit = async (path, width, bleed = false) => {
  link(path).click();
  await wait(() => location.pathname === path && route.dataset.page === path.slice(1)
    && route.inert && !route.hasAttribute('data-route-waiting')
    && route.getAnimations({subtree:true}).some(animation => animation.effect.getKeyframes()
      .some(frame => frame.filter?.includes('blur('))), `${path} 对焦入场`);
  if (!skeleton.hidden) throw Error(`${path} 入场时不应叠加骨架`);
  const entering = metrics(route.firstElementChild);
  await wait(() => !route.inert && skeleton.hidden
    && getComputedStyle(skeleton).display === 'none', `${path} 正文`);
  const layoutMatches = [route, skeleton].every(frame => frame.classList.contains('ui-page-frame')
    && frame.dataset.layoutWidth === width && (frame.dataset.layoutBleed === 'true') === bleed);
  if (!layoutMatches) {
    throw Error(`${path} 版心档位错误`);
  }
  const content = metrics(route.firstElementChild);
  if (Math.abs(content.x - entering.x) > 1 || Math.abs(content.width - entering.width) > 1) {
    throw Error(`${path} 入场前后正文错位 ${JSON.stringify({entering, content})}`);
  }
  if (bleed) {
    const title = metrics(route.querySelector('h1'));
    const inset = parseFloat(getComputedStyle(route.querySelector('h1').parentElement).paddingLeft);
    if (inset <= 0 || Math.abs(title.x - content.x - inset) > 1) {
      throw Error(`${path} 全宽标题错位 ${JSON.stringify({content, title, inset})}`);
    }
  }
  const outer = metrics(viewport);
  return {width: content.width, inset: content.x - outer.x, viewport: outer.width};
};
return [await visit('/timeline', 'full', true), await visit('/memory', 'wide'),
  await visit('/overview', 'standard')];
""",
            ),
        )
        full, wide, standard = routes
        assert full["inset"] == pytest.approx(0, abs=1)
        assert full["width"] == pytest.approx(full["viewport"], abs=1)
        if width == 1600:
            assert wide["width"] == pytest.approx(1400, abs=1)
            assert standard["width"] == pytest.approx(1280, abs=1)
        else:
            assert wide["inset"] == standard["inset"] == pytest.approx(16, abs=1)


@pytest.mark.parametrize("width", [390, 1600])
def test_scroll_edge_blur(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, _fixture, sessions),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _navigate(browser, "/config")
        _evaluate(
            browser,
            """
const checkEdge = async (scroller, content) => {
  await document.fonts.ready;
  const frame = scroller.parentElement;
  const edge = () => getComputedStyle(frame, '::before');
  const visible = () => {
    const style = edge();
    return style.content !== 'none' && style.display !== 'none' && Number(style.opacity) > 0
      && style.backdropFilter.includes('blur(');
  };
  if (scroller.scrollTop || visible()) throw Error('The first row should start clear');
  const {top, left, width} = scroller.getBoundingClientRect();
  const contentTop = content.getBoundingClientRect().top;
  const height = scroller.scrollHeight;
  scroller.scrollTo({top: 80, behavior: 'instant'});
  await wait(visible, 'Show the scroll edge blur');
  const style = edge();
  const edgeTop = frame.getBoundingClientRect().top + parseFloat(style.top);
  if (style.position !== 'absolute' || edgeTop !== top
      || !style.maskImage.includes('linear-gradient') || style.pointerEvents !== 'none'
      || !(parseFloat(style.height) > 0 && parseFloat(style.height) <= 48)) {
    throw Error('Expected a narrow, masked, pointer-transparent blur');
  }
  if (scroller.scrollHeight !== height || scroller.getBoundingClientRect().top !== top
      || content.getBoundingClientRect().top !== contentTop - 80) {
    throw Error('The blur displaced the scrolling content');
  }
  if (!content.contains(document.elementFromPoint(left + width / 2, top + 8))) {
    throw Error('The scrolling content is not reachable under the blur');
  }
  scroller.scrollTo({top: 0, behavior: 'instant'});
  await wait(() => !visible(), 'Clear the blur at the top');
};
const details = await wait(() => document.querySelector('.console-route:not([inert]) #cf-details'),
  'Settings ready');
await checkEdge(details, details.querySelector('.config-detail-stack'));
link('/overview').click();
const overview = await wait(() => document.querySelector(
  '.console-route:not([inert]) .console-overview-page:has(.ov-meta time)'
), 'Overview ready');
// Make the short synthetic overview overflow even on a wide screen.
overview.style.minHeight = '150vh';
await checkEdge(overview.closest('.console-route'), overview);
""",
        )
