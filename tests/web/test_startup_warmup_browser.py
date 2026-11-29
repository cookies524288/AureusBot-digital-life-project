"""浏览器内的页面优先进入：刷新不出现全屏预热，慢接口只影响目标页（D220）。"""

from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import _open_browser

pytestmark = pytest.mark.browser

API_RESPONSES = """(() => {
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const control = window.__entryTest = {peopleStartedAt: 0};
  const json = (data, status = 200) => new Response(JSON.stringify(data),
    {status, headers: {'Content-Type': 'application/json'}});
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  window.fetch = async (input, options = {}) => {
    const url = new URL(input, location.href);
    if (!url.pathname.startsWith('/api/') || url.pathname === '/api/status') {
      return native(input, options);
    }
    if (url.pathname === '/api/people/overview') {
      control.peopleStartedAt = performance.now();
      await sleep(5000);
      return json({enabled: true, special: [], robots: [], others: [], can_change_special: false});
    }
    if (url.pathname === '/api/history') return json([]);
    if (url.pathname === '/api/timeline') {
      return json({records: [], summary: {}, next_before_id: null});
    }
    if (url.pathname === '/api/inbox/conversations') {
      return json({enabled: true, conversations: [], archives: []});
    }
    if (url.pathname === '/api/resources/memory') {
      return json({enabled: true, items: [], total: 0, counts: {}});
    }
    return json({});
  };
  window.WebSocket = class {
    static OPEN = 1;
    constructor() { this.readyState = 0; }
    close() {}
  };
})()"""


def test_refresh_no_full_screen_warmup(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=API_RESPONSES)
        browser.open("overview", width=1440, height=900, warmup=True)
        result = browser.evaluate(
            """(async () => {
          const wait = async (predicate, message) => {
            const deadline = performance.now() + 10000;
            while (performance.now() < deadline) {
              if (predicate()) return;
              await new Promise(resolve => setTimeout(resolve, 25));
            }
            throw Error(message);
          };
          await wait(() => typeof state !== 'undefined' && state.loggedIn
            && state.page === 'overview', '没有进入总览');
          if (document.getElementById('warmup-overlay')) throw Error('仍有全屏预热遮罩');
          if (document.getElementById('app').inert) throw Error('主界面仍不可操作');
          if (document.getElementById('app').classList.contains('hidden')) {
            throw Error('主界面没有显示');
          }
          const started = performance.now();
          document.querySelector('.nav-item[data-page="people"]').click();
          await wait(() => state.page === 'people'
            && document.getElementById('page-people').classList.contains('active'),
            '没有切到人际');
          await wait(() => window.__entryTest.peopleStartedAt > 0, '人际概览没有开始读取');
          if (document.getElementById('page-wait-status').classList.contains('hidden') === false
              && document.getElementById('app').inert) {
            throw Error('慢请求把整页挡住了');
          }
          document.querySelector('.nav-item[data-page="timeline"]').click();
          await wait(() => state.page === 'timeline'
            && document.getElementById('page-timeline').classList.contains('active'),
            '人际慢请求挡住了切页');
          if (document.getElementById('warmup-overlay')) throw Error('切页出现预热遮罩');
          if (document.getElementById('app').inert) throw Error('切页后不可操作');
          return {elapsed: Math.round(performance.now() - started)};
        })()"""
        )
        assert result["elapsed"] >= 0
