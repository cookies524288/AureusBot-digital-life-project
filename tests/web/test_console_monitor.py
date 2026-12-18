"""实际构建上的观察入口、授权与两尺寸性能合同，仅使用合成服务。"""

import base64
import json
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_monitor_candidate import INSTRUMENT, _monitor_service
from tests.web.test_server import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def built_monitor_console() -> None:
    assert (CONSOLE_ROOT / "index.html").is_file()
    assert any((CONSOLE_ROOT / "assets").glob("monitor-*.js"))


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
    '/api/monitor/pseudo-cli',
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
