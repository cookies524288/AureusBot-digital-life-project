"""D220/D221：登录或刷新后当前页先开，其它页空闲时一页一页后台预取。"""

from tests.web.test_page_script import ROOT, run_page_script

SETUP = """
state.loggedIn = false;
const settle = async (turns = 12) => {
  for (let index = 0; index < turns; index += 1) await new Promise(setImmediate);
};
const requested = [];
const pageLoads = [];
fetch = async path => {
  requested.push(path);
  if (path === '/api/status') return reply(200, {});
  return reply(200, {enabled:true, records:[]});
};
PAGES.overview = {load: async () => { pageLoads.push('overview'); }};
PAGES.people = {load: async () => { pageLoads.push('people'); }};
PAGES.timeline = {load: async () => { pageLoads.push('timeline'); }};
"""


def test_enter_shows_current_page_without_warmup() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#people';
        await enter();
        assert.equal(state.loggedIn, true);
        assert.equal($('app').classList.contains('hidden'), false);
        assert.equal($('app').inert, undefined);
        assert.equal(state.page, 'people');
        assert.deepEqual(pageLoads, ['people']);
        assert.deepEqual(requested, ['/api/status']);
        """
    )


def test_invalid_hash_falls_back_to_overview() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#not-a-page';
        await enter();
        assert.equal(state.page, 'overview');
        assert.deepEqual(pageLoads, ['overview']);
        """
    )


def test_current_page_failure_does_not_block_other_pages() -> None:
    run_page_script(
        SETUP
        + """
        PAGES.overview = {load: async () => {
          fail({ok:false, status:500, data:{detail:'总览读取失败。'}, aborted:false});
        }};
        location.hash = '#overview';
        await enter();
        assert.equal(state.page, 'overview');
        assert.equal($('toasts').children[0].children[0].children[0].textContent,
          '总览读取失败。');
        await showPage('timeline');
        assert.equal(state.page, 'timeline');
        assert.deepEqual(pageLoads, ['timeline']);
        """
    )


def test_idle_prefetch_is_non_blocking_and_one_at_a_time() -> None:
    run_page_script(
        SETUP
        + """
        const pending = new Map();
        let active = 0, maximum = 0;
        for (const name of ['timeline', 'inbox', 'persona']) {
          PAGE_PREFETCH[name] = () => {
            active += 1;
            maximum = Math.max(maximum, active);
            return new Promise(resolve => pending.set(name, () => { active -= 1; resolve(); }));
          };
        }
        location.hash = '#overview';
        await enter();
        assert.deepEqual(pageLoads, ['overview']);
        assert.equal(active, 0, '当前页加载完成后才允许开始空闲预取');
        assert.equal(timers.length, 1, '当前页加载完成后应排一次空闲预取');
        timers.pop()();
        await settle();
        assert.deepEqual([...pending.keys()], ['timeline']);
        assert.equal(active, 1);
        assert.equal(timers.length, 0, '上一页没取完时不应排下一页');
        pending.get('timeline')();
        await settle();
        assert.equal(timers.length, 1);
        timers.pop()();
        await settle();
        assert.deepEqual([...pending.keys()], ['timeline', 'inbox']);
        assert.equal(maximum, 1, '同一时间只应有一页预取在途');
        window.__aureusSetPagePrefetch(false);
        assert.equal(timers.length, 0, '关闭预取时应取消尚未开始的空闲预取');
        pending.get('inbox')();
        await settle();
        assert.equal(timers.length, 0);
        assert.deepEqual([...pending.keys()], ['timeline', 'inbox']);
        """
    )


def test_startup_no_longer_has_warmup_code() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    for symbol in (
        "runStartupWarmup",
        "WARMUP_PAGES",
        "warmup-overlay",
        "waitForWorkbenchIds",
        "preloadLearningWorkbench",
    ):
        assert symbol not in html
