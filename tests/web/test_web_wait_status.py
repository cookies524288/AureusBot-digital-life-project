"""D213：主网页请求不设前端超时，等待时原地显示明确状态。"""

import re
from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser
from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script


def _api_responses(timeline_delay_ms: int = 0) -> str:
    """合成只读页面接口；延迟由测试控制，不连真实后端。"""
    return f"""(() => {{
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const control = window.__waitTest = {{
    timelineDelayMs: {timeline_delay_ms}, timelineStartedAt: 0, timelineAborted: false,
  }};
  const json = data => new Response(JSON.stringify(data),
    {{headers: {{'Content-Type': 'application/json'}}}});
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  window.fetch = async (input, options = {{}}) => {{
    const url = new URL(input, location.href);
    if (!url.pathname.startsWith('/api/')) return native(input, options);
    if (url.pathname === '/api/status') return native(input, options);
    if (url.pathname === '/api/timeline') {{
      control.timelineStartedAt = performance.now();
      options.signal?.addEventListener('abort', () => {{ control.timelineAborted = true; }});
      if (control.timelineDelayMs) await sleep(control.timelineDelayMs);
      return json({{records: [{{id: 1, time: '2026-11-29T00:00:00Z', actor: 'me',
        event_type: 'message', visibility: 'user_only', metadata: {{}},
        content: '慢请求最终渲染'}}],
        summary: {{}}, context: {{boundary_id: null}}, next_before_id: null}});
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
        browser.command("Page.addScriptToEvaluateOnNewDocument",
                        source=_api_responses(timeline_delay_ms=12000))
        browser.open("timeline", width=1280, height=900)
        result = browser.evaluate("""(async () => {
          """ + WAIT_FOR + """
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
        })()""")
        assert result["elapsed"] >= 11000


@pytest.mark.browser
def test_slow_page_read_shows_waiting_seconds(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument",
                        source=_api_responses(timeline_delay_ms=3500))
        browser.open("timeline", width=1280, height=900)
        result = browser.evaluate("""(async () => {
          """ + WAIT_FOR + """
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
        })()""")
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

