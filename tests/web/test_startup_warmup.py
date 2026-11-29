"""D220：启动不再全屏预热；登录后直接显示哈希页或总览。"""

from tests.web.test_page_script import ROOT, run_page_script

SETUP = """
state.loggedIn = false;
const requested = [];
const pageLoads = [];
fetch = async path => {
  requested.push(path);
  if (path === '/api/status') return reply(200, {});
  return reply(200, {enabled:true, records:[]});
};
PAGES.overview = {load: async () => { pageLoads.push('overview'); }};
PAGES.people = {load: async () => { pageLoads.push('people'); }};
"""


def test_enter_loads_only_the_hash_page() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#people';
        await enter();
        assert.equal(state.page, 'people');
        assert.deepEqual(pageLoads, ['people']);
        assert.deepEqual(requested, ['/api/status']);
        assert.equal($('app').classList.contains('hidden'), false);
        assert.ok(!$('app').inert);
        """
    )


def test_default_password_only_opens_the_password_change_view() -> None:
    run_page_script(
        """
        const pageLoads = [];
        fetch = async () => reply(200, {must_change_password:true});
        PAGES.overview = {load: async () => { pageLoads.push('overview'); }};
        location.hash = '#overview';
        await enter();
        assert.equal(state.loggedIn, false);
        assert.deepEqual(pageLoads, []);
        assert.equal($('app').classList.contains('hidden'), true);
        assert.equal($('change').classList.contains('hidden'), false);
        """
    )


def test_startup_warmup_and_its_overlay_are_gone() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    for symbol in (
        "runStartupWarmup",
        "WARMUP_PAGES",
        "WARMUP_LABELS",
        "WARMUP_BACKFILL_ITEM",
        "warmup-overlay",
        "warmup-title",
        "warmup-retry",
        "warmup-enter",
        "waitForWorkbenchIds",
        "showWarmupFailures",
        "preloadLearningWorkbench",
    ):
        assert symbol not in html
