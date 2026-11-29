"""用独立浏览器验收学习工作台的表情审批与慢列表提示；API 全部由合成响应拦截。"""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BROWSER_SPEC = importlib.util.spec_from_file_location(
    "aureus_d111_review_browser", Path(__file__).with_name("test_resource_browser.py")
)
assert _BROWSER_SPEC is not None and _BROWSER_SPEC.loader is not None
_BROWSER_MODULE = importlib.util.module_from_spec(_BROWSER_SPEC)
_BROWSER_SPEC.loader.exec_module(_BROWSER_MODULE)
Browser = _BROWSER_MODULE.Browser
_open_browser = _BROWSER_MODULE._open_browser

FIXTURES = """(() => {
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const requests = [];
  const held = new Map();
  const errors = [];
  const verdicts = {};
  const serverItems = {};
  const serverMessages = {};
  const reviewFailures = {};
  const networkFailures = new Set();
  const control = window.fixture = {
    requests, errors, held, verdicts, serverItems, serverMessages, reviewFailures,
    networkFailures, holdReviews: new Set(), reviewDelay: 0, holdExpression: false,
    release: name => {
      const resolve = held.get(name);
      if (!resolve) throw Error('没有挂起的 ' + name);
      held.delete(name);
      resolve();
    },
  };
  window.addEventListener('error', event => errors.push(event.message));
  const expression = page => ({ id:page, situation:`合成情境 ${page}`, style:`合成表达 ${page}`,
    last_active_time:1, chat_id:'synthetic', create_date:1, checked:false, modified_by:null });
  const jargon = {id:1, content:'合成黑话', meaning:'合成释义', session_id:'synthetic',
    session_ids:['synthetic'], chat_name:'合成会话', chat_names:['合成会话'], count:1,
    is_jargon:true, is_complete:true, is_global:false, created_by:'ai',
    created_timestamp:1, updated_timestamp:1};
  const emoji = id => ({id, emoji_hash:`synthetic-${id}`, full_path:'', format:'png',
    description:`合成表情 ${id}`, usage_count:0, query_count:0, record_time:1, register_time:null,
    last_used_time:null, emotion:null, is_registered:false, is_banned:false, status:'unknown',
    review:verdicts[id] || 'unreviewed'});
  window.fetch = async (input, options={}) => {
    const url = new URL(input, location.href);
    if (url.origin !== location.origin) throw Error('Unexpected external request');
    if (!url.pathname.startsWith('/api/webui/')) return native(input, options);
    const method = options.method || 'GET';
    const path = url.pathname.slice('/api/webui'.length);
    const page = Number(url.searchParams.get('page')) || 1;
    const body = options.body && JSON.parse(options.body);
    requests.push({method, path, page, body, at:performance.now(),
      query:Object.fromEntries(url.searchParams)});
    const result = data => Response.json({success:true, data});
    const listing = (data, total) => Response.json({success:true, data, total, page, page_size:24});
    if (path.endsWith('/chats') || path.endsWith('/chat-targets')) return result([{
      chat_id:'synthetic', session_id:'synthetic', chat_name:'合成会话', platform:'web',
      is_group:false, use_expression:true, enable_learning:true,
    }]);
    if (path.endsWith('/groups')) return result([]);
    const review = path.match(/^\\/emoji\\/(\\d+)\\/review$/);
    if (review) {
      const id = Number(review[1]);
      if (method !== 'PATCH') throw Error('Expected PATCH');
      if (networkFailures.has(id)) throw new TypeError('Failed to fetch');
      const respond = () => {
        if (reviewFailures[id]) {
          return Response.json({detail:reviewFailures[id]}, {status:409});
        }
        verdicts[id] = body.verdict;
        return Response.json({success:true,
          data:{...emoji(id), review:body.verdict, ...(serverItems[id] || {})},
          message:serverMessages[id] || '已保存表情审批。'});
      };
      if (control.reviewDelay > 0 || control.holdReviews.has(id)) {
        return new Promise(resolve => held.set('review-' + id, resolve)).then(respond);
      }
      return respond();
    }
    switch (path) {
      case '/expression/list': {
        const response = listing([expression(page)], 160);
        if (control.holdExpression && page === 1) {
          return new Promise(resolve => held.set('expression', () => resolve(response)));
        }
        return response;
      }
      case '/expression/stats/summary':
        return result({total:160,recent_7days:1,chat_count:1,top_chats:{}});
      case '/expression/clusters':
        return Response.json({success:true, index_exists:false, clusters:[], sample_count:0,
          total_clusters:0, offset:0, limit:50, next_offset:null});
      case '/expression/runtime/vectors/spaces':
        return Response.json({success:true, items:[], state:'empty'});
      case '/expression/vector-build-progress':
        return Response.json({status:'completed', completed:8, total:8, percent:100});
      case '/jargon/list': return listing([jargon], 1);
      case '/jargon/stats/summary':
        return result({total:1,confirmed_jargon:1,confirmed_not_jargon:0,
        manual_jargon:0,pending:0,global_count:0,complete_count:1,chat_count:1,top_chats:{}});
      case '/emoji/list':
        return listing(page === 1 ? [emoji(1), emoji(2)] : [emoji(page * 100)], 160);
      case '/emoji/stats/summary': return result({total:2,registered:0,unregistered:2,banned:0,
        known:0,unknown:2,adopted:0,discarded:0,candidate_count:2,formats:{png:2},top_used:[]});
      default: return Response.json({detail:'未提供测试端点'}, {status:404});
    }
  };
})()"""

PRELUDE = """
  const wait = async (test, message) => {
    const deadline = performance.now() + 8000;
    while (performance.now() < deadline) {
      const value = test();
      if (value) return value;
      await new Promise(resolve => setTimeout(resolve, 25));
    }
    throw Error(typeof message === 'function' ? message() : message);
  };
  await wait(() => document.querySelector('#page-learning.active'), '合成登录后未打开学习页');
  const host = await wait(() => document.querySelector('#learning-workbench-host')?.shadowRoot,
    '缺少内联学习工作台');
  const doc = () => host;
  const visible = node => node.getClientRects().length > 0;
  const find = selector => [...doc().querySelectorAll(selector)].find(visible);
  const text = value => host.getElementById('root')?.innerText.includes(value);
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const control = window.fixture;
  const count = path => control.requests.filter(item => item.path === path).length;
  const tab = label => [...doc().querySelectorAll('[role=tab]')]
    .find(node => visible(node) && node.textContent.includes(label));
  const activate = async label => {
    const target = await wait(() => tab(label), `缺少${label}页签`);
    target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
    await wait(() => target.getAttribute('aria-selected') === 'true', `${label}页签未激活`);
  };
  const openEmoji = async () => {
    await activate('表情');
    await wait(() => text('合成表情 1') && text('合成表情 2'), '表情列表没有加载');
  };
  const trigger = label => find(`[aria-label="${label}"]`);
  const approvalPanel = async label => {
    const button = await wait(() => trigger(label), '缺少审批入口：' + label);
    const panel = () => {
      const id = button.getAttribute('aria-controls');
      const node = id ? doc().getElementById(id) : null;
      return node && visible(node) ? node : null;
    };
    if (!panel()) {
      button.click();
      return wait(panel, '缺少审批浮层：' + label);
    }
    return panel();
  };
  const approve = async label => {
    const panel = await approvalPanel(label);
    const button = await wait(() => [...panel.querySelectorAll('button')]
      .find(node => node.textContent.trim() === '通过' && !node.disabled), '缺少通过按钮');
    button.click();
    return button;
  };
"""


def _run(browser: Browser, script: str) -> None:
    browser.evaluate(f"(async () => {{{PRELUDE}{script}}})()")


def _open(browser: Browser, *, width: int = 1440) -> None:
    browser.command("Page.addScriptToEvaluateOnNewDocument", source=FIXTURES)
    browser.open("learning", width=width, height=1000)


def test_emoji_review_updates_immediately(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          control.reviewDelay = 2000;
          await approve('表情审批 · 未审 · 合成表情 1');
          await new Promise(resolve => setTimeout(resolve, 100));
          check(trigger('表情审批 · 已通过 · 合成表情 1'), '点击后 100 毫秒内未显示新状态');
          check(control.held.has('review-1'), '审批响应应仍被延迟');
          check(text('合成表情 1'), '乐观更新不应把卡片移出列表');
        """,
        )


def test_emoji_review_other_cards_clickable(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          control.reviewDelay = 2000;
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => trigger('表情审批 · 未审 · 合成表情 2'), '第二张被乐观更新');
          const firstPanel = await approvalPanel('表情审批 · 已通过 · 合成表情 1');
          await wait(() => [...firstPanel.querySelectorAll('button')]
            .some(button => button.textContent.trim() === '通过' && button.disabled),
            '进行中的审批按钮应禁用');
          await approve('表情审批 · 未审 · 合成表情 2');
          await wait(() => control.requests.some(item => item.path === '/emoji/2/review'),
            '其它卡片审批没有发出请求');
        """,
        )


def test_emoji_review_success_uses_server_item(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          control.serverItems[1] = {description:'服务端描述', waiting_registration:true,
            registration_block_reason:null};
          control.serverMessages[1] = '已审核、待登记：请先补充表情描述。';
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => trigger('表情审批 · 已通过 · 服务端描述'),
            '成功后未替换为服务端返回的这一条');
          await wait(() => text('已审核 · 待登记'), '缺少待登记说明');
          await wait(() => text('已审核、待登记：请先补充表情描述。'), '缺少服务端说明文字');
        """,
        )


def test_emoji_review_failure_rolls_back_and_shows_reason(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          control.reviewFailures[1] = '合成审批冲突';
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => text('审批失败：合成审批冲突'), '卡片上未显示失败原因');
          await wait(() => trigger('表情审批 · 未审 · 合成表情 1'), '失败后未恢复原状态');
          const close = [...doc().querySelectorAll('[role=alert] button')]
            .find(node => node.textContent.trim() === '关闭');
          check(close, '失败提示缺少关闭操作');
          close.click();
          await wait(() => !text('审批失败：合成审批冲突'), '关闭后失败提示仍在');
          control.networkFailures.add(1);
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => text('审批失败：连不上服务'), '网络失败未显示连不上服务');
          await wait(() => trigger('表情审批 · 未审 · 合成表情 1'), '网络失败后未恢复原状态');
        """,
        )


def test_failed_review_does_not_undo_other_success(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          control.holdReviews.add(1);
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => control.held.has('review-1'), '1 号审批没有挂起');
          await approve('表情审批 · 未审 · 合成表情 2');
          await wait(() => control.verdicts[2] === 'approved', '2 号审批没有成功');
          check(trigger('表情审批 · 已通过 · 合成表情 2'), '2 号没有显示已通过');
          control.reviewFailures[1] = '合成审批冲突';
          control.release('review-1');
          await wait(() => text('审批失败：合成审批冲突'), '1 号失败原因没有显示');
          await wait(() => trigger('表情审批 · 未审 · 合成表情 1'), '1 号没有回滚');
          check(trigger('表情审批 · 已通过 · 合成表情 2'),
            '1 号回滚覆盖了 2 号已经成功的审批结果');
        """,
        )


def test_consecutive_reviews_refresh_stats_once(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          const baseline = count('/emoji/stats/summary');
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => control.verdicts[1] === 'approved', '第一张没有审批成功');
          await new Promise(resolve => setTimeout(resolve, 1000));
          await approve('表情审批 · 未审 · 合成表情 2');
          await wait(() => control.verdicts[2] === 'approved', '第二张没有审批成功');
          const lastApprovedAt = performance.now();
          await new Promise(resolve => setTimeout(resolve, 600));
          check(count('/emoji/stats/summary') === baseline, '最后一次审批后 1.5 秒内不应刷新统计');
          await wait(() => count('/emoji/stats/summary') > baseline, '统计没有刷新');
          check(count('/emoji/stats/summary') === baseline + 1, '连续审批应只刷新一次统计');
          check(performance.now() - lastApprovedAt >= 1400, '统计刷新早于最后一次审批的 1.5 秒');
        """,
        )


def test_review_does_not_refetch_list(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _open(browser)
        _run(
            browser,
            """
          await openEmoji();
          const pendingFilter = [...doc().querySelectorAll('button')]
            .find(node => visible(node) && node.textContent.trim() === '待审核');
          check(pendingFilter, '缺少待审核筛选');
          pendingFilter.click();
          await wait(() => control.requests.some(item => item.path === '/emoji/list'
            && item.query.review === 'unreviewed'), '待审核筛选没有生效');
          await wait(() => text('合成表情 1'), '待审核列表没有加载');
          await new Promise(resolve => setTimeout(resolve, 300));
          const currentPage = () => control.requests.filter(item =>
            item.path === '/emoji/list' && item.page === 1
            && item.query.review === 'unreviewed').length;
          const before = currentPage();
          await approve('表情审批 · 未审 · 合成表情 1');
          await wait(() => trigger('表情审批 · 已通过 · 合成表情 1'), '审批结果没有显示');
          await new Promise(resolve => setTimeout(resolve, 300));
          check(currentPage() === before, '审批成功后重新拉取了当前列表');
          check(text('合成表情 1'), '待审核筛选下审批后的卡片应留在原位');
        """,
        )


def test_workbench_slow_list_shows_waiting_seconds(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=FIXTURES)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="window.fixture.holdExpression = true;",
        )
        browser.open("learning", width=1440, height=1000)
        _run(
            browser,
            """
          const shown = () => {
            const match = host.getElementById('root')?.innerText
              .match(/后端忙，仍在加载（已 (\\d+) 秒）/);
            return match ? Number(match[1]) : 0;
          };
          await wait(() => shown() >= 3, '三秒后没有显示等待秒数');
          const first = shown();
          await new Promise(resolve => setTimeout(resolve, 1100));
          check(shown() > first, '等待秒数没有每秒更新');
          control.release('expression');
          await wait(() => text('合成情境 1'), '列表返回后没有结束等待提示');
          check(!text('后端忙，仍在加载'), '列表返回后仍在显示等待提示');
        """,
        )
