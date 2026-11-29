"""D206 启动预热：遮罩进度、并发上限、失败重试/带说明进入、只读和开关。"""

import re

from tests.web.test_page_script import ROOT, run_page_script

SETUP = """
state.loggedIn = true;
state.incrementalUpdates = false;
const settle = async (turns = 8) => {
  for (let index = 0; index < turns; index += 1) await new Promise(setImmediate);
};
const waitFor = async (predicate, label) => {
  for (let turn = 0; turn < 400; turn += 1) {
    if (predicate()) return;
    await new Promise(setImmediate);
  }
  throw Error('等待超时：' + label);
};
const stubAll = factory => {
  for (const name of WARMUP_PAGES) PAGE_PREFETCH[name] = factory(name);
};
"""


def test_warmup_overlay_progress_and_enter() -> None:
    run_page_script(
        SETUP
        + """
        const releases = new Map();
        stubAll(name => () => new Promise(resolve => releases.set(name, resolve)));
        PAGES.overview = {load: async () => {}};
        const pending = runStartupWarmup('#overview');
        assert.equal($('warmup-overlay').classList.contains('hidden'), false);
        assert.equal($('warmup-title').textContent, '正在准备');
        assert.equal($('warmup-progress').textContent, `正在准备 0/${WARMUP_PAGES.length}`);
        assert.equal($('app').inert, true);
        await settle();
        assert.equal(releases.size, 3);
        releases.get(WARMUP_PAGES[0])();
        await settle();
        assert.equal($('warmup-progress').textContent, `正在准备 1/${WARMUP_PAGES.length}`);
        for (let remaining = WARMUP_PAGES.length - 1; remaining > 0; remaining -= 1) {
          const [name, resolve] = releases.entries().next().value;
          releases.delete(name);
          resolve();
          await settle();
        }
        assert.equal(await pending, 'ready');
        assert.equal($('warmup-overlay').classList.contains('hidden'), true);
        assert.equal($('app').inert, false);
        assert.equal(state.page, 'overview');
        """
    )


def test_warmup_concurrency_limit() -> None:
    run_page_script(
        SETUP
        + """
        let active = 0, maximum = 0;
        stubAll(() => async () => {
          active += 1;
          maximum = Math.max(maximum, active);
          await new Promise(setImmediate);
          active -= 1;
        });
        const results = await warmUpPages(WARMUP_PAGES);
        assert.equal(maximum, 3);
        assert.equal(results.length, WARMUP_PAGES.length);
        assert.ok(results.every(result => result.ok && result.error === ''));
        assert.deepEqual(results.map(result => result.name), WARMUP_PAGES);
        """
    )


def test_warmup_failure_lists_items_and_retry() -> None:
    run_page_script(
        SETUP
        + """
        let inboxCalls = 0;
        stubAll(name => async () => {
          if (name !== 'inbox') return;
          inboxCalls += 1;
          if (inboxCalls === 1) {
            const error = new Error('平台会话读取失败。');
            error.status = 500;
            throw error;
          }
        });
        PAGES.overview = {load: async () => {}};
        const pending = runStartupWarmup('#overview');
        await waitFor(() => !$('warmup-retry').classList.contains('hidden'), '没有停在失败状态');
        assert.equal($('warmup-title').textContent, '未能全部准备好');
        assert.equal($('warmup-progress').textContent,
          `已准备 ${WARMUP_PAGES.length - 1}/${WARMUP_PAGES.length}`);
        const failures = $('warmup-failures');
        assert.equal(failures.classList.contains('hidden'), false);
        assert.equal(failures.children.length, 1);
        assert.equal(failures.children[0].children[0].textContent, '平台');
        assert.equal(failures.children[0].children[1].textContent, '平台会话读取失败。');
        assert.equal($('warmup-enter').textContent, '进入（1 项未准备好）');
        assert.equal(state.page, '');
        $('warmup-retry').listeners.click[0]();
        assert.equal(await pending, 'ready');
        assert.equal(inboxCalls, 2);
        assert.equal(state.page, 'overview');
        assert.equal($('warmup-overlay').classList.contains('hidden'), true);
        """
    )


def test_warmup_enter_with_failures() -> None:
    run_page_script(
        SETUP
        + """
        stubAll(name => async () => {
          if (name !== 'keys') return;
          const error = new Error('密钥库暂不可用。');
          error.status = 503;
          throw error;
        });
        PAGES.overview = {load: async () => {}};
        const pending = runStartupWarmup('#overview');
        await waitFor(() => !$('warmup-enter').classList.contains('hidden'), '没有提供进入按钮');
        $('warmup-enter').listeners.click[0]();
        assert.equal(await pending, 'entered');
        assert.equal(state.page, 'overview');
        assert.equal($('warmup-overlay').classList.contains('hidden'), true);
        """
    )


def test_warmup_stops_on_auth_failure() -> None:
    run_page_script(
        SETUP
        + """
        let calls = 0;
        stubAll(name => async () => {
          calls += 1;
          if (name !== 'overview') return;
          const error = new Error('登录已失效，请重新登录。');
          error.status = 401;
          throw error;
        });
        PAGES.overview = {load: async () => {}};
        assert.equal(await runStartupWarmup('#overview'), 'cancelled');
        assert.ok(calls <= 3, '登录失效后不应继续发出其余页面请求');
        assert.equal(state.loggedIn, false);
        assert.equal($('app').classList.contains('hidden'), true);
        assert.equal($('login').classList.contains('hidden'), false);
        assert.equal($('warmup-overlay').classList.contains('hidden'), true);
        assert.equal(state.page, '');
        """
    )


def test_warmup_is_read_only() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'people';
        location.hash = '#people';
        $('people-search').value = '合成搜索词';
        $('chat-log').scrollTop = 7;
        const requests = [];
        fetch = async (path, options) => {
          requests.push([path, options.method]);
          return reply(200, {enabled:true, records:[]});
        };
        const results = await warmUpPages(['persona', 'config']);
        assert.ok(results.every(result => result.ok));
        assert.deepEqual(requests, [['/api/settings', 'GET'], ['/api/config', 'GET']]);
        assert.equal(state.page, 'people');
        assert.equal(location.hash, '#people');
        assert.equal($('people-search').value, '合成搜索词');
        assert.equal($('chat-log').scrollTop, 7);
        """
    )


def test_warmup_respects_stale_marks() -> None:
    run_page_script(
        SETUP
        + """
        let releaseInbox;
        stubAll(name => async () => {
          if (name === 'timeline') {
            cacheWrite('timeline:probe', {sample:'预热数据'}, TIMELINE_CACHE_MS);
            return;
          }
          PAGE_PREFETCH[name] = PAGE_PREFETCH[name];
          if (name === 'inbox') await new Promise(resolve => { releaseInbox = resolve; });
        });
        PAGES.overview = {load: async () => {}};
        const pending = runStartupWarmup('#overview');
        await waitFor(() => cacheRead('timeline:probe') && releaseInbox, '预热没有开始');
        handleLiveEvent({topic:'timeline'});
        const marked = cacheRead('timeline:probe');
        assert.equal(marked.fresh, false);
        assert.equal(marked.data.sample, '预热数据');
        releaseInbox();
        await pending;
        const kept = cacheRead('timeline:probe');
        assert.equal(kept.data.sample, '预热数据');
        assert.equal(kept.fresh, false);
        assert.equal(state.page, 'overview');
        """
    )


def test_warmup_prefetches_people_and_memory_first_page() -> None:
    run_page_script(
        SETUP
        + """
        const requests = [];
        fetch = async (path, options) => {
          requests.push([path, options.method]);
          return reply(200, {enabled:true, special:[], robots:[], others:[], items:[], total:0});
        };
        let memoryWarm = null;
        window.prefetchMemoryFirstPage = async warm => { memoryWarm = warm; };
        const results = await warmUpPages(['people', 'memory']);
        assert.ok(results.every(result => result.ok));
        assert.deepEqual(requests, [['/api/people/overview', 'GET']]);
        assert.equal(cacheRead('people', PEOPLE_CACHE_MS).fresh, true);
        assert.equal(memoryWarm, true);
        """
    )


def test_warmup_preloads_learning_workbench() -> None:
    run_page_script(
        SETUP
        + """
        let loads = 0;
        window.preloadLearningWorkbench = async () => { loads += 1; };
        await PAGE_PREFETCH.learning();
        assert.equal(loads, 0);
        const results = await warmUpPages(['learning']);
        assert.ok(results[0].ok);
        assert.equal(loads, 1);
        window.preloadLearningWorkbench = async () => { throw new Error('样式加载失败（500）。'); };
        const failed = await warmUpPages(['learning']);
        assert.equal(failed[0].ok, false);
        assert.equal(failed[0].error, '样式加载失败（500）。');
        """
    )


def test_warmup_disabled_by_prefetch_switch() -> None:
    run_page_script(
        SETUP
        + """
        window.__aureusSetPagePrefetch(false);
        let calls = 0;
        stubAll(() => async () => { calls += 1; });
        PAGES.overview = {load: async () => {}};
        assert.equal(await runStartupWarmup('#overview'), 'disabled');
        assert.equal(calls, 0);
        assert.equal(state.page, 'overview');
        assert.equal($('warmup-overlay').classList.contains('hidden'), true);
        assert.equal($('app').inert, false);
        """
    )


def test_warmup_covers_all_nav_pages() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    nav = re.findall(r'class="nav-item" data-page="([^"]+)"', html)
    assert len(nav) == 14
    run_page_script(
        SETUP
        + f"""
        const nav = {repr(nav).replace("'", '"')};
        assert.deepEqual(WARMUP_PAGES, nav);
        assert.ok(WARMUP_PAGES.every(name => typeof PAGE_PREFETCH[name] === 'function'));
        assert.deepEqual(Object.keys(WARMUP_LABELS), WARMUP_PAGES);
        """
    )
