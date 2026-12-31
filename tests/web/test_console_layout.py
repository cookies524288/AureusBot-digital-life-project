"""用合成配置与独立 Chromium 验收控制台排版。"""

from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.heartbeat.impulse_arbiter import ImpulseKind, LastImpulseSnapshot
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _navigate,
    _set_motion_preference,
    _wait_for_reload,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_gallery_browser import _close_gallery, _open_gallery
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_settings_directory_keyboard_and_return(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, sessions),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _navigate(browser, "/config")

        def press(key: str, key_code: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=key,
                    windowsVirtualKeyCode=key_code,
                )

        _evaluate(
            browser,
            """
const search = await wait(() => document.querySelector(
  '.console-route:not([inert]) #cf-search:enabled'), 'settings search');
const details = document.querySelector('#cf-details');
if (document.querySelectorAll('#cf-search').length !== 1 ||
    document.querySelectorAll('#cf-details').length !== 1 ||
    details.closest('.ui-page-frame')?.parentElement.closest('.ui-page-frame'))
  throw Error('Duplicate settings IDs or page frame');
search.focus();
""",
        )
        browser.command("Input.insertText", text="补图 匹配阈值")
        _evaluate(browser, "await wait(() => document.querySelector('[data-result]'), 'results');")
        press("ArrowDown", 40)
        assert browser.evaluate(
            "document.activeElement.querySelector('code').textContent === "
            "'heartbeat.qq_emoji_followup_threshold'"
        )
        press("Escape", 27)
        _evaluate(
            browser,
            "await wait(() => document.activeElement.id === 'cf-search' && "
            "!document.activeElement.value, 'search cleared');",
        )
        browser.command("Input.insertText", text="补图 匹配阈值")
        _evaluate(browser, "await wait(() => document.querySelector('[data-result]'), 'results');")
        press("Enter", 13)
        _evaluate(
            browser,
            """
await wait(() => document.activeElement.id ===
  'config-setting-heartbeat.qq_emoji_followup_threshold', 'focus advanced field');
const details = document.querySelector('#cf-details');
const active = document.activeElement.getBoundingClientRect();
const view = details.getBoundingClientRect();
if (active.top < view.top || active.bottom > view.bottom || active.right > view.right + 1)
  throw Error('Located field clipped');
// 长分区返回短分区时保留阅读位置，主动滚回顶部后再释放留白。
const settled = () => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
details.scrollTo({top: details.scrollHeight, behavior: 'instant'});
await settled();
const position = details.scrollTop;
if (position <= 0) throw Error('未滚动到搜索所在分区下方');
button('返回基础设置').click();
await wait(() => details.querySelector('section[aria-label=基础设置]') &&
  button('基础设置')?.getAttribute('aria-current') === 'true', 'return to first section');
await settled();
if (Math.abs(details.scrollTop - position) > 1) throw Error('返回基础设置时阅读位置跳动');
details.scrollTo({top: 0, behavior: 'instant'});
await settled();
if (details.scrollTop !== 0) throw Error('基础设置无法滚回顶部');
if (details.scrollWidth > details.clientWidth + 1) throw Error('Settings overflow');
""",
        )
        assert fixture.config_writes == []


@pytest.mark.parametrize("width", [390, 1560])
def test_sidebar_pages_match_models_frame(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, sessions),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        # Match the running defaults so the synthetic file has no pending restart notice.
        assert fixture.service is not None
        fixture.service.paths.runtime_config_file.write_text("", encoding="utf-8")
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/models")
        _evaluate(
            browser,
            """
const measure = async path => {
  if (location.pathname !== path) link(path).click();
  const title = await wait(() => location.pathname === path && document.querySelector(
    `.console-route[data-page="${path.slice(1)}"]:not([inert]):not([data-route-waiting]) h1`
  ), path);
  await document.fonts.ready;
  await new Promise(requestAnimationFrame);
  const frame = title.closest('.console-route');
  const header = title.closest('.ui-page-header');
  if (!header || frame.scrollWidth > frame.clientWidth + 1) throw Error(path + ' invalid frame');
  const {x, y, height} = title.getBoundingClientRect();
  const {fontSize, fontWeight, lineHeight} = getComputedStyle(title);
  const {left, right, bottom} = header.getBoundingClientRect();
  const divider = getComputedStyle(header, '::after');
  if (divider.content === 'none' || divider.backgroundImage === 'none')
    throw Error(path + ' missing header divider');
  const {paddingTop, paddingRight, paddingBottom, paddingLeft} = getComputedStyle(frame);
  // Narrow headers may wrap actions onto another row without displacing the title.
  return {x, y, height, fontSize, fontWeight, lineHeight, left, right, dividerWidth: divider.width,
    dividerY: innerWidth > 820 ? bottom - parseFloat(divider.bottom) : null,
    paddingTop, paddingRight, paddingBottom, paddingLeft};
};
const models = await measure('/models');
if (models.fontSize !== '24px' || models.fontWeight !== '600' ||
    models.paddingBottom !== (innerWidth > 820 ? '28px' : '18px'))
  throw Error('Unexpected Models reference ' + JSON.stringify(models));
for (const path of ['/overview', '/chat', '/monitor', '/timeline', '/inbox', '/people',
    '/learning', '/memory', '/plugins', '/data-management', '/persona', '/organs',
    '/keys', '/prompts', '/config']) {
  const current = await measure(path);
  for (const key of Object.keys(models)) {
    if (models[key] !== current[key])
      throw Error(`${path} ${key}=${current[key]}, expected ${models[key]} from Models`);
  }
  if (path === '/config') {
    const fields = await wait(() => document.querySelector(
      '#cf-details:has(> fieldset:enabled)'), 'settings');
    const frame = fields.closest('.console-route');
    const directory = frame.querySelector('.config-sidebar').getBoundingClientRect();
    const bottom = frame.getBoundingClientRect().bottom - parseFloat(models.paddingBottom);
    // 底卡与页面内容下缘对齐，滚动区铺满卡片内侧。
    const editor = fields.getBoundingClientRect();
    const card = fields.closest('.cfg-detail-card');
    const contentBottom = card.getBoundingClientRect().bottom;
    const border = parseFloat(getComputedStyle(card).borderBottomWidth);
    if (Math.abs(contentBottom - bottom) > 1 ||
        Math.abs(editor.bottom + border - bottom) > 1 ||
        (innerWidth > 820 && Math.abs(directory.bottom - bottom) > 1) ||
        (innerWidth <= 820 && directory.bottom > editor.top))
      throw Error(`Settings: directory=${directory.bottom} editor=${contentBottom} want=${bottom}`);
  }
}
""",
        )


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
const densityControl = name =>
  [...document.querySelectorAll('[aria-label=外观与材质] select, .ui-gallery select')].find(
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
"""
        gaps = cast(
            list[float],
            _evaluate(
                browser,
                density_control
                + """
const field = await wait(readyDensity, '设置外观排版密度可选');
const appearance = field.closest('[aria-label=外观与材质]');
const sampleGap = () => parseFloat(getComputedStyle(appearance).rowGap);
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
        _open_gallery(browser)
        assert _evaluate(
            browser,
            density_control
            + """
const field = await wait(readyDensity, '刷新后的排版密度控件');
const sampleGap = () => parseFloat(getComputedStyle(
  document.querySelector('.ui-layout-sample .ui-stack')).rowGap);
if (sampleGap() !== 16 || field.value !== 'spacious') throw Error('未恢复宽松档');
const preview = densityControl('预览密度');
select(preview, 'compact');
await wait(() => sampleGap() === 8, '画廊单独预览紧凑档');
const globalDensity = [field.value, document.documentElement.dataset.density];
select(preview, '');
await wait(() => sampleGap() === 16, '画廊重新跟随全局宽松档');
return globalDensity;
""",
        ) == ["spacious", "spacious"]
        _close_gallery(browser)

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
const visit = async path => {
  link(path).click();
  // 切页时标题对焦与操作同时开始，正文应在动画结束后仍保持相同宽度。
  const entrance = () => route.querySelector('h1')?.getAnimations().find(animation =>
    animation.effect.getKeyframes().some(frame => frame.filter?.includes('blur(')));
  await wait(() => location.pathname === path && route.dataset.page === path.slice(1)
    && !route.inert && !route.hasAttribute('data-route-waiting') && entrance(), `${path} 对焦入场`);
  if (viewport.querySelector('.console-route-skeleton')) throw Error(`${path} 入场时不应叠加骨架`);
  const entering = metrics(route.firstElementChild);
  await wait(() => !route.inert && !entrance(), `${path} 正文`);
  const layoutMatches = route.classList.contains('ui-page-frame')
    && route.dataset.layoutWidth === 'wide' && route.dataset.layoutBleed !== 'true';
  if (!layoutMatches) {
    throw Error(`${path} 版心档位错误`);
  }
  const content = metrics(route.firstElementChild);
  if (Math.abs(content.x - entering.x) > 1 || Math.abs(content.width - entering.width) > 1) {
    throw Error(`${path} 入场前后正文错位 ${JSON.stringify({entering, content})}`);
  }
  const title = metrics(route.querySelector('h1'));
  if (Math.abs(title.x - content.x) > 1)
    throw Error(`${path} 标题错位 ${JSON.stringify({content, title})}`);
  const outer = metrics(viewport);
  return {width: content.width, inset: content.x - outer.x};
};
return [await visit('/models'), await visit('/timeline'), await visit('/memory'),
  await visit('/overview')];
""",
            ),
        )
        models, *others = routes
        for route in others:
            assert route == pytest.approx(models, abs=1)
        if width == 1600:
            assert models["width"] == pytest.approx(1400, abs=1)
        else:
            assert models["inset"] == pytest.approx(16, abs=1)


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
  '.console-route:not([inert]) [aria-labelledby="console-overview-title"]:has(time)'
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
  '.console-route:not([inert]) .ui-packed-grid:has([aria-label="自主活动"])'
), 'Overview board with impulse panel');
if (document.querySelector('.ov-cols')) throw Error('Legacy .ov-cols wrapper should be removed');
const impulse = board.querySelector(':scope > [aria-label="自主活动"]');
if (!impulse) throw Error('ImpulsePanel must be a direct child of .ui-packed-grid');
const links = document.querySelector('nav[aria-label="常用页面"]');
if (links?.querySelectorAll('a').length !== 4 || board.contains(links))
  throw Error('Missing dashboard footer shortcuts');
const checkFooter = () => {{
  const footer = links.getBoundingClientRect();
  const grid = board.getBoundingClientRect();
  if (footer.top < grid.bottom - 1 || Math.abs(footer.width - grid.width) > 1 ||
      Math.abs(footer.left - grid.left) > 1)
    throw Error('Shortcuts must span the full width below all cards');
}};

const snapshotCards = () => [...board.children].filter(el => !el.hidden\
 && getComputedStyle(el).display !== 'none')
  .map(el => {{
    const rect = el.getBoundingClientRect();
    return {{
      el,
      className: el.className,
      col: el.style.getPropertyValue('--packed-col'),
      rowStart: el.style.getPropertyValue('--packed-row-start'),
      rowSpan: el.style.getPropertyValue('--packed-row-span'),
      left: rect.left,
      top: rect.top,
      bottom: rect.bottom,
      height: rect.height,
    }};
  }});

const checkMasonry = async (gap) => {{
  // 网格坐标先更新，等卡片移到目标位置后再测量屏幕间距。
  await wait(() => [...board.children].every(card => !card.getAnimations().some(
    motion => Number.isFinite(motion.effect.getComputedTiming().endTime)
  )), '卡片完成重排');
  const cards = snapshotCards();
  const byCol = new Map();
  const bottoms = [0, 0];
  for (const card of cards) {{
    if (!card.col || !card.rowStart || !card.rowSpan) {{
      throw Error(`Missing masonry placement on ${{card.className}}`);
    }}
    if (!byCol.has(card.col)) byCol.set(card.col, []);
    byCol.get(card.col).push(card);
    const shorter = bottoms[0] <= bottoms[1] ? 0 : 1;
    if (+card.col !== shorter + 1)
      throw Error('Wrong column for ' + card.el.ariaLabel + ': ' + card.col);
    bottoms[shorter] += card.el.offsetHeight + gap;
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
  checkFooter();
  return cards;
}};

const appendCard = async () => {{
  const before = snapshotCards();
  const extra = document.createElement('article');
  extra.className = 'ui-dashboard-tile';
  extra.innerHTML = '<div class="ui-tile"><h2>合成扩展卡片</h2><p>自动排版测试内容。</p></div>';
  board.appendChild(extra);
  if ({width} > 640)
    await wait(() => extra.style.getPropertyValue('--packed-col'), 'Appended card auto-packed');
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const extraRect = extra.getBoundingClientRect();
  for (const card of before) {{
    const rect = card.el.getBoundingClientRect();
    if (Math.abs(rect.top - card.top) > 1 || Math.abs(rect.left - card.left) > 1)
      throw Error('Existing card moved during append: ' + card.el.ariaLabel);
    if (rect.left < extraRect.right && rect.right > extraRect.left &&
        rect.top < extraRect.bottom && rect.bottom > extraRect.top)
      throw Error('Appended card overlaps ' + card.el.ariaLabel);
  }}
}};

await document.fonts.ready;
if ({width} > 640) {{
  // The timeline can resize the recent activity card after the snapshot places the impulse panel.
  await wait(() => {{
    const recent = board.querySelector('article:has([aria-label="刷新最近动态"]:enabled)');
    return board.dataset.layout === 'masonry' && impulse.style.getPropertyValue('--packed-col')
      && recent && +recent.style.getPropertyValue('--packed-row-span') === recent.offsetHeight;
  }}, 'Impulse and recent activity cards placed in masonry');
  const gap = Math.round(parseFloat(getComputedStyle(board).columnGap) || 0);
  const initial = await checkMasonry(gap);
  // Grow the shorter of the first two cards enough to force the third into the other column.
  const third = initial[2];
  const shorter = initial[+third.col - 1].el;
  shorter.style.minHeight = Math.max(initial[0].height, initial[1].height) + 100 + 'px';
  await wait(() => third.el.style.getPropertyValue('--packed-col') !== third.col,
    'Previous assignments released after a height change');
  await checkMasonry(gap);
  shorter.style.removeProperty('min-height');
  await wait(() => third.el.style.getPropertyValue('--packed-col') === third.col,
    'Original arrangement restored');
  await checkMasonry(gap);

  await appendCard();
  const afterAppend = await checkMasonry(gap);

  const summary = board.querySelector('[aria-label="状态摘要"] details > summary');
  if (summary) {{
    summary.click();
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    await checkMasonry(gap);
  }}
  return {{ layout: board.dataset.layout, count: afterAppend.length }};
}}

if (board.dataset.layout === 'masonry') throw Error('Single-column mode should not set masonry');
await appendCard();
checkFooter();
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
