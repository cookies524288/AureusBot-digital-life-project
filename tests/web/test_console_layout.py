"""用合成配置与独立 Chromium 验收控制台排版。"""

from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.heartbeat.impulse_arbiter import ImpulseKind, LastImpulseSnapshot
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate, _wait_for_reload
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD, NOW, FakeHeartbeat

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


@pytest.mark.parametrize("width", [390, 1600])
def test_overview_unified_masonry_layout(
    tmp_path: Path, built_console: None, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    loops: list[dict[str, object]] = [
        {
            "id": 1,
            "title": "工具隐藏能力的系统化探测方法",
            "kind": "personal",
            "passion": 0.78,
            "due_at": None,
        },
        {
            "id": 2,
            "title": "LLM移植屎山问题是否有可行拆解思路",
            "kind": "personal",
            "passion": 0.59,
            "due_at": None,
        },
    ]
    impulse = LastImpulseSnapshot(
        ImpulseKind.THOUGHT,
        "推进未完之事",
        0.78,
        ImpulseKind.REMINISCE,
        NOW,
        "对这件事仍有兴致",
    )

    async def idle_choices_snapshot(
        _self: FakeHeartbeat,
    ) -> tuple[list[dict[str, object]], LastImpulseSnapshot]:
        return loops, impulse

    monkeypatch.setattr(
        FakeHeartbeat, "idle_choices_snapshot", idle_choices_snapshot, raising=False
    )

    with (
        app_fixture(tmp_path) as (origin, _fixture, sessions),
        _console_browser(tmp_path / "chrome", origin, width, 900) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _navigate(browser, "/overview")
        result = cast(
            dict[str, object],
            _evaluate(
                browser,
                f"""
const board = await wait(() => document.querySelector(
  '.console-route:not([inert]) .ov-board:has(.impulse-panel)'
), 'Overview board with impulse panel');
if (document.querySelector('.ov-cols')) throw Error('Legacy .ov-cols wrapper should be removed');
const impulse = board.querySelector(':scope > .impulse-panel');
if (!impulse) throw Error('ImpulsePanel must be a direct child of .ov-board');

const snapshotCards = () => [...board.children].filter(el => !el.hidden\
 && getComputedStyle(el).display !== 'none')
  .map(el => {{
    const rect = el.getBoundingClientRect();
    return {{
      el,
      className: el.className,
      col: el.style.getPropertyValue('--ov-col'),
      rowStart: el.style.getPropertyValue('--ov-row-start'),
      rowSpan: el.style.getPropertyValue('--ov-row-span'),
      left: rect.left,
      top: rect.top,
      bottom: rect.bottom,
      height: rect.height,
    }};
  }});

const checkMasonry = (gap) => {{
  const cards = snapshotCards();
  const byCol = new Map();
  for (const card of cards) {{
    if (!card.col || !card.rowStart || !card.rowSpan) {{
      throw Error(`Missing masonry placement on ${{card.className}}`);
    }}
    if (!byCol.has(card.col)) byCol.set(card.col, []);
    byCol.get(card.col).push(card);
  }}
  for (const [col, items] of byCol.entries()) {{
    items.sort((a, b) => a.top - b.top);
    for (let i = 1; i < items.length; i++) {{
      const prev = items[i - 1];
      const curr = items[i];
      if (curr.top < prev.bottom - 1) {{
        throw Error(`Column ${{col}} overlap between ${{prev.className}} and ${{curr.className}}`);
      }}
      const actualGap = curr.top - prev.bottom;
      if (Math.abs(actualGap - gap) > 3) {{
        throw Error(`Column ${{col}} gap mismatch: expected ~${{gap}}, got ${{actualGap}}`);
      }}
    }}
  }}
  return cards;
}};

if ({width} > 640) {{
  // The timeline can resize the recent activity card after the snapshot places the impulse panel.
  await wait(() => {{
    const recent = board.querySelector('.ov-slot:has([aria-label="刷新最近动态"]:enabled)');
    return board.dataset.layout === 'masonry' && impulse.style.getPropertyValue('--ov-col') !== ''
      && recent && Number(recent.style.getPropertyValue('--ov-row-span')) === recent.offsetHeight;
  }}, 'Impulse and recent activity cards placed in masonry');
  const gap = Math.round(parseFloat(getComputedStyle(board).columnGap) || 0);
  checkMasonry(gap);

  // Dynamically append a new card to verify future cards auto-pack into the shorter column.
  const extra = document.createElement('article');
  extra.className = 'ov-slot ov-test-extra';
  extra.innerHTML = '<div class="ov-face"><h2 class="ov-label">合成扩展卡片</h2>\
<p>自动排版测试内容。</p></div>';
  board.appendChild(extra);
  await wait(() => extra.style.getPropertyValue('--ov-col') !== '', 'Appended card auto-packed');
  const afterAppend = checkMasonry(gap);
  const extraRect = extra.getBoundingClientRect();
  const linksRect = document.querySelector('nav.ov-links').getBoundingClientRect();
  if (extraRect.bottom > linksRect.top + 1) {{
    throw Error('Appended card overlaps footer links');
  }}

  const summary = board.querySelector('.ov-state details > summary');
  if (summary) {{
    summary.click();
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    await new Promise(resolve => setTimeout(resolve, 350));
    checkMasonry(gap);
  }}
  return {{ layout: board.dataset.layout, count: afterAppend.length }};
}}

if (board.dataset.layout === 'masonry') throw Error('Single-column mode should not set masonry');
const mobileCards = snapshotCards();
const firstLeft = mobileCards[0].left;
for (let i = 0; i < mobileCards.length; i++) {{
  if (Math.abs(mobileCards[i].left - firstLeft) > 1) {{
    throw Error(`Mobile card ${{i}} is not aligned to single column`);
  }}
  if (i > 0 && mobileCards[i].top < mobileCards[i - 1].bottom - 1) {{
    throw Error(`Mobile cards overlap at index ${{i}}`);
  }}
}}
return {{ layout: 'single', count: mobileCards.length }};
""",
            ),
        )
        if width > 640:
            assert result["layout"] == "masonry"
        else:
            assert result["layout"] == "single"
