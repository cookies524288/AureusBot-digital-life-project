"""D213：主网页请求不设前端超时，等待时原地显示明确状态。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser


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
