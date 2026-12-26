"""Exercise the shared live round view from both lazy console routes."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate, _wait_head
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import activate, app_fixture
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [390, 1200])
def test_scoped_live_round_switch_and_recovery(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
const Socket = window.WebSocket;
window.WebSocket = class extends Socket {
  constructor(...args) { super(...args); window.connection = this; }
};
window.mode = 'hold';
window.fetch = async (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/inbox/typing') return Response.json({typing:true});
  if (url.pathname === '/api/timeline' && url.searchParams.has('conversation') &&
      window.mode === 'hold' && !window.finishActivity)
    await new Promise(resolve => window.finishActivity = resolve);
  if (url.pathname !== '/api/live-round') return original(path, options);
  const key = JSON.parse(url.searchParams.get('conversation'));
  if (key.recipient_id === 'g' && window.mode === 'hold') {
    window.oldSignal = options.signal;
    await new Promise(resolve => window.finishGroup = resolve);
    return Response.json({detail:'旧群撤权'}, {status:404});
  }
  if (window.mode === 'denied') return Response.json({detail:'合成撤权'}, {status:404});
  if (window.mode === 'error') return Response.json({detail:'合成故障'}, {status:500});
  const group = key.recipient_id === 'g';
  const reason = group ? '群聊工具' : '私聊工具';
  return Response.json({active:true,round:{
    id:group ? 100 : 101, started_at:null, conversation:key, suggestion:null,
    calls:[], tools:[{action:'query_memory', status:'failed', duration_ms:80,
      reason:reason+'合成很长的工具记录'.repeat(60)+'a'.repeat(300)+'记录结尾'}],
    stage_timings:{inbox_wait_ms:0, debounce_ms:0, channel_wait_ms:0},
    total_first_token_ms:group ? 2000 : 3000, total_end_to_end_ms:null,
  }});
};
""",
        )
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        activate(browser, "QQ")
        _evaluate(
            browser,
            """
await wait(() => window.finishGroup && window.finishActivity && text('正在读取活动…'),
  'in-flight group round');
window.finishActivity();
""",
        )
        if width == 390:
            _evaluate(
                browser,
                "await wait(() => document.querySelector('.console-route:not([inert]) "
                ".inbox-thread-back'), 'inbox back button interactive');",
            )
            activate(browser, "返回会话列表")
            _evaluate(
                browser,
                """
await wait(() => document.activeElement.matches('.inbox-conversation-open[aria-pressed="true"]'),
  'focus restored to selected conversation');
""",
            )
        _evaluate(
            browser,
            """
const item = await wait(() => [...document.querySelectorAll('.inbox-conversation-open')]
  .find(node => node.innerText.includes('合成私聊') && node.getClientRects().length &&
    !node.closest('[inert]')), 'private conversation ready');
item.focus();
if (document.activeElement !== item) throw Error('private conversation not focusable');
""",
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key=" ",
            code="Space",
            text=" ",
            windowsVirtualKeyCode=32,
        )
        browser.command(
            "Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32
        )
        _evaluate(
            browser,
            """
await wait(() => text('私聊工具') && window.oldSignal.aborted, 'switch cancels group round');
window.finishGroup();
await sleep(200);
const activity = document.querySelector('.inbox-activity');
const stage = activity.querySelector('.console-overview-flow > li');
if (getComputedStyle(stage).display !== 'grid' || !text('记录结尾') || !text('3.00 秒') ||
    activity.scrollWidth > activity.clientWidth ||
    document.documentElement.scrollWidth > innerWidth)
  throw Error('shared styling or full scoped tool record missing');
if (text('群聊工具') || text('旧群撤权') || text('2.00 秒')) throw Error('stale group result');
window.mode = 'error';
await wait(() => text('实时读取失败。'), 'three failed samples');
window.mode = 'ok';
const oldConnection = window.connection;
oldConnection.close();
await wait(() => window.connection !== oldConnection && window.connection.readyState === 1 &&
  !text('实时读取失败。') && text('私聊工具'), 'reconnect and recover');
window.mode = 'denied';
await wait(() => text('合成撤权') && !text('私聊工具') && !text('3.00 秒'), 'revoke current');
""",
        )


def test_overview_warns_after_three_cold_start_failures(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
window.traceActive = true;
window.samples = [];
window.fetch = async (path, options) => {
  if (path === '/api/overview') {
    const response = await original(path, options);
    return Response.json({...await response.json(), thinking:window.traceActive});
  }
  if (path !== '/api/live-round') return original(path, options);
  return new Promise(resolve => window.samples.push({
    signal:options.signal,
    fail:(detail, status = 500) => resolve(Response.json({detail}, {status})),
    succeed:id => resolve(Response.json({active:true, round:{
      id, calls:[], tools:[], started_at:null, conversation:null, suggestion:null,
      stage_timings:{}, total_first_token_ms:null, total_end_to_end_ms:null,
    }})),
  }));
};
""",
        )
        _navigate(browser, "/overview")
        _form(browser, GOOD)
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
const sample = index => wait(() => window.samples[index - 1], 'live sample ' + index);
const warning = () => text('调用详情暂时无法更新');
(await sample(1)).fail('首次失败');
(await sample(2)).fail('再次失败');
const third = await sample(3);
if (warning()) throw Error('warning before the third completion');
third.fail('第三次失败');
await wait(() => text('调用详情暂时无法更新：第三次失败'), 'cold warning');
const retry = await sample(4);
await sleep(100);
if (!text('调用详情暂时无法更新：第三次失败')) throw Error('warning lost during retry');
retry.succeed(98);
await wait(() => text('轮次 #98') && !warning(), 'cold recovery');
""",
        )
        _evaluate(
            browser,
            """
const sample = index => wait(() => window.samples[index - 1], 'live sample ' + index);
const warning = () => text('调用详情暂时无法更新');
const refresh = async active => {
  window.traceActive = active;
  const button = await wait(() => document.querySelector('[aria-label="刷新运行状态"]:enabled'),
    'refresh status');
  button.click();
};
(await sample(5)).fail('上一轮首次失败');
(await sample(6)).fail('上一轮再次失败');
const abandoned = await sample(7);
if (warning()) throw Error('streak survived recovery');
await refresh(false);
await wait(() => abandoned.signal.aborted && !text('轮次 #98') && !warning(), 'stop trace');
await refresh(true);
const next = await sample(8);
abandoned.fail('上一轮迟到的撤权', 404);
next.fail('新一轮首次失败');
(await sample(9)).succeed(100);
if (warning() || text('上一轮迟到的撤权')) throw Error('stale failure in new trace');
await wait(() => text('轮次 #100') && !warning(), 'new trace');
(await sample(10)).fail('撤销实时访问', 404);
await wait(() => text('撤销实时访问') && !text('轮次 #100'), 'immediate revocation');
""",
        )


def test_overview_live_round_failure_threshold_and_recovery(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
window.samples = 0;
window.fetch = async (path, options) => {
  if (path === '/api/overview') {
    const response = await original(path, options);
    return Response.json({...await response.json(), thinking:true});
  }
  if (path !== '/api/live-round') return original(path, options);
  window.samples++;
  if (window.samples === 1) return Response.json({active:true,round:{
    id:99, calls:[], tools:[], started_at:null, conversation:null, suggestion:null,
    stage_timings:{}, total_first_token_ms:null, total_end_to_end_ms:null,
  }});
  if (window.samples === 4) await new Promise(resolve => window.failThird = resolve);
  if (window.samples === 5) await new Promise(resolve => window.finishRetry = resolve);
  if (window.leave) {
    window.pending = options.signal;
    await new Promise(resolve => window.finishLate = resolve);
    return Response.json({detail:'离页后故障'}, {status:500});
  }
  if (!window.recovered) return Response.json({detail:'合成故障'}, {status:500});
  return Response.json({active:false, round:null});
};
""",
        )
        _navigate(browser, "/overview")
        _form(browser, GOOD)
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
await wait(() => text('轮次 #99') && window.failThird, 'third failed live sample');
if (text('调用详情暂时无法更新')) throw Error('early warning');
window.failThird();
await wait(() => text('调用详情暂时无法更新'), 'third failure');
await wait(() => window.finishRetry, 'pending warm retry');
if (!text('调用详情暂时无法更新') || !text('轮次 #99')) throw Error('lost warm warning or data');
window.recovered = true;
window.finishRetry();
await wait(() => text('待机中') && !text('调用详情暂时无法更新'), 'idle recovery');
link('/timeline').click();
await wait(() => heading('时间线'), 'leave idle overview');
window.leave = true;
link('/overview').click();
await wait(() => window.finishLate, 'request before leaving overview');
link('/timeline').click();
await wait(() => heading('时间线') && window.pending.aborted, 'abort on leaving overview');
window.finishLate();
await sleep(200);
if (text('离页后故障') || text('调用详情暂时无法更新')) throw Error('late overview error');
""",
        )
