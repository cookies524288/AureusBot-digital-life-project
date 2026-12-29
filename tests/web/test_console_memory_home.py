"""用合成资料和真实回环 API 验证长期记忆主页的完整新壳入口。"""

from base64 import b64decode
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import INPUT, _seed
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
TRACE = """
window.memoryCalls = [];
window.memoryStatus = 0;
const memoryFetch = window.fetch;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (!url.pathname.startsWith('/api/')) return memoryFetch(input, options);
  const call = {path:url.pathname, search:url.search, method:options?.method ?? 'GET', done:false};
  memoryCalls.push(call);
  try {
    if (url.pathname === '/api/resources/memory' && call.method === 'GET' && memoryStatus)
      return Response.json({detail:`合成主页错误 ${memoryStatus}`}, {status:memoryStatus});
    return await memoryFetch(input, options);
  } finally { call.done = true; }
};
"""
CONTROLS = """
const home = () => heading('长期记忆') && text('段落原文 00');
const mainLink = path => document.querySelector(`main a[href="${path}"]`);
const paint = () => new Promise(resolve => {
  requestAnimationFrame(() => requestAnimationFrame(resolve));
});
const idle = async () => {
  await wait(() => memoryCalls.every(call => call.done), '请求完成'); await paint();
};
const reads = () => memoryCalls.filter(call => call.method === 'GET');
const directoryReads = () => reads().filter(call => call.path === '/api/resources/memory').length;
"""


@pytest.mark.parametrize("width", [390, 1280])
def test_console_memory_home_real_shell_initial_read_destinations_and_cached_switches(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Network.setCacheDisabled", cacheDisabled=True)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=TRACE)
        _navigate(browser, "/#memory", location="/memory")
        _evaluate(
            browser,
            CONTROLS
            + """
await wait(home, '旧书签进入主页');
link('/overview').click();
const theme = await wait(() => {
  const toggle = document.querySelector('button[aria-label="深色主题"]');
  return location.pathname === '/overview' && toggle && !toggle.closest('[inert]') && toggle;
}, '总览主题按钮');
if (theme.getAttribute('aria-pressed') !== 'true') theme.click();
if (document.documentElement.dataset.theme !== 'dark') throw Error('深色主题未启用');
""",
        )
        cold = []
        for _ in range(5):
            _navigate(browser, "/memory")
            elapsed = _evaluate(
                browser,
                CONTROLS
                + """
await wait(home, '首页首次文字查询'); await paint();
const elapsed = performance.now();
const resourceReads = memoryCalls.filter(call => call.path.startsWith('/api/resources/'));
if (resourceReads.length !== 1 || resourceReads[0].path !== '/api/resources/memory')
  throw Error(`首页读取范围: ${JSON.stringify(resourceReads)}`);
const query = new URLSearchParams(resourceReads[0].search);
if (query.get('q') !== '' || query.get('offset') !== '0' || query.get('recall') !== 'enabled')
  throw Error('首次查询参数');
if (document.querySelectorAll('main h1').length !== 1 || document.querySelector('iframe'))
  throw Error('主页标题层级或离屏工作台');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('主页横向溢出');
if (document.documentElement.dataset.theme !== 'dark') throw Error('刷新丢失暗色主题');
return elapsed;
""",
            )
            assert isinstance(elapsed, (int, float)) and elapsed <= 1000
            cold.append(elapsed)
        screenshot = browser.command("Page.captureScreenshot", format="png")
        (tmp_path / f"memory-home-{width}-dark.png").write_bytes(b64decode(screenshot["data"]))
        _evaluate(
            browser,
            CONTROLS
            + """
const initialReads = reads().length;
const targets = {
  图片记忆:'/memory/images', 记忆流:'/memory/flow',
  文字记忆:'/memory/text',
  人物画像:'/memory/profiles', 关系图:'/memory/graph',
};
const checkNavigation = expected => {
  const header = document.querySelector('main .ui-workbench-header');
  const links = [...header.querySelectorAll('nav a')];
  const current = header.querySelectorAll('[aria-current="page"]');
  const title = header.querySelector('h1');
  if (title?.textContent !== '长期记忆' || title.children.length || title.tabIndex >= 0 ||
      title.closest('a, button, [role=link], [role=button]'))
    throw Error('长期记忆标题应为静态文字');
  if (current.length !== 1 || current[0].pathname !== expected)
    throw Error(`当前入口不唯一或错误 ${expected}`);
  if (links.length !== 5 || Object.entries(targets).some(([label, path]) =>
    !links.some(link => link.pathname === path && link.innerText === label))) {
    throw Error(`子页入口缺失 ${expected}`);
  }
  const rows = new Set(links.map(link => link.offsetTop));
  const narrow = innerWidth < 640;
  if (rows.size !== (narrow ? 2 : 1) || links.some(link =>
    link.offsetHeight < (narrow ? 44 : 36) ||
    link.getBoundingClientRect().right > innerWidth + 1)) {
    throw Error(`导航换行、触控尺寸或横向溢出 ${expected}`);
  }
};
checkNavigation('/memory/text');
if (['transfer', 'inspection', 'operations'].some(page =>
  document.querySelector('main a[href="/memory/' + page + '"]')))
  throw Error('仍显示旧入口');
for (const [title, path] of Object.entries(targets)) {
  const anchor = mainLink(path);
  if (anchor?.textContent !== title) throw Error(`主页入口 ${title}`);
  anchor.focus(); anchor.dispatchEvent(new MouseEvent('mouseover', {bubbles:true}));
}
await sleep(350);
if (reads().length !== initialReads) throw Error('悬停或聚焦预取未打开子页');
for (const path of ['/chat', '/people', '/monitor', '/inbox', '/config',
  '/persona', '/keys', '/prompts', '/models', '/organs', '/learning']) {
  if (!link(path)) throw Error(`已迁入口或未迁回退丢失 ${path}`);
}
const headings = {'/memory/images':'图片记忆', '/memory/flow':'记忆流',
  '/memory/text':'文字记忆', '/memory/profiles':'维护人物画像', '/memory/graph':'关系图'};
for (const [path, title] of Object.entries(headings)) {
  mainLink(path).click();
  await wait(() => location.pathname === path && heading(title), `打开 ${title}`);
  await idle();
  checkNavigation(path);
  if (path === '/memory/text' || path === '/memory/profiles') {
    await wait(() => document.activeElement.type === 'search', `聚焦 ${title}`);
  }
  document.querySelector('main h1').click(); await paint();
  if (location.pathname !== path || !heading(title)) throw Error(`点击标题离开 ${title}`);
  link('/memory').click();
  await wait(() => location.pathname === '/memory' && home(), '侧栏返回主页');
  await idle();
}
mainLink('/memory/profiles').click();
await wait(() => heading('维护人物画像'), '历史返回前的子页');
history.back(); await wait(home, '浏览器历史返回主页'); await idle();
document.querySelector('main a[href="/memory/text"]').click();
await wait(() => location.pathname === '/memory/text' && document.activeElement.type === 'search',
  '检修维护聚焦');
link('/memory').click(); await wait(home, '回到主页'); await idle();
window.memoryCacheStart = reads().length;
""",
        )
        cached = _evaluate(
            browser,
            CONTROLS
            + """
const samples = [];
for (let index = 0; index < 20; index++) {
  mainLink('/memory/text').click();
  await wait(() => location.pathname === '/memory/text' && document.activeElement.type === 'search',
    '缓存文字子页');
  const start = performance.now();
  link('/memory').click(); await wait(home, '缓存主页'); await paint();
  samples.push(performance.now() - start);
}
await idle();
if (reads().length !== memoryCacheStart)
  throw Error(`缓存往返额外 GET: ${JSON.stringify(reads().slice(memoryCacheStart))}`);
return samples.sort((left, right) => left - right)[18];
""",
        )
        assert isinstance(cached, (int, float)) and cached <= 300
        _navigate(browser, "/#images", location="/memory/images")
        _evaluate(browser, "await wait(() => heading('图片记忆'), '旧图片书签精确目的地');")
        print(
            f"记忆主页 {width}px：5 次冷首屏 {cold} ms；"
            f"20 次缓存往返 p95 {cached:.1f} ms，额外 GET 0"
        )


@pytest.mark.parametrize("width", [390, 1280])
def test_memory_switch_keeps_header_and_animates_only_the_panel(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
    ):
        _seed(service)
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        _set_motion_preference(browser, reduced=False)
        _navigate(browser, "/memory")
        _evaluate(
            browser,
            CONTROLS
            + """
const route = await wait(() => home() && document.querySelector('.console-route:not([inert])'),
  'memory entrance complete');
await document.fonts.ready;
const header = route.querySelector('.ui-workbench-header');
const title = header.querySelector('h1');
const nav = header.querySelector('nav');
const indicator = nav.querySelector('.ui-tab-indicator');
const top = nav.getBoundingClientRect().top;
if (top < title.closest('.ui-page-header').getBoundingClientRect().bottom)
  throw Error('Memory links must be below the title and divider');
const aligned = path => {
  const selected = nav.querySelector('a[aria-current=page]');
  if (selected?.pathname !== path) return false;
  const a = selected.getBoundingClientRect(), b = indicator.getBoundingClientRect();
  return b.width > 0 && ['left', 'top', 'width', 'height'].every(k => Math.abs(a[k] - b[k]) < 1);
};
await wait(() => aligned('/memory/text'), 'initial indicator');
// Observe transient hiding too, even if a fast cached route finishes in a single frame.
let interrupted = false, moved = false, revealed = false;
new MutationObserver(() => { interrupted = true; }).observe(route, {
  attributeFilter: ['inert', 'data-route-waiting']
});
indicator.addEventListener('transitionrun', event => {
  if (event.propertyName === 'transform') moved = true;
});
route.addEventListener('animationstart', event => {
  if (event.animationName === 'motion-tab-reveal' &&
      event.target.closest('.ui-tab-panel[data-scrollable]')) revealed = true;
});
mainLink('/memory/flow').click();
await wait(() => moved && revealed && aligned('/memory/flow'), 'indicator slide and panel reveal');
mainLink('/memory/images').click();
await wait(() => location.pathname === '/memory/images' && heading('图片记忆'), 'first switch');
mainLink('/memory/text').click();
await wait(() => location.pathname === '/memory/text' && home(), 'interrupt switch');
history.back();
await wait(() => location.pathname === '/memory/images' && aligned('/memory/images') &&
  document.querySelector('.ui-media-grid[data-size] .ui-media-card'),
  'history restores the active panel');
if (interrupted || ![title, nav, indicator].every(node => route.contains(node)) ||
    Math.abs(nav.getBoundingClientRect().top - top) > 1 ||
    getComputedStyle(title).visibility !== 'visible')
  throw Error('Switching memory panels interrupted the heading or navigation');
""",
        )
        _set_motion_preference(browser, reduced=True)
        _evaluate(
            browser,
            CONTROLS
            + """
const indicator = document.querySelector('nav[aria-label=长期记忆工作台] .ui-tab-indicator');
mainLink('/memory/text').click();
await wait(() => location.pathname === '/memory/text' && home(), 'reduced motion text panel');
await paint();
const panel = document.querySelector('.ui-tab-panel[data-scrollable]');
if (!indicator.isConnected || indicator.getAnimations().length ||
    panel.getAnimations({subtree:true}).some(a => a.animationName === 'motion-tab-reveal'))
  throw Error('Reduced motion must switch the indicator and panel immediately');
""",
        )


def test_memory_short_screen_keyboard_reaches_directory_and_pager(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 375, 480) as browser,
    ):
        _seed(service)
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        _navigate(browser, "/memory/text")
        _evaluate(
            browser,
            CONTROLS
            + """
const search = await wait(() => home() && document.querySelector('input[type=search]')
  && document.activeElement.type === 'search' && document.activeElement, '短屏聚焦搜索');
const focus = async target => {
  target.focus();
  await paint();
  const box = target.getBoundingClientRect();
  const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
  if (document.activeElement !== target || !target.contains(hit))
    throw Error('不可聚焦或遮挡 ' + target.outerHTML.slice(0, 100));
};
await focus(search);
const list = document.querySelector('[aria-label=文字记忆结果]');
if (list.clientHeight < 80) throw Error('目录空间不足');
await focus(list.querySelector('button[aria-haspopup=dialog]'));
await focus(button('下一页'));
button('下一页').click();
await wait(() => text('第 2 / 2 页'), '短屏下一页');
await focus(button('上一页'));
await focus(search);
if (document.documentElement.scrollWidth > innerWidth + 1 ||
    list.scrollWidth > list.clientWidth + 1)
  throw Error('短屏横向溢出');
""",
        )


@pytest.mark.parametrize("width", [390, 1280])
def test_console_memory_home_filters_live_denial_and_exact_login_return(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=TRACE)
        _navigate(browser, "/memory", location="/auth")
        _evaluate(
            browser,
            "if (new URLSearchParams(location.search).get('next') !== '/memory')"
            " throw Error('首次登录目的地');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + INPUT
            + """
await wait(home, '登录回主页');
fill(search(), '合成锚点查询草稿'); await paint();
document.querySelector('main h1').click(); await paint();
if (location.pathname !== '/memory' || search().value !== '合成锚点查询草稿')
  throw Error('点击标题改变了主页或查询草稿');
fill(search(), ''); await paint();
row('段落原文 00').querySelector('button').click();
(await wait(() => button('图谱'), '主页详情图谱入口')).click();
await wait(() => location.pathname === '/memory/graph' && heading('关系图') &&
  document.querySelector('input[type=search]')?.value === '合成段落', '主页详情原关键词交接');
if (location.href.includes(encodeURIComponent('合成段落')) ||
    JSON.stringify(history.state).includes('合成段落')) throw Error('详情词写入网址或历史');
button('返回文字记忆').click();
await wait(() => location.pathname === '/memory/text' && heading('文字记忆'), '详情图谱返回文字');
link('/memory').click(); await wait(home, '详情链返回主页');
const pageStatus = () => document.querySelector(
  'form[aria-label="文字记忆分页"] [role=status]')?.textContent ?? '';
if (!/^第 1 [/] [2-9][0-9]* 页$/.test(pageStatus())) throw Error(`主页分页数量 ${pageStatus()}`);
// 懒加载路由在首屏后还会挂载一次；等它稳定再翻页，避免这一次挂载把页码重置。
await sleep(1000);
document.querySelector('form[aria-label="文字记忆分页"] button:last-of-type').click();
await wait(() => pageStatus().startsWith('第 2 /'), '主页分页');
fill(document.querySelector('[inputmode=numeric]'), '1'); await paint();
document.querySelector('[inputmode=numeric]').form.requestSubmit();
await wait(() => pageStatus().startsWith('第 1 /') && home(), '页码返回');
fill(search(), '段落原文 15'); await paint();
document.querySelector('button[aria-label=查询文字记忆]:enabled').click();
await wait(() => rows().length === 1 && row('段落原文 15'), '主页搜索');
fill(search(), '合成不匹配搜索'); await paint();
document.querySelector('button[aria-label=查询文字记忆]:enabled').click();
await wait(() => !rows().length && text('没有符合条件的文字记忆'), '主页空态');
fill(search(), ''); await paint();
document.querySelector('button[aria-label=查询文字记忆]:enabled').click();
await wait(home, '清空搜索');
window.memoryStatus = 500;
document.querySelector('button[aria-label=刷新文字记忆]:enabled').click();
await wait(() => text('合成主页错误 500') && rows().length, '普通错误保留可读资料');
window.memoryStatus = 0; document.querySelector('button[aria-label=重新读取]').click();
await wait(() => !text('合成主页错误 500'), '手动重试');
row('段落原文 00').querySelector('[aria-label=编辑记忆]').click();
fill(await wait(() => dialog()?.querySelector('textarea'), '主页编辑草稿'), '合成未保存草稿');
window.memoryStatus = 403;
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            CONTROLS
            + INPUT
            + """
await wait(() => text('合成主页错误 403') && !dialog() && !rows().length, '主页撤权清资料和草稿');
window.deniedCount = memoryCalls.length;
""",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            CONTROLS
            + """
await sleep(400);
// Resync refreshes the shell's pronoun and active theme even on a denied page.
const synced = memoryCalls.slice(deniedCount)
  .map(call => call.method + ' ' + call.path + call.search).sort();
if (synced.length !== 2 || synced[0] !== 'GET /api/status' ||
    synced[1] !== 'GET /api/theme-packs/active')
  throw Error('Unexpected requests after denial');
mainLink('/memory/flow').click(); await wait(() => heading('记忆流'), '离开撤权主页');
link('/memory').click(); await wait(() => text('合成主页错误 403'), '重进仍撤权');
if (text('段落原文') || text('合成未保存草稿')) throw Error('重进复活撤权资料');
window.memoryStatus = 0; document.querySelector('button[aria-label=重新读取]').click();
await wait(home, '显式恢复授权');
await idle();
mainLink('/memory/flow').click();
await wait(() => heading('记忆流'), '离页停止读取');
await idle(); window.memoryBeforeLeave = directoryReads();
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            CONTROLS
            + """
await sleep(400); if (directoryReads() !== memoryBeforeLeave) throw Error('离页仍后台查询');
link('/memory').click(); await wait(home, '标旧后重新进入');
await wait(() => directoryReads() > memoryBeforeLeave, '重入读取失效缓存');
await idle();
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            """
document.querySelector('button[aria-label=刷新文字记忆]:enabled').click();
await wait(() => heading('登录 Aureus'), '真实会话撤销 401');
if (new URLSearchParams(location.search).get('next') !== '/memory') throw Error('401 精确回跳');
if (text('段落原文') || document.querySelector('dialog[open]')) throw Error('登录页残留资料');
""",
        )
        _form(browser, GOOD)
        _evaluate(browser, CONTROLS + "await wait(home, '重新登录回主页');")
        assert client.post("/api/login", json={"password": GOOD}).is_success
        snapshot = cast(dict[str, object], client.get("/api/resources/memory").json())
        assert "合成未保存草稿" not in str(snapshot)
