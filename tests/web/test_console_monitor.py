"""实际构建上的观察入口、授权与两尺寸性能合同，仅使用合成服务。"""

import base64
import json
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.heartbeat.test_judging_flow import make_rig
from tests.organs.test_prompt_cache_transport import PlannerTransport
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_monitor_candidate import INSTRUMENT, _monitor_service
from tests.web.test_server import GOOD
from tests.web.test_timeline_api import FakeHeartbeat

pytestmark = pytest.mark.browser


@pytest.fixture
def built_monitor_console() -> None:
    assert (CONSOLE_ROOT / "index.html").is_file()
    assert any((CONSOLE_ROOT / "assets").glob("monitor-*.js"))


@pytest.mark.asyncio
@pytest.mark.parametrize("width", [390, 1280])
async def test_monitor_matches_attempted_input(
    tmp_path: Path, built_monitor_console: None, width: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aureus.heartbeat.pseudo_cli_context import idle_snapshot

    rig = make_rig([], tmp_path, None, enabled=False)
    heart = rig.heartbeat
    wire = PlannerTransport(tmp_path, heart._clock)
    heart.set_pseudo_cli_snapshot(idle_snapshot(heart._clock.now()))
    try:
        await heart._conversation.recall.call_with_recall(
            wire.request("lobby"),
            wire.organ.process,
            set(),
            None,
            prepare_context=heart._navigation.dispatch.prepare,
        )
        expected, images = wire.expected()
        monkeypatch.setattr(
            FakeHeartbeat, "pseudo_cli_snapshot", lambda _: heart.pseudo_cli_snapshot()
        )
        monkeypatch.setattr(
            FakeHeartbeat, "pseudo_cli_image", lambda _, ref: heart.pseudo_cli_image(ref)
        )
        with (
            _monitor_service(tmp_path) as (origin, _, _),
            _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
            httpx.Client(base_url=origin, trust_env=False) as client,
        ):
            assert client.post("/api/login", json={"password": GOOD}).status_code == 200
            browser.command(
                "Network.setCookie",
                url=origin,
                name=SESSION_COOKIE,
                value=client.cookies[SESSION_COOKIE],
            )
            browser.command(
                "Page.addScriptToEvaluateOnNewDocument",
                source=INSTRUMENT
                + """
window.copies = []; window.failCopy = false;
Object.defineProperty(navigator, 'clipboard', {value: {writeText: async value => {
  if (failCopy) throw Error('rejected');
  copies.push(value);
}}});
window.released = [];
const revoke = URL.revokeObjectURL;
URL.revokeObjectURL = url => { released.push(url); revoke.call(URL, url); };
""",
            )
            _navigate(browser, "/monitor")
            shown = _evaluate(
                browser,
                """
await wait(() => text('最近发出的 Planner 请求') && text('原文末尾'), '请求正文');
const screen = await wait(() => document.querySelector(
  '.console-route:not([inert]) .monitor-pseudo-cli-screen'), '终端可交互');
if (copies.length || monitorReads.some(url => url.includes('/images/') ||
    url.includes('include_memory=true'))) throw Error('首次展示时不应加载图片、记忆或复制');
if (screen.querySelector('script') || screen.scrollWidth > screen.clientWidth + 1 ||
    document.documentElement.scrollWidth > innerWidth) throw Error('纯文本或换行异常');
const copy = document.querySelector('button[aria-label="复制上下文"]');
copy.click(); await wait(() => text('已复制'), '复制成功');
window.failCopy = true; copy.click(); await wait(() => text('复制失败'), '明确显示失败');
if (copies.length !== 1) throw Error('重复写入剪贴板');
const summary = screen.querySelector('.monitor-request-image summary');
summary.focus(); if (summary !== document.activeElement) throw Error('图片不可聚焦');
summary.click();
const preview = () => screen.querySelector('img');
const img = await wait(() => preview()?.naturalWidth && preview(), '按需读取图片');
if (monitorReads.filter(url => url.includes('/images/')).length !== 1) throw Error('多读了图片');
const bytes = await (await fetch(img.src)).arrayBuffer();
const rendered = [screen.querySelector('pre').textContent, copies[0], img.alt,
  [...new Uint8Array(bytes)]];
summary.click(); await wait(() => released.length === 1 && !preview(), '释放图片');
return rendered;
""",
            )
            assert shown == [expected, expected, images[0][0], list(images[0][2])]
            heart.set_pseudo_cli_snapshot(None)
            _evaluate(
                browser,
                """
document.querySelector('.monitor-request-image summary').click();
await wait(() => text('该请求的图片已失效'), '拒绝过期图片');
document.querySelector('button[aria-label="刷新状态"]').click();
await wait(() => text('暂无可显示的已发出请求'), '清空请求');
if (text('原文末尾') || text('复制失败') || document.querySelector('.monitor-request-image') ||
    !document.querySelector('button[aria-label="复制上下文"]').disabled) {
  throw Error('残留已清空的内容');
}
""",
            )
        assert len(wire.received) == 1
    finally:
        await heart.shut_down()
        rig.timeline.close()
        rig.ledger.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_layer_inspection_is_read_only(
    tmp_path: Path, built_monitor_console: None, width: int
) -> None:
    with (
        _monitor_service(tmp_path) as (origin, _rig, _control),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=INSTRUMENT
            + """
const realRead = window.fetch;
window.expanded = 0;
window.memoryFailure = 0;
window.fetch = async (input, options) => {
  const { pathname, searchParams } = new URL(input, location.href);
  if (pathname === '/api/timeline' && searchParams.get('memory_record_id') === '42') {
    return Response.json({record:{id:42, time:'2026-12-01T10:00:00Z', actor:'person',
      actor_id:'用户甲', visibility:'group', channel:'qzone', event_type:'qzone_feed_read',
      content:'合成时间线原件', metadata:{}}});
  }
  if (pathname !== '/api/monitor/pseudo-cli') return realRead(input, options);
  const snapshot = await (await realRead(input, options)).json();
  snapshot.model_context_text = '合成的历史请求';
  snapshot.request_started_at = '2026-11-30T14:30:00Z';
  snapshot.request_status = 'completed';
  snapshot.full_screen_text = '当前界面新内容';
  if (searchParams.get('include_memory') !== 'true') return Response.json(snapshot);
  expanded++;
  if (memoryFailure) return Response.json({detail:'合成失败'}, {status:memoryFailure});
  if (searchParams.has('memory_before')) return Response.json({detail:'合成变化'}, {status:409});
  const when = '2026-12-01T10:00:00Z';
  const member = {kind:'qzone_post', status:'observed', attribution:'用户甲', timeline_id:42,
    source_label:'QQ 空间', text:'合成长文'+'x'.repeat(16000)+'长文末尾', reason:'定向互动',
    observed_at:when, occurred_at:'2026-11-20T13:00:00Z'};
  snapshot.working_memory.short_term = {as_of:when, capacity:10, retain:2, visible_groups:10,
    pending_groups:21, source_count:22, has_older:true, next_before:'a'.repeat(32),
    groups:[{key:'thread', protected:true, members:[member, {...member, kind:'comment',
      status:'unconfirmed', attribution:'我', text:'尝试回复', timeline_id:null}]}], activities:[]};
  snapshot.working_memory.mid_term = {state:expanded === 1 ? 'empty' : 'pending',
    rolling_text:'', updated_at:null, source_count:0, reflection_text:'独立反思内容'};
  return Response.json(snapshot);
};
""",
        )
        _navigate(browser, "/monitor")
        _evaluate(
            browser,
            """
await wait(() => text('合成的历史请求') && text('瞬时记忆 · 当前视野'), '首次读取');
if (expanded) throw Error('首屏读取了实时记忆');
const summary = await wait(() => document.querySelector(
  '.console-route:not([inert]) .monitor-inspection > details:last-child > summary'), '折叠入口');
summary.focus();
if (summary !== document.activeElement) throw Error('无法聚焦记忆入口');
""",
        )
        for action in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=action,
                key="Enter",
                code="Enter",
                text="\r" if action == "keyDown" else "",
                windowsVirtualKeyCode=13,
            )
        _evaluate(
            browser,
            """
await wait(() => text('尚未生成摘要') && text('独立反思内容'), '键盘展开');
if (text('长文末尾') || !text('合成的历史请求')) throw Error('请求和实时状态混合');
document.querySelector('.monitor-memory-thread summary').click();
await wait(() => text('长文末尾') && text('尝试回复') && text('未确认'), '分组与长文');
if (document.documentElement.scrollWidth > innerWidth ||
    document.querySelector('.monitor-memory').scrollWidth > innerWidth) throw Error('记忆溢出');
button('更早的经历').click();
await wait(() => text('已回到最新一页') && text('等待整理'), '旧游标失效');
if (!document.activeElement?.textContent.includes('当前可用的记忆')) throw Error('焦点丢失');
const refresh = () => document.querySelector('button[aria-label="刷新状态"]:enabled');
memoryFailure = 403;
(await wait(refresh, '刷新记忆')).click();
await wait(() => text('当前无权查看记忆'), '失权');
if (text('独立反思内容') || text('用户甲')) throw Error('撤权后残留经历');
memoryFailure = 500;
button('重试').click();
await wait(() => text('记忆读取失败'), '读取失败');
memoryFailure = 0;
button('重试').click();
await wait(() => text('等待整理'), '重新加载');
document.querySelector('.monitor-memory-thread summary').click();
await wait(() => text('查看时间线原件'), '原件链接');
""",
        )
        browser.evaluate("document.querySelector('a[href=\"/timeline?record=42\"]').click()")
        assert browser.evaluate("location.pathname === '/timeline'") or _evaluate(
            browser, "await wait(() => location.pathname === '/timeline', '导航'); return true;"
        )
        _evaluate(
            browser,
            """
await wait(() => heading('时间线原件') && text('合成时间线原件'), '进入原件页');
if (text('合成判断') || text('长文末尾')) throw Error('原件混入无关记录');
""",
        )


@pytest.mark.parametrize("width", [390, 1280])
def test_monitor_published_shell_entry_auth_filters_and_performance(
    tmp_path: Path, built_monitor_console: None, width: int
) -> None:
    with (
        _monitor_service(tmp_path) as (origin, rig, control),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=INSTRUMENT)
        _navigate(browser, "/overview")
        _evaluate(
            browser,
            """
await wait(() => heading('总览') && text('空闲') && link('/monitor'), '总览就绪');
if (monitorReads.some(path => path.startsWith('/api/monitor/issues'))) throw Error('预读日志');
if (document.querySelector('nav a[href="/legacy#monitor"]')) throw Error('观察入口仍回退');
if (!document.querySelector('nav a[href="/learning"]') ||
    !document.querySelector('nav a[href="/memory"]')) throw Error('原有页面入口丢失');
link('/memory').click();
await wait(() => document.querySelector('.console-memory-nav a[href="/memory/images"]'),
  '长期记忆工作台内的图片入口');
link('/overview').click();
await wait(() => heading('总览') && text('空闲'), '从长期记忆返回总览');
const shortcuts = () => document.querySelector('nav.ov-links[aria-label="常用页面"]');
if (!shortcuts()?.querySelector('a[href="/persona"]')) throw Error('人设快捷入口未接通');
if (shortcuts().querySelector('a[href="/legacy#chat"]')) throw Error('已迁私聊快捷入口仍回退');
const chatShortcut = shortcuts().querySelector('a[href="/chat"]');
if (!chatShortcut) throw Error('总览私聊快捷入口未接通');
chatShortcut.click();
await wait(() => location.pathname === '/chat' && heading('私聊') &&
  document.querySelector('textarea[placeholder^="说点什么"]'), '总览私聊快捷入口');
link('/overview').click();
await wait(() => heading('总览') && text('空闲'), '私聊返回总览');
const monitorShortcut = shortcuts().querySelector('a[href="/monitor"]');
if (!monitorShortcut) throw Error('总览观察快捷入口未接通');
monitorShortcut.click();
await wait(() => location.pathname === '/monitor' && text('合成观察任务'), '总览观察快捷入口');
link('/overview').click();
await wait(() => heading('总览') && text('空闲'), '返回总览');
link('/monitor').click();
await wait(() => location.pathname === '/monitor' && text('合成观察任务'), '壳内观察入口');
button('日志').click();
await wait(() => location.pathname === '/monitor/logs' && text('回复投递失败'), '日志入口');
const select = (label, value) => {
  const field = [...document.querySelectorAll('label')]
    .find(node => node.textContent.startsWith(label)).querySelector('select');
  field.value = value;
  field.dispatchEvent(new Event('change', {bubbles:true}));
};
select('级别', 'error');
await wait(() => text('回复投递失败') && !text('连接异常'), '级别筛选');
select('来源', 'startup');
await wait(() => text('这段时间没有记录到问题') &&
  !document.querySelector('.monitor-issue'), '空筛选');
select('时间范围', '1');
await wait(() => monitorReads.some(path => path.includes('hours=1&level=error&source=startup')),
  '一小时请求');
await sleep(30);
""",
        )
        first_screens: dict[str, float] = {}
        for name, path, expected in (
            ("status", "/monitor", "合成观察任务"),
            ("logs", "/#monitor/logs", "回复投递失败"),
        ):
            destination = "/monitor/logs" if name == "logs" else "/monitor"
            refresh_label = "刷新日志" if name == "logs" else "刷新状态"
            _navigate(browser, path, location=destination)
            elapsed = float(
                cast(
                    float,
                    _evaluate(
                        browser,
                        f"""
await wait(() => heading('观察') && text({json.dumps(expected)}) &&
  document.querySelector('button[aria-label={refresh_label}]:enabled'),
    '首屏可读');
await new Promise(requestAnimationFrame);
return performance.now();
""",
                    ),
                )
            )
            assert elapsed <= 1000, f"{name} 刷新首屏 {elapsed:.1f}ms（{width}px）"
            first_screens[name] = elapsed
        metrics = cast(
            dict[str, float | int],
            _evaluate(
                browser,
                """
const readStatus = () => heading('观察') && location.pathname === '/monitor' &&
  text('合成观察任务');
const readLogs = () => heading('观察') && location.pathname === '/monitor/logs' &&
  text('回复投递失败');
const overview = async () => {
  link('/overview').click();
  await wait(() => heading('总览') && text('空闲') &&
    document.querySelector('.ov-activity'), '总览主数据就绪');
};
const status = async () => {
  const start = performance.now();
  link('/monitor').click();
  await wait(readStatus, '状态');
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
};
const logs = async () => {
  const start = performance.now();
  button('日志').click();
  await wait(readLogs, '日志');
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
};
const statusReady = () => readStatus() &&
  document.querySelector('button[aria-label=刷新状态]:enabled') &&
  document.querySelector('.console-route:not([inert]) #monitor-status-panel');
const logsReady = () => readLogs() && monitorRefresh() &&
  document.querySelector('.console-route:not([inert]) #monitor-logs-panel');
await overview(); await status();
await wait(statusReady, '预热状态完成');
await logs();
await wait(logsReady, '预热日志完成');

const samples = {status:[], logs:[]};
const realNow = Date.now;
let cacheTime = realNow();
const before = monitorReads.length;
let cachedRequests;
// 固定缓存时钟，保留真实切页耗时和 D308 入场。
Date.now = () => cacheTime;
try {
  for (let index = 0; index < 20; index += 1) {
    await overview();
    samples.status.push(await status());
    samples.logs.push(await logs());
  }
  cachedRequests = monitorReads.length - before;
  if (cachedRequests !== 0) {
    throw Error(`缓存切页意外请求：${JSON.stringify(monitorReads.slice(before))}`);
  }

  await overview();
  const beforeExpiry = monitorReads.length;
  cacheTime += 10_001;
  await status();
  await wait(statusReady, '过期状态刷新完成');
  await logs();
  await wait(logsReady, '过期日志刷新完成');
  await overview(); await status(); await logs();
  const expected = [
    '/api/overview',
    '/api/monitor/pseudo-cli?include_memory=false',
    '/api/timeline?hours=72&limit=10&types=hormone_triggered%2Cjudgment',
    '/api/timeline?hours=24&limit=12',
    '/api/timeline?hours=720&limit=6&types=persona_changed%2Cidentity_changed',
    '/api/monitor/issues?hours=24&level=&source=',
  ];
  const refreshed = monitorReads.slice(beforeExpiry);
  if (JSON.stringify(refreshed.sort()) !== JSON.stringify(expected.sort())) {
    throw Error(`缓存过期后预期各刷新一次：${JSON.stringify(refreshed)}`);
  }
} finally {
  Date.now = realNow;
}
const p95 = values => values.sort((left,right) => left-right)[Math.ceil(values.length * .95)-1];
return {statusP95:p95(samples.status), logsP95:p95(samples.logs), cachedRequests};
""",
            ),
        )
        assert metrics["cachedRequests"] == 0, metrics
        assert metrics["statusP95"] <= 300 and metrics["logsP95"] <= 300, metrics
        print(f"monitor {width}px: first={first_screens}; 20 cached={metrics}")
        _evaluate(
            browser,
            """
link('/overview').click();
const theme = await wait(() => location.pathname === '/overview' &&
  document.querySelector('.console-route:not([inert]) button[aria-label="深色主题"]:enabled'),
  '总览主题开关');
if (theme.getAttribute('aria-pressed') !== 'true') theme.click();
await wait(() => document.documentElement.dataset.theme === 'dark', '深色主题生效');
link('/monitor').click();
const logsTab = await wait(() => location.pathname === '/monitor' &&
  document.querySelector('.console-route:not([inert]) #monitor-logs-tab:enabled'), '观察日志入口');
logsTab.click();
await wait(() => location.pathname === '/monitor/logs' &&
  document.querySelector('.console-route:not([inert]) #monitor-logs-panel') &&
  document.documentElement.dataset.theme === 'dark' && text('回复投递失败') && monitorRefresh(),
  '深色日志页可操作');
if (document.documentElement.scrollWidth > innerWidth) throw Error('观察页横向溢出');
""",
        )
        screenshot = tmp_path / f"console-monitor-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        control.response_status = 403
        _evaluate(
            browser,
            """
monitorRefresh().click();
await wait(() => text('合成读取被拒绝') && !document.querySelector('.monitor-issue'), '403拒绝');
if (location.pathname === '/auth') throw Error('403导致全局登出');
""",
        )
        assert client.get("/api/status").status_code == 200
        control.response_status = 200
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            """
(await wait(monitorRefresh, '刷新按钮')).click();
await wait(() => location.pathname === '/auth' && heading('登录 Aureus'), '401登录');
if (new URLSearchParams(location.search).get('next') !== '/monitor/logs') {
  throw Error('日志401返回目标丢失');
}
if (document.querySelector('.monitor-issue')) throw Error('登录页残留日志');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/monitor/logs' && text('回复投递失败'), '重新登录直回日志');
if (document.querySelector('select').value !== '24') throw Error('新会话继承旧筛选');
""",
        )
        _evaluate(
            browser,
            """
button('状态').click();
await wait(() => location.pathname === '/monitor' && text('合成观察任务'), '状态页');
""",
        )
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            """
(await wait(() =>
  document.querySelector('button[aria-label=刷新状态]:enabled'), '刷新按钮')).click();
await wait(() => location.pathname === '/auth' && heading('登录 Aureus'), '状态401登录');
if (new URLSearchParams(location.search).get('next') !== '/monitor') {
  throw Error('状态401返回目标丢失');
}
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/monitor' && text('合成观察任务'), '重新登录直回状态');
""",
        )


def test_monitor_first_snapshot_recovers_once_and_still_reports_persistent_loss(
    tmp_path: Path, built_monitor_console: None
) -> None:
    with (
        _monitor_service(tmp_path) as (origin, _rig, _control),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=INSTRUMENT
            + """
window.snapshotReads = 0;
window.disconnect = false;
const firstRetry = new Promise(resolve => { window.releaseSnapshot = resolve; });
const measuredFetch = window.fetch;
window.fetch = async (input, options) => {
  if (new URL(input, location.href).pathname === '/api/monitor/pseudo-cli') {
    window.snapshotReads++;
    if (window.snapshotReads === 1 || window.disconnect) throw new TypeError('Failed to fetch');
    if (window.snapshotReads === 2) await firstRetry;
  }
  return measuredFetch(input, options);
};
""",
        )
        _navigate(browser, "/monitor")
        _evaluate(
            browser,
            """
const retry = () => document.querySelector('button[aria-label="重试伪 CLI 视野"]:enabled');
const refresh = () => document.querySelector('button[aria-label="刷新状态"]:enabled');
await wait(() => snapshotReads === 2 && text('合成观察任务'), '首次断连后自动重读');
if (!text('正在读取伪 CLI 视野') || retry()) throw Error('短暂断连提前报错');
releaseSnapshot();
await wait(() => refresh() && text('暂无可显示的已发出请求'), '自动显示待机上下文');
if (snapshotReads !== 2 || retry()) throw Error('未能在一次重读内恢复');
window.disconnect = true;
refresh().click();
await wait(() => retry() && text('连不上 Aureus'), '持续断连显示手动重试');
if (snapshotReads !== 4) throw Error('持续断连时重读次数不符');
window.disconnect = false;
retry().click();
await wait(() => !retry() && refresh() && snapshotReads === 5, '手动恢复');
""",
        )


def test_monitor_tab_switch_preserves_header_and_slides_indicator(
    tmp_path: Path, built_monitor_console: None
) -> None:
    with (
        _monitor_service(tmp_path) as (origin, _rig, _control),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "no-preference"}],
        )
        _navigate(browser, "/monitor")
        _evaluate(
            browser,
            """
const route = await wait(() => location.pathname === '/monitor' &&
  text('合成观察任务') && document.querySelector('#monitor-status-tab') &&
  document.querySelector('.console-route:not([inert])'), '观察状态页就绪');
await document.fonts.ready;
const title = route.querySelector('h1');
const tabs = route.querySelector('.monitor-tabs');
const indicator = tabs.querySelector('.ui-tab-indicator');
const top = tabs.getBoundingClientRect().top;
const aligned = id => {
  const selected = tabs.querySelector(`#${id}[aria-selected="true"]`);
  if (!selected) return false;
  const a = selected.getBoundingClientRect(), b = indicator.getBoundingClientRect();
  return b.width > 0 && ['left', 'top', 'width', 'height'].every(k => Math.abs(a[k] - b[k]) < 1);
};
await wait(() => aligned('monitor-status-tab'), '初始指示器对齐');
let interrupted = false, moved = false, revealed = false;
const observer = new MutationObserver(() => { interrupted = true; });
observer.observe(route, { attributeFilter: ['inert', 'data-route-waiting'] });
indicator.addEventListener('transitionrun', event => {
  if (event.propertyName === 'transform') moved = true;
});
route.addEventListener('animationstart', event => {
  if (event.animationName === 'motion-panel-reveal' &&
      (event.target.id === 'monitor-logs-panel' || event.target.id === 'monitor-status-panel')) {
    revealed = true;
  }
});
tabs.querySelector('#monitor-logs-tab').click();
await wait(() => location.pathname === '/monitor/logs' &&
  document.querySelector('#monitor-logs-panel') && text('回复投递失败') &&
  moved && revealed && aligned('monitor-logs-tab'), '日志切入与滑块移动');
if (interrupted || ![title, tabs, indicator].every(node => route.contains(node)) ||
    Math.abs(tabs.getBoundingClientRect().top - top) > 1 ||
    getComputedStyle(title).visibility !== 'visible') {
  throw Error('切换日志中断了页头或页签');
}
revealed = false;
history.back();
await wait(() => location.pathname === '/monitor' &&
  document.querySelector('#monitor-status-panel') && text('合成观察任务') &&
  revealed && aligned('monitor-status-tab'), '后退切回状态');
observer.disconnect();
if (interrupted || ![title, tabs, indicator].every(node => route.contains(node)) ||
    Math.abs(tabs.getBoundingClientRect().top - top) > 1) {
  throw Error('后退切换中断了页头或页签');
}
""",
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        _evaluate(
            browser,
            """
const indicator = document.querySelector('.monitor-tabs .ui-tab-indicator');
document.querySelector('#monitor-logs-tab').click();
await wait(() => location.pathname === '/monitor/logs' &&
  document.querySelector('#monitor-logs-panel'), '减少动态效果切日志');
await new Promise(requestAnimationFrame);
const panel = document.querySelector('#monitor-logs-panel');
if (!indicator.isConnected || indicator.getAnimations().length ||
    panel.getAnimations().some(a => a.animationName === 'motion-panel-reveal')) {
  throw Error('减少动态效果时应立即切换指示器和子页');
}
""",
        )
