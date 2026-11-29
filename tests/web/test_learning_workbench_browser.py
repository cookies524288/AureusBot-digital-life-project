"""用独立浏览器验证发布产物的前端行为；所有工作台 API 由合成响应拦截。"""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BROWSER_SPEC = importlib.util.spec_from_file_location(
    "aureus_d111_resource_browser", Path(__file__).with_name("test_resource_browser.py")
)
assert _BROWSER_SPEC is not None and _BROWSER_SPEC.loader is not None
_BROWSER_MODULE = importlib.util.module_from_spec(_BROWSER_SPEC)
_BROWSER_SPEC.loader.exec_module(_BROWSER_MODULE)
Browser = _BROWSER_MODULE.Browser
_open_browser = _BROWSER_MODULE._open_browser

WORKBENCH_RESPONSES = """(() => {
  if (location.pathname !== '/') return;
  const native = window.fetch;
  const requests = [];
  const held = new Map();
  const errors = [];
  const qualityHistory = [];
  const intervals = [];
  const intervalEntries = new Map();
  let intervalId = 1_000_000;
  const setInterval = window.setInterval.bind(window);
  const clearInterval = window.clearInterval.bind(window);
  window.setInterval = (handler, delay, ...args) => {
    if (new Error().stack?.includes('/learning-workbench/workbench.js') && delay >= 5000) {
      intervals.push(delay);
      const id = intervalId++;
      intervalEntries.set(id, {handler, delay, args});
      return id;
    }
    return setInterval(handler, delay, ...args);
  };
  window.clearInterval = id => {
    if (intervalEntries.delete(id)) return;
    clearInterval(id);
  };
  window.addEventListener('error', event => errors.push(event.message));
  const control = window.fixture = {
    requests, errors, held, qualityHistory, intervals, handoffPage: null, verdict: 'unreviewed',
    activeDelayCount: delay =>
      [...intervalEntries.values()].filter(item => item.delay === delay).length,
    fireIntervals: delay => {
      for (const item of intervalEntries.values()) {
        if (item.delay === delay) item.handler(...item.args);
      }
    },
  };
  const expression = page => ({ id:page, situation:`合成情境 ${page}`, style:`合成表达 ${page}`,
    last_active_time:1, chat_id:'synthetic', create_date:1, checked:false, modified_by:null });
  const jargon = {id:1, content:'合成黑话', meaning:'合成释义', session_id:'synthetic',
    session_ids:['synthetic'], chat_name:'合成会话', chat_names:['合成会话'], count:1,
    is_jargon:true, is_complete:true, is_global:false, created_by:'ai',
    created_timestamp:1, updated_timestamp:1};
  const emoji = page => ({id:page, emoji_hash:`synthetic-${page}`, full_path:'', format:'png',
    description:`合成表情 ${page}`, usage_count:0, query_count:0, record_time:1, register_time:null,
    last_used_time:null, emotion:null, is_registered:false, is_banned:false, status:'unknown',
    review:control.verdict});
  window.fetch = async (input, options={}) => {
    const url = new URL(input, location.href);
    if (url.origin !== location.origin) throw Error('Unexpected external request');
    if (url.pathname === '/api/resources/learning/quality') {
      const offset = Number(url.searchParams.get('offset') || 0);
      const items = Array.from({length:55}, (_, index) => ({
        id:index + 1, status:'rejected', reason:'mismatch', recorded_at:'2026-11-24T10:00:00+00:00',
        source_label:'合成会话', text:`合成质检说法 ${index + 1}`, detail:'合成情境',
        actions:qualityHistory.filter(item => item.id === index + 1)
          .map(({action, recorded_at}) => [action, recorded_at]),
      }));
      requests.push({method:options.method || 'GET', path:url.pathname, offset,
        query:Object.fromEntries(url.searchParams)});
      return Response.json({enabled:true, total:items.length,
        items:items.slice(offset, offset + 20),
        sources:[{key:'synthetic-scope', label:'合成会话'}]});
    }
    if (url.pathname.startsWith('/api/resources/learning/quality/')) {
      const id = Number(url.pathname.split('/').at(-1));
      const body = JSON.parse(options.body);
      requests.push({method:options.method, path:url.pathname, body});
      if (!body.version) return Response.json({id, scope:'synthetic-scope',
        text:`合成质检说法 ${id}`, detail:'合成情境', version:'a'.repeat(64)});
      if (body.version !== 'a'.repeat(64)) {
        return Response.json({detail:'版本已变化'}, {status:409});
      }
      qualityHistory.push({id, action:body.action, recorded_at:'2026-11-25T10:00:00+00:00'});
      return Response.json({entry_key:`synthetic-${id}`});
    }
    if (!url.pathname.startsWith('/api/webui/')) return native(input, options);
    const method = options.method || 'GET';
    const path = url.pathname.slice('/api/webui'.length);
    const page = Number(url.searchParams.get('page')) || 1;
    const body = options.body && JSON.parse(options.body);
    requests.push({method, path, page, body, at:performance.now(),
      query:Object.fromEntries(url.searchParams), search:url.searchParams.get('search')});
    const result = data => Response.json({success:true, data});
    const listing = (data, total) => Response.json({success:true, data, total, page, page_size:20});
    if (path.endsWith('/chats') || path.endsWith('/chat-targets')) return result([{
      chat_id:'synthetic', session_id:'synthetic', chat_name:'合成会话', platform:'web',
      is_group:false, use_expression:true, enable_learning:true,
    }]);
    if (path.endsWith('/groups')) return result([]);
    switch (path) {
      case '/expression/list': {
        const response = listing([expression(page)], 160);
        if (control.handoffPage === page) {
          return new Promise(resolve => held.set(page, () => resolve(response)));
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
      case '/expression/batch/delete':
        return Response.json({success:true,deleted_count:body.ids.length});
      case '/jargon/list': return listing([jargon], 1);
      case '/jargon/1': return result(jargon);
      case '/jargon/stats/summary':
        return result({total:1,confirmed_jargon:1,confirmed_not_jargon:0,
        manual_jargon:0,pending:0,global_count:0,complete_count:1,chat_count:1,top_chats:{}});
      case '/emoji/list': return listing([emoji(page)], 160);
      case '/emoji/stats/summary': return result({total:1,registered:0,unregistered:1,banned:0,
        known:0,unknown:1,adopted:0,discarded:0,candidate_count:1,formats:{png:1},top_used:[]});
      case '/emoji/1/review':
        if (method !== 'PATCH') throw Error('Expected PATCH');
        if (body.verdict === 'rejected') {
          return Response.json({detail:'合成审批冲突'}, {status:409});
        }
        control.verdict = body.verdict;
        return result(emoji(1));
      default: return Response.json({detail:'未提供测试端点'}, {status:404});
    }
  };
})()"""

INTERACTION = """(async () => {
  const wait = async (test, message) => {
    const deadline = performance.now() + 5000;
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
  const click = (selector, message) =>
    wait(() => find(selector), message).then(element => element.click());
  const button = label => [...doc().querySelectorAll('button')]
    .find(node => visible(node) && node.textContent.trim() === label);
  const text = value => host.getElementById('root')?.innerText.includes(value);
  const metricValue = label => [...doc().querySelectorAll('[data-metric-strip] div')]
    .find(node => node.children.length === 0 && node.textContent.trim() === label)
    ?.nextElementSibling?.textContent.trim();
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const control = window.fixture;
  await wait(() => text('合成表达 1'), '表达列表没有加载');
  await wait(() => find('input[aria-label="跳转页码"]'), '页码输入不应藏在额外菜单中');
  await click('[aria-label="选择表达方式：合成情境 1"]', '表达多选不可用');
  control.handoffPage = 2;
  await click('[aria-label="第 2 页"]', '缺少第 2 页');
  await wait(() => control.held.has(2), '未发送第 2 页请求');
  check(text('合成表达 1'), '第二页还未返回时，不应闪空上一页');
  const input = await wait(() => find('input[aria-label="跳转页码"]:enabled'), '翻页中不能跳页');
  input.value = '6';
  input.form.requestSubmit();
  await wait(() => text('合成表达 6'), '未渲染目标页');
  control.held.get(2)();
  await new Promise(resolve => setTimeout(resolve, 150));
  check(text('合成表达 6') && !text('合成表达 2'), '迟到页覆盖当前显示');
  await click('[aria-label="选择表达方式：合成情境 6"]', '目标页无法多选');
  check(text('已选择 2'), '跨页选中状态丢失');
  const batch = await wait(() => button('批量删除'), '缺少批量操作');
  batch.click();
  const confirm = await wait(() => {
    const dialog = find('[role=alertdialog], [role=dialog]');
    return [...(dialog?.querySelectorAll('button') ?? [])]
      .find(node => /删除/.test(node.textContent));
  }, '缺少批量确认');
  confirm.click();
  const bulk = await wait(
    () => control.requests.find(item => item.path === '/expression/batch/delete'),
    '未请求批量操作');
  check(bulk.method === 'POST' && bulk.body.ids.join(',') === '1,6', '批量请求丢失跨页选择');
  const listRequests = () =>
    control.requests.filter(request => request.path === '/expression/list');
  const dispatchInput = (element, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(element, value);
    element.dispatchEvent(new Event('input', {bubbles:true}));
  };
  const search = await wait(
    () => find('input[placeholder="搜索情境、风格或上下文..."]'), '缺少表达搜索');
  const originalSort = listRequests().at(-1).query.sort_by;
  dispatchInput(search, '测');
  await new Promise(resolve => setTimeout(resolve, 50));
  dispatchInput(search, '测试');
  await new Promise(resolve => setTimeout(resolve, 50));
  const settledAt = performance.now();
  dispatchInput(search, '测试表达');
  await new Promise(resolve => setTimeout(resolve, 120));
  check(!listRequests().some(request => request.search), '尚未停止输入就发送搜索请求');
  const request = await wait(
    () => listRequests().find(item => item.search === '测试表达'), '没有发出防抖搜索');
  check(request.at - settledAt >= 240, '搜索请求早于防抖边界');
  check(request.page === 1 && Number(request.query.page_size) > 0
    && request.query.sort_by === originalSort,
    '搜索应回到第 1 页且保留大小和已选排序');
  check(listRequests().filter(item => item.search)
    .every(item => item.search === '测试表达'), '逐个字符发出了额外请求');
  const tab = label => [...doc().querySelectorAll('[role=tab]')]
    .find(node => visible(node) && node.textContent.includes(label));
  const activateTab = async (label) => {
    const target = await wait(() => tab(label), `缺少${label}页签`);
    target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
    await wait(() => target.getAttribute('aria-selected') === 'true', `${label}页签未激活`);
  };
  await activateTab('黑话');
  await wait(() => control.requests.some(item => item.path === '/jargon/list'),
    `黑话列表没有发请求：${JSON.stringify(control.requests)}`);
  await wait(() => text('合成黑话'), '黑话列表没有加载');
  await activateTab('表情');
  await wait(() => control.requests.some(item => item.path === '/emoji/list'),
    '表情列表没有发请求');
  await wait(() => find('[aria-label^="表情审批 · 未审"]'), () => JSON.stringify({
    text:host.getElementById('root')?.innerText.slice(0, 450), errors:control.errors,
    requests:control.requests.slice(-12),
  }));
  await wait(() => control.requests.some(item => item.path === '/emoji/list' && item.page === 2),
    '表情相邻页没有预取');
  await wait(() => metricValue('可发送候选') === '1', '可发送候选应直接来自统计响应');
  const approval = await wait(() => find('[aria-label^="表情审批 · 未审"]'), '表情卡缺少审批');
  const card = (approval.closest('article') || approval.closest('.relative.aspect-square')
    || approval.closest('[data-mobile-emoji-grid] > div')).getBoundingClientRect();
  const badge = approval.getBoundingClientRect();
  check(badge.left >= card.left + card.width / 2 && badge.top >= card.top + card.height / 2,
    '审批不在卡片右下');
  approval.click();
  (await wait(() => button('拒绝'), '缺少拒绝操作')).click();
  await wait(() => text('合成审批冲突'), '应展示审批失败');
  check(control.verdict === 'unreviewed', '失败不应改变审批状态');
  const listBeforeApprove = control.requests.filter(item => item.path === '/emoji/list').length;
  const statsBeforeApprove =
    control.requests.filter(item => item.path === '/emoji/stats/summary').length;
  const approvalMarker = control.requests.length;
  (await wait(() => button('通过'), '缺少通过操作')).click();
  await wait(() => find('[aria-label^="表情审批 · 已通过"]'), '未重新读取审批结果');
  await wait(() => control.requests.filter(item => item.path === '/emoji/list').length
    > listBeforeApprove
    && control.requests.filter(item => item.path === '/emoji/stats/summary').length
    > statsBeforeApprove, '审批成功后未刷新当前页和统计');
  const approvalRequests = control.requests.slice(approvalMarker).filter(item =>
    ['/emoji/1/review', '/emoji/list', '/emoji/stats/summary'].includes(item.path));
  check(approvalRequests.filter(item => item.path === '/emoji/1/review').length === 1,
    '一次审批应只发一个审批请求');
  check(approvalRequests.filter(item => item.path === '/emoji/list').length === 1
    && approvalRequests.find(item => item.path === '/emoji/list')?.page === 1,
    '一次审批只应刷新当前页列表');
  check(approvalRequests.filter(item => item.path === '/emoji/stats/summary').length === 1,
    '一次审批应只刷新一次统计');
  check(approvalRequests.length === 3, '一次审批最多三个请求');
  check(control.requests.filter(item => item.path === '/emoji/1/review').length === 2,
    '审批请求数不符');
  check(!control.requests.some(item => item.path === '/emoji/1/register'), '审批不应登记');
  // 表情页签用 forceMount 保留状态；合成点击不会触发 Radix 的外部指针关闭，点回按钮收起浮层。
  (await wait(() => find('[aria-label^="表情审批 · 已通过"]'), '缺少审批按钮')).click();
  await wait(() => !find('[role=dialog]'), '审批浮层没有关闭');
  check(location.hash === '#learning' && !new URLSearchParams(location.search).has('tab'),
    '页签不应修改主页面地址');
  const count = path => control.requests.filter(item => item.path === path).length;
  const seenEmoji = count('/emoji/list');
  const seenStats = count('/emoji/stats/summary');
  check(control.intervals.includes(30000) && !control.intervals.includes(10000),
    '表情未使用低频轮询');
  (await wait(() => button('刷新'), '表情缺少手动刷新')).click();
  await wait(() => count('/emoji/list') > seenEmoji && count('/emoji/stats/summary') > seenStats,
    '刷新应同时读取表情列表和统计');
  await activateTab('表达方式');
  const selectMore = async label => {
    const more = await wait(() => find('[aria-label="更多操作"]'), '表达页缺少更多菜单');
    more.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true, button:0}));
    const item = await wait(() => [...doc().querySelectorAll('[role=menuitem]')]
      .find(node => visible(node) && node.textContent.includes(label)), `未提供${label}入口`);
    item.click();
  };
  await selectMore('聚类');
  const spacePath = '/expression/runtime/vectors/spaces';
  const progressPath = '/expression/vector-build-progress';
  check(count(spacePath) === 0 && count(progressPath) === 0, '未打开向量库就查询');
  const beforeVectors = control.intervals.length;
  (await wait(() => button('向量库'), '缺少向量库入口')).click();
  await wait(() => count(spacePath) === 1 && count(progressPath) === 1, '打开向量库没有加载状态');
  check(control.intervals.slice(beforeVectors).includes(30000) && !control.intervals.includes(5000),
    '向量库未使用低频轮询');
  const refresh = await wait(() => [...doc().querySelectorAll('[role=dialog] button')]
    .find(node => node.textContent.trim() === '刷新' && !node.disabled), '向量库缺少手动刷新');
  refresh.click();
  await wait(() => count(spacePath) === 2 && count(progressPath) === 2, '刷新未读取向量库与进度');
  (await wait(() => button('关闭'), '向量库缺少关闭操作')).click();
  await wait(() => !find('[role=dialog]'), '向量库未关闭');
  (await wait(() => button('返回表达'), '缺少返回表达列表')).click();
  await selectMore('表达质检记录');
  await wait(() => text('合成质检说法 1'), '未调用 Aureus 质检记录接口');
  const qualityRequest = control.requests.find(
    item => item.path === '/api/resources/learning/quality');
  check(qualityRequest?.method === 'GET' && qualityRequest.query.limit === '20',
    '质检记录应使用有界 host 查询');
  const scope = await wait(() => find('select[aria-label="质检来源"]'), '质检记录缺少来源筛选');
  scope.value = 'synthetic-scope';
  scope.dispatchEvent(new Event('change', {bubbles:true}));
  await wait(
    () => control.requests.some(item => item.path === '/api/resources/learning/quality'
      && item.query.scope === 'synthetic-scope'),
    '质检来源筛选未请求');
  const qualityPage = await wait(() => find('input[aria-label="质检记录跳页"]'), '质检列表无跳页');
  dispatchInput(qualityPage, '2');
  (await wait(() => button('跳转'), '质检跳页按钮缺失')).click();
  await wait(
    () => control.requests.some(item => item.path === '/api/resources/learning/quality'
      && item.offset === 20),
    '质检记录没有翻页');
  await wait(() => text('合成质检说法 21'), '质检第二页未渲染');
  const firstPage = await wait(
    () => [...doc().querySelectorAll('button')]
      .find(node => visible(node) && node.textContent.includes('上一页')),
    '质检返回首页按钮缺失');
  firstPage.click();
  await wait(() => text('合成质检说法 1') && !text('合成质检说法 21'), '质检列表未回首页');
  (await wait(() => button('挽回预览'), '拒绝记录缺少挽回预览')).click();
  await wait(() => find('[aria-label="确认质检记录维护"]'), '挽回预览未打开');
  const rescuePreview = control.requests.find(
    item => item.path === '/api/resources/learning/quality/1');
  check(rescuePreview?.method === 'POST' && rescuePreview.body.action === 'rescued'
    && !rescuePreview.body.version, '挽回应先取得预览版本');
  (await wait(() => button('确认'), '挽回缺少二次确认')).click();
  await wait(
    () => control.requests.some(item => item.path === '/api/resources/learning/quality/1'
      && item.body?.version),
    '确认挽回没有携带预览版本');
  await wait(() => button('撤回挽回预览'), '挽回后缺少撤回');
  (await wait(() => button('撤回挽回预览'), '挽回后缺少撤回')).click();
  await wait(() => find('[aria-label="确认质检记录维护"]'), '撤回预览未打开');
  const withdrawal = control.requests
    .filter(item => item.path === '/api/resources/learning/quality/1').at(-1);
  check(withdrawal.body.action === 'withdrawn' && !withdrawal.body.version, '撤回应先预览');
  (await wait(() => button('确认'), '撤回缺少二次确认')).click();
  await wait(
    () => control.requests.some(item => item.path === '/api/resources/learning/quality/1'
      && item.body?.action === 'withdrawn' && item.body?.version),
    '撤回确认没有版本校验');
  return true;
})()"""


def test_workbench_product_entry_paging_selection_and_emoji_review(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        _run_workbench(browser)


POLLING_INTERACTION = """(async () => {
  const wait = async (test, message) => {
    const deadline = performance.now() + 5000;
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
  const visible = node => node.getClientRects().length > 0;
  const find = selector => [...host.querySelectorAll(selector)].find(visible);
  const text = value => host.getElementById('root')?.innerText.includes(value);
  const check = (condition, message) => { if (!condition) throw Error(message); };
  const control = window.fixture;
  const count = path => control.requests.filter(item => item.path === path).length;
  const tab = label => [...host.querySelectorAll('[role=tab]')]
    .find(node => visible(node) && node.textContent.includes(label));
  const activateTab = async label => {
    const target = await wait(() => tab(label), `缺少${label}页签`);
    target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
    await wait(() => target.getAttribute('aria-selected') === 'true', `${label}页签未激活`);
  };
  const dispatchInput = (element, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(element, value);
    element.dispatchEvent(new Event('input', {bubbles:true}));
  };

  await activateTab('表情');
  await wait(() => control.requests.some(item => item.path === '/emoji/list'),
    '表情列表没有发请求');
  const search = await wait(
    () => find('input[placeholder="搜索标签、描述或哈希..."]'), '缺少表情搜索');
  dispatchInput(search, '筛选');
  await wait(() => control.requests.some(item =>
    item.path === '/emoji/list' && item.search === '筛选' && item.page === 1),
    '表情搜索没有回到第 1 页');
  const secondPage = await wait(() => find('[aria-label="第 2 页"]'), '缺少表情第 2 页');
  secondPage.click();
  await wait(() => find('[aria-label="第 2 页"]')?.getAttribute('aria-current') === 'page'
    && text('合成表情 2'), '表情没有翻到第 2 页');

  await activateTab('表达方式');
  await wait(() => find('input[placeholder="搜索情境、风格或上下文..."]'), '表达页未显示');
  await activateTab('表情');
  await wait(() => find('input[placeholder="搜索标签、描述或哈希..."]')?.value === '筛选'
    && find('[aria-label="第 2 页"]')?.getAttribute('aria-current') === 'page',
    '切换页签后表情筛选或页码丢失');

  await wait(() => control.activeDelayCount(30000) >= 2, '表情定时器未启动');
  const beforeActiveTick = [count('/emoji/list'), count('/emoji/stats/summary')];
  control.fireIntervals(30000);
  await wait(() => count('/emoji/list') > beforeActiveTick[0]
    && count('/emoji/stats/summary') > beforeActiveTick[1], '表情定时器没有轮询');
  await new Promise(resolve => setTimeout(resolve, 100));

  const beforeLeave = [count('/emoji/list'), count('/emoji/stats/summary')];
  await showPage('overview');
  await wait(() => !document.querySelector('#page-learning.active'), '没有离开学习页');
  control.fireIntervals(30000);
  await new Promise(resolve => setTimeout(resolve, 150));
  check(count('/emoji/list') === beforeLeave[0]
    && count('/emoji/stats/summary') === beforeLeave[1], '离开学习页后表情仍在轮询');

  await showPage('learning');
  await wait(() => document.querySelector('#page-learning.active'), '没有回到学习页');
  await activateTab('表情');
  await wait(() => control.activeDelayCount(30000) >= 2, '回到学习页后表情定时器未恢复');
  control.fireIntervals(30000);
  await wait(() => count('/emoji/list') > beforeLeave[0]
    && count('/emoji/stats/summary') > beforeLeave[1], '回到学习页后表情没有恢复轮询');
  return true;
})()"""


def test_preload_learning_workbench_mounts_hidden_and_reuses_assets(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        browser.open("overview", width=1440, height=1000)
        assert (
            browser.evaluate("""(async () => {
          const wait = async (predicate, message) => {
            const deadline = performance.now() + 5000;
            while (performance.now() < deadline) {
              if (predicate()) return;
              await new Promise(resolve => setTimeout(resolve, 25));
            }
            throw Error(message);
          };
          await wait(() => typeof window.preloadLearningWorkbench === 'function'
            && !document.getElementById('app').classList.contains('hidden'),
            '登录后没有预载入口');
          const learning = document.getElementById('page-learning');
          if (learning.classList.contains('active')) throw Error('预热不应切换页面');
          const assets = () => performance.getEntriesByType('resource')
            .filter(entry => entry.name.includes('/learning-workbench/workbench.js')
              || entry.name.includes('/learning-workbench/workbench.css')).length;
          await preloadLearningWorkbench();
          const host = document.getElementById('learning-workbench-host');
          if (!host.shadowRoot?.getElementById('root')) throw Error('工作台没有挂载');
          if (learning.classList.contains('active')) throw Error('预载后不应切换页面');
          if (host.getClientRects().length) throw Error('预载在其它页面留下可见元素');
          if (document.activeElement === host) throw Error('预载抢了焦点');
          const control = window.fixture;
          const firstPage = path => control.requests
            .some(item => item.path === path && item.page === 1);
          await wait(() => firstPage('/expression/list'), '没有预取表达默认首页');
          if (!firstPage('/jargon/list')) throw Error('没有预取黑话默认首页');
          if (!firstPage('/emoji/list')) throw Error('没有预取表情默认首页');
          if (!control.requests.some(item => item.path === '/emoji/stats/summary')) {
            throw Error('没有预取表情统计');
          }
          const before = assets();
          await showPage('learning');
          await wait(() => learning.classList.contains('active'), '没有进入学习页');
          await new Promise(resolve => setTimeout(resolve, 150));
          if (assets() !== before) throw Error('进入学习页重新加载了工作台资源');
          const tab = label => [...host.shadowRoot.querySelectorAll('[role=tab]')]
            .find(node => node.textContent.includes(label));
          const activate = async label => {
            const target = tab(label);
            if (!target) throw Error('缺少页签 ' + label);
            target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
            await wait(() => target.getAttribute('aria-selected') === 'true', label + '未激活');
          };
          const pageOneCount = path => control.requests
            .filter(item => item.path === path && item.page === 1).length;
          const jargonPages = pageOneCount('/jargon/list');
          await activate('黑话');
          await new Promise(resolve => setTimeout(resolve, 200));
          if (pageOneCount('/jargon/list') !== jargonPages) {
            throw Error('黑话默认首页没有复用预热缓存');
          }
          const emojiPages = pageOneCount('/emoji/list');
          await activate('表情');
          await new Promise(resolve => setTimeout(resolve, 200));
          if (pageOneCount('/emoji/list') !== emojiPages) {
            throw Error('表情默认首页没有复用预热缓存');
          }
          return true;
        })()""")
            is True
        )


def test_preload_learning_workbench_rejects_original_error(tmp_path: Path) -> None:
    failing = """(() => {
      const native = window.fetch;
      window.fetch = (input, options) => {
        const url = new URL(input, location.href);
        if (url.pathname === '/learning-workbench/workbench.css') {
          return Promise.resolve(new Response('x', {status:500}));
        }
        return native(input, options);
      };
    })()"""
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=failing)
        browser.open("overview", width=1280, height=900)
        assert (
            browser.evaluate("""(async () => {
          const wait = async (predicate, message) => {
            const deadline = performance.now() + 5000;
            while (performance.now() < deadline) {
              if (predicate()) return;
              await new Promise(resolve => setTimeout(resolve, 25));
            }
            throw Error(message);
          };
          await wait(() => typeof window.preloadLearningWorkbench === 'function'
            && !document.getElementById('app').classList.contains('hidden'),
            '登录后没有预载入口');
          let message = '';
          try {
            await preloadLearningWorkbench();
          } catch (error) {
            message = error.message;
          }
          const shown = document.getElementById('learning-workbench-error-text').textContent;
          return {message, shown};
        })()""")
        ) == {
            "message": "样式加载失败（500）。",
            "shown": "学习工作台加载失败：样式加载失败（500）。",
        }


def test_learning_workbench_pauses_polling_when_hidden(tmp_path: Path) -> None:
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        browser.open("learning", width=1440, height=1000)
        assert browser.evaluate(POLLING_INTERACTION) is True


def _run_workbench(browser: Browser) -> None:
    browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
    # 预取已开启：表达式第 2 页从首屏起保持未返回，保留“慢页不闪空”的既有场景。
    browser.command(
        "Page.addScriptToEvaluateOnNewDocument",
        source="window.fixture.handoffPage = 2;",
    )
    browser.open("learning", width=1440, height=1000)
    assert browser.evaluate(INTERACTION) is True
