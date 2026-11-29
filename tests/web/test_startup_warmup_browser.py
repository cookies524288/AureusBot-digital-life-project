"""浏览器内的启动预热：14 页只读请求、并发上限与合成数据下的耗时（D206）。"""

import json
from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import WORKBENCH_RESPONSES, _open_browser

pytestmark = pytest.mark.browser

API_RESPONSES = """(() => {
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const requests = [];
  window.__warmupRequests = requests;
  const json = data => new Response(JSON.stringify(data),
    {headers: {'Content-Type': 'application/json'}});
  window.fetch = async (input, options = {}) => {
    const url = new URL(input, location.href);
    if (!url.pathname.startsWith('/api/') || url.pathname === '/api/status') {
      return native(input, options);
    }
    requests.push({path: url.pathname, query: Object.fromEntries(url.searchParams),
      method: options.method || 'GET'});
    if (url.pathname === '/api/webui/workbench-ids/status') {
      return json({done: 0, total: 0, finished: true, error: null});
    }
    if (url.pathname === '/api/history') return json([]);
    if (url.pathname === '/api/timeline') {
      return json({records: [], summary: {}, next_before_id: null});
    }
    if (url.pathname === '/api/inbox/conversations') {
      return json({enabled: true, conversations: [], archives: []});
    }
    if (url.pathname === '/api/people/overview') {
      return json({enabled: true, special: [], robots: [], others: [], can_change_special: false});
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

WARMUP = """(async () => {
  const wait = async (predicate, message) => {
    const deadline = performance.now() + 8000;
    while (performance.now() < deadline) {
      if (predicate()) return;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw Error(message);
  };
  await wait(() => typeof window.preloadLearningWorkbench === 'function'
    && !document.getElementById('app').classList.contains('hidden'), '登录后没有预热入口');
  window.__aureusSetPagePrefetch(true);
  const originals = {};
  for (const name of WARMUP_PAGES) originals[name] = PAGE_PREFETCH[name];
  const durations = {};
  let active = 0, maximum = 0;
  for (const name of WARMUP_PAGES) {
    PAGE_PREFETCH[name] = async (...args) => {
      active += 1;
      maximum = Math.max(maximum, active);
      const started = performance.now();
      try { return await originals[name](...args); }
      finally { active -= 1; durations[name] = performance.now() - started; }
    };
  }
  const before = {page: state.page, hash: location.hash,
    search: document.getElementById('people-search').value,
    scroll: document.getElementById('chat-log').scrollTop};
  const started = performance.now();
  const results = await warmUpPages(WARMUP_PAGES);
  const totalMs = performance.now() - started;
  const failed = results.filter(result => !result.ok);
  if (failed.length) throw Error('预热失败 ' + JSON.stringify(failed));
  if (maximum > 3) throw Error('并发超过 3：' + maximum);
  const methods = [...new Set(window.__warmupRequests.map(row => row.method))];
  if (methods.some(method => method !== 'GET')) throw Error('预热发了非 GET：' + methods);
  if (state.page !== before.page || location.hash !== before.hash
      || document.getElementById('people-search').value !== before.search
      || document.getElementById('chat-log').scrollTop !== before.scroll) {
    throw Error('预热改变了页面状态');
  }
  const paths = new Set(window.__warmupRequests.map(row => row.path));
  for (const path of ['/api/overview', '/api/history', '/api/inbox/conversations',
    '/api/people/overview', '/api/resources/memory', '/api/settings', '/api/models',
    '/api/keys', '/api/prompts', '/api/config']) {
    if (!paths.has(path)) throw Error('缺少页面预算请求 ' + path);
  }
  const memory = window.__warmupRequests.find(row => row.path === '/api/resources/memory');
  if (memory.query.offset !== '0') throw Error('长期记忆预热不是默认第一页');
  if (window.fixture.requests.some(row => row.method !== 'GET')) {
    throw Error('学习工作台预取发了非 GET');
  }
  const webui = path => window.fixture.requests
    .some(row => row.path === path && row.page === 1);
  for (const path of ['/expression/list', '/jargon/list', '/emoji/list']) {
    if (!webui(path)) throw Error('没有预取 ' + path);
  }
  if (!window.fixture.requests.some(row => row.path === '/emoji/stats/summary')) {
    throw Error('没有预取表情统计');
  }
  const slowest = Object.entries(durations).sort((left, right) => right[1] - left[1])
    .slice(0, 3).map(([name, ms]) => [name, Math.round(ms)]);
  return {total: Math.round(totalMs), maximum, requests: window.__warmupRequests.length,
    pages: results.length, slowest};
})()"""


def test_startup_warmup_is_read_only_and_reports_timing(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=API_RESPONSES)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        browser.open("overview", width=1440, height=900)
        result = browser.evaluate(WARMUP)
        print("WARMUP_TIMING " + json.dumps(result, ensure_ascii=False))
        assert result["pages"] == 14
        assert result["maximum"] == 3
        assert result["total"] >= 0
        assert len(result["slowest"]) == 3
