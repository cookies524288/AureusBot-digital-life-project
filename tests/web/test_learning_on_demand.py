"""D220/D221：学习工作台只在进入学习页时加载，编号整理状态显示在学习页内。"""

from tests.web.test_page_script import run_page_script

SETUP = """
state.loggedIn = false;
const settle = async (turns = 12) => {
  for (let index = 0; index < turns; index += 1) await new Promise(setImmediate);
};
const requested = [];
const statuses = [];
fetch = async (path, options) => {
  requested.push(path);
  if (path === '/api/status') return reply(200, {});
  if (path === '/api/webui/workbench-ids/status') {
    return reply(200, statuses.shift() || {done:0, total:0, finished:true, error:null});
  }
  if (path === '/learning-workbench/workbench.css') {
    return {ok:true, status:200, text: async () => ''};
  }
  return reply(200, {enabled:true, records:[]});
};
PAGES.overview = {load: async () => {}};
"""


def test_learning_workbench_not_loaded_at_entry() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#overview';
        await enter();
        await settle();
        assert.equal($('learning-workbench-host').shadowRoot, undefined);
        assert.equal(requested.some(path => path.startsWith('/learning-workbench/')), false);
        assert.equal(requested.includes('/api/webui/workbench-ids/status'), false);
        """
    )


def test_learning_workbench_loads_on_enter() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#overview';
        await enter();
        await settle();
        await PAGES.learning.load();
        await settle();
        assert.equal(requested.includes('/learning-workbench/workbench.css'), true);
        assert.equal(requested.includes('/api/webui/workbench-ids/status'), true);
        """
    )


def test_learning_backfill_status_shown_and_cleared() -> None:
    run_page_script(
        SETUP
        + """
        statuses.push(
          {done:1, total:3, finished:false, error:null},
          {done:3, total:3, finished:true, error:null});
        state.loggedIn = true;
        state.page = 'learning';
        let refreshed = 0;
        window.addEventListener('aureus-learning-refresh', () => { refreshed += 1; });
        await PAGES.learning.load();
        await settle();
        const node = $('learning-backfill-status');
        assert.equal(node.classList.contains('hidden'), false);
        assert.equal(node.textContent, '正在整理学习资料 1/3');
        assert.equal(timers.length, 1, '未完成时应每秒查询一次');
        timers.pop()();
        await settle();
        assert.equal(node.textContent, '');
        assert.equal(node.classList.contains('hidden'), true);
        assert.equal(refreshed, 1, '整理完成后应通知工作台刷新当前列表');
        assert.equal(timers.length, 0, '完成后应停止轮询');
        """
    )


def test_learning_backfill_failure_shows_reason_and_stops() -> None:
    run_page_script(
        SETUP
        + """
        statuses.push({done:1, total:3, finished:false, error:'数据库只读'});
        state.loggedIn = true;
        state.page = 'learning';
        await PAGES.learning.load();
        await settle();
        const node = $('learning-backfill-status');
        assert.equal(node.classList.contains('hidden'), false);
        assert.equal(node.textContent,
          '整理学习资料失败：数据库只读（后台任务不会自动重试，请重启 Aureus 后再试）');
        assert.equal(timers.length, 0, '失败后不应自动重试');
        """
    )


def test_workbench_status_only_on_learning_page() -> None:
    run_page_script(
        SETUP
        + """
        location.hash = '#overview';
        await enter();
        await settle();
        assert.equal(requested.includes('/api/webui/workbench-ids/status'), false);
        await PAGES.learning.load();
        await settle();
        assert.equal(requested.includes('/api/webui/workbench-ids/status'), true);
        """
    )


def test_learning_backfill_watch_stops_on_leave() -> None:
    run_page_script(
        SETUP
        + """
        statuses.push({done:1, total:3, finished:false, error:null});
        state.loggedIn = true;
        state.page = 'learning';
        await PAGES.learning.load();
        await settle();
        assert.equal(timers.length, 1);
        PAGES.learning.leave();
        assert.equal(timers.length, 0);
        assert.equal($('learning-backfill-status').classList.contains('hidden'), true);
        assert.equal($('learning-backfill-status').textContent, '');
        """
    )
