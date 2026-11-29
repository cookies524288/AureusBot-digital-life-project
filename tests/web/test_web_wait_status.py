"""D213：主网页请求不设前端超时，等待时原地显示明确状态。"""

import re
from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser
from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script


def _api_responses(
    timeline_delay_ms: int = 0, save_delay_ms: int = 0, save_status: int = 200
) -> str:
    """合成只读页面与保存接口；延迟由测试控制，不连真实后端。"""
    return f"""(() => {{
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const control = window.__waitTest = {{
    timelineDelayMs: {timeline_delay_ms}, timelineStartedAt: 0, timelineAborted: false,
    saveDelayMs: {save_delay_ms}, saveStatus: {save_status}, saveStartedAt: 0,
  }};
  const json = (data, status = 200) => new Response(JSON.stringify(data),
    {{status, headers: {{'Content-Type': 'application/json'}}}});
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  window.fetch = async (input, options = {{}}) => {{
    const url = new URL(input, location.href);
    if (!url.pathname.startsWith('/api/')) return native(input, options);
    if (url.pathname === '/api/status') return native(input, options);
    if (url.pathname === '/api/webui/workbench-ids/status') {{
      return json({{done: 0, total: 0, finished: true, error: null}});
    }}
    if (url.pathname === '/api/timeline') {{
      control.timelineStartedAt = performance.now();
      options.signal?.addEventListener('abort', () => {{ control.timelineAborted = true; }});
      if (control.timelineDelayMs) await sleep(control.timelineDelayMs);
      return json({{records: [{{id: 1, time: '2026-11-29T00:00:00Z', actor: 'me',
        event_type: 'message', visibility: 'user_only', metadata: {{}},
        content: '慢请求最终渲染'}}],
        summary: {{}}, context: {{boundary_id: null}}, next_before_id: null}});
    }}
    if (url.pathname === '/api/slow-save') {{
      control.saveStartedAt = performance.now();
      if (control.saveDelayMs) await sleep(control.saveDelayMs);
      if (control.saveStatus !== 200) {{
        return json({{detail: '核心正忙，未开始执行'}}, control.saveStatus);
      }}
      return json({{saved: true}});
    }}
    return json({{}});
  }};
  window.WebSocket = class {{
    static OPEN = 1;
    constructor() {{ this.readyState = 0; }}
    close() {{}}
  }};
}})()"""


WAIT_FOR = """const wait = async (predicate, message) => {
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline) {
    if (predicate()) return;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw Error(message);
};"""


@pytest.mark.browser
def test_slow_get_not_aborted_after_10s(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument", source=_api_responses(timeline_delay_ms=12000)
        )
        browser.open("timeline", width=1280, height=900)
        result = browser.evaluate(
            """(async () => {
          """
            + WAIT_FOR
            + """
          await wait(() => window.__waitTest?.timelineStartedAt > 0, '没有开始读取时间线');
          await wait(() => document.getElementById('tl-list').textContent
            .includes('慢请求最终渲染'), '12 秒后没有渲染时间线');
          const elapsed = performance.now() - window.__waitTest.timelineStartedAt;
          if (elapsed < 11000) throw Error('测试路由没有延迟：' + elapsed);
          if (window.__waitTest.timelineAborted) throw Error('请求在 10 秒后被中止');
          if (document.getElementById('toasts').textContent.includes('请求超时')) {
            throw Error('出现了超时提示');
          }
          return {elapsed: Math.round(elapsed)};
        })()"""
        )
        assert result["elapsed"] >= 11000


@pytest.mark.browser
def test_slow_page_read_shows_waiting_seconds(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument", source=_api_responses(timeline_delay_ms=3500)
        )
        browser.open("timeline", width=1280, height=900)
        result = browser.evaluate(
            """(async () => {
          """
            + WAIT_FOR
            + """
          await wait(() => window.__waitTest?.timelineStartedAt > 0, '没有开始读取时间线');
          await wait(() => {
            const status = document.getElementById('page-wait-status');
            return status && !status.classList.contains('hidden');
          }, '没有显示页面等待状态');
          const text = document.getElementById('page-wait-status').textContent;
          await wait(() => document.getElementById('tl-list').textContent
            .includes('慢请求最终渲染'), '时间线没有渲染');
          await wait(() => document.getElementById('page-wait-status')
            .classList.contains('hidden'), '读取完成后等待状态没有消失');
          return {text};
        })()"""
        )
        assert re.fullmatch(r"后端忙，仍在加载（已 [3-9]\d* 秒）", result["text"])


def test_page_switch_clears_waiting_notice(foreground_clock: None) -> None:
    """切页仍取消上一页的读取，状态行随之清除（D121、D213 第六条）。"""
    run_page_script(
        r"""
        state.loggedIn = true;
        state.page = 'timeline';
        let aborted = false;
        fetch = (path, options) => new Promise((resolve, reject) => {
          options.signal.addEventListener('abort', () => {
            aborted = true;
            reject(new Error('aborted'));
          });
        });
        const pending = api('/api/timeline?hours=1&limit=100');
        await advance(3100);
        assert.equal($('page-wait-status').classList.contains('hidden'), false);
        PAGES.overview = {load: async () => {}};
        const leaving = showPage('overview');
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        await leaving;
        const res = await pending;
        assert.equal(res.aborted, true);
        assert.equal(aborted, true);
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        """
    )


def test_background_polling_does_not_show_waiting_notice(foreground_clock: None) -> None:
    """预取和后台轮询不是用户在等的读取，不显示状态行（D213）。"""
    run_page_script(
        r"""
        state.loggedIn = true;
        state.page = 'chat';
        fetch = (path, options) => new Promise((resolve, reject) => {
          options.signal.addEventListener('abort', () => reject(new Error('aborted')));
        });
        api('/api/history', undefined, undefined, {}, undefined, true);
        api('/api/chat/typing', undefined, undefined, {}, undefined, false, null, true);
        await advance(3100);
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        """
    )


def test_logout_clears_waiting_notice(foreground_clock: None) -> None:
    """退出登录后丢弃等待显示并停止每秒刷新。"""
    run_page_script(
        r"""
        state.loggedIn = true;
        state.page = 'timeline';
        fetch = (path, options) => new Promise((resolve, reject) => {
          options.signal.addEventListener('abort', () => reject(new Error('aborted')));
        });
        api('/api/timeline?hours=1&limit=100');
        await advance(3100);
        assert.equal($('page-wait-status').classList.contains('hidden'), false);
        showAuth('login');
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        await advance(10000);
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        """
    )


@pytest.mark.browser
def test_slow_save_shows_progress_then_result(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument", source=_api_responses(save_delay_ms=3500)
        )
        browser.open("overview", width=1280, height=900)
        result = browser.evaluate(
            """(async () => {
          """
            + WAIT_FOR
            + """
          await wait(() => typeof state !== 'undefined' && state.loggedIn
            && state.page === 'overview', '没有进入总览');
          const button = document.createElement('button');
          button.type = 'button';
          button.textContent = '保存';
          document.getElementById('page-overview').querySelector('.page-body').append(button);
          const outcomes = [];
          button.addEventListener('click', async () => {
            button.disabled = true;
            const res = await api('/api/slow-save', 'POST', {});
            button.disabled = false;
            if (res.ok) { toast('保存成功', 'ok'); outcomes.push({ok:true, status:res.status}); }
            else { fail(res); outcomes.push({ok:false, status:res.status}); }
          });
          button.focus();
          button.click();
          await wait(() => window.__waitTest.saveStartedAt > 0, '保存没有开始');
          await new Promise(resolve => setTimeout(resolve, 3200));
          const badge = button.nextElementSibling;
          if (!badge?.classList.contains('save-wait')) throw Error('按钮旁没有保存进度');
          const waitingText = badge.textContent;
          if (button.disabled !== true) throw Error('保存期间按钮没有禁用');
          await wait(() => outcomes.length === 1, '保存没有完成');
          if (button.nextElementSibling?.classList.contains('save-wait')) {
            throw Error('保存完成后进度没有消失');
          }
          if (!document.getElementById('toasts').textContent.includes('保存成功')) {
            throw Error('没有成功提示');
          }
          window.__waitTest.saveDelayMs = 500;
          window.__waitTest.saveStatus = 503;
          button.click();
          await wait(() => outcomes.length === 2, '失败保存没有完成');
          if (!document.getElementById('toasts').textContent.includes('核心正忙，未开始执行')) {
            throw Error('没有显示服务端原因');
          }
          if (document.querySelector('.save-wait')) throw Error('失败后进度没有消失');
          return {waitingText, outcomes};
        })()"""
        )
        assert re.fullmatch(r"正在保存（已 [3-9]\d* 秒）", result["waitingText"])
        assert result["outcomes"] == [{"ok": True, "status": 200}, {"ok": False, "status": 503}]


@pytest.mark.browser
def test_warmup_item_shows_waiting_seconds(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=_api_responses())
        browser.open("overview", width=1280, height=900)
        result = browser.evaluate(
            """(async () => {
          """
            + WAIT_FOR
            + """
          await wait(() => typeof state !== 'undefined' && state.loggedIn
            && state.page === 'overview', '没有进入总览');
          pagePrefetchEnabled = true;
          for (const name of WARMUP_PAGES) PAGE_PREFETCH[name] = async () => {};
          PAGE_PREFETCH.learning = () => new Promise(resolve => setTimeout(resolve, 3500));
          const running = runStartupWarmup('overview');
          await wait(() => document.getElementById('warmup-current').textContent
            .includes('学习'), '当前行没有学习');
          await new Promise(resolve => setTimeout(resolve, 3200));
          const text = document.getElementById('warmup-current').textContent;
          await running;
          return {text};
        })()"""
        )
        assert re.fullmatch(r"学习（已 [3-9]\d* 秒）", result["text"])


def test_stalled_request_text_after_60s(foreground_clock: None) -> None:
    """60 秒不真等：用手动时钟推进，核对文案切换（D213 第四条）。"""
    run_page_script(
        r"""
        state.loggedIn = true;
        state.page = 'timeline';
        fetch = (path, options) => new Promise((resolve, reject) => {
          options.signal.addEventListener('abort', () => reject(new Error('aborted')));
        });
        api('/api/timeline?hours=1&limit=100');
        await advance(3000);
        const status = $('page-wait-status');
        assert.equal(status.classList.contains('hidden'), false);
        assert.equal(status.textContent, '后端忙，仍在加载（已 3 秒）');
        await advance(57000);
        assert.equal(status.textContent,
          '后端长时间没有响应（已 60 秒），可以刷新页面重试');
        """
    )


def test_503_shows_server_detail() -> None:
    """5xx 显示服务端 detail，不显示等待文字（D213 第五条）。"""
    run_page_script(
        r"""
        state.loggedIn = true;
        fetch = async () => reply(503, {detail: '核心正忙，未开始执行'});
        const res = await api('/api/history');
        assert.equal(res.ok, false);
        fail(res);
        assert.equal($('toasts').children[0].children[0].lastChild.textContent,
          '核心正忙，未开始执行');
        assert.equal($('page-wait-status').classList.contains('hidden'), true);
        """
    )
