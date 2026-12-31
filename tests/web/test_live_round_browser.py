"""Exercise the shared live round view from both lazy console routes."""

from pathlib import Path
from typing import cast

import pytest

from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _login_to,
    _navigate,
    _set_motion_preference,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import activate, app_fixture

pytestmark = pytest.mark.browser

ROUND_EVENTS = """
window.WebSocket = class extends WebSocket {
  constructor(...args) { super(...args); window.connection = this; }
};
window.notifyRound = () => window.connection.dispatchEvent(new MessageEvent('message', {
  data: JSON.stringify({type:'event', topic:'round'}),
}));
"""

READING_PROBE = """
const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
const trackReading = async (region, scroller, action, header = null) => {
  await document.fonts.ready;
  await nextFrame();
  await nextFrame();
  const visibleTop = (header || scroller).getBoundingClientRect()[header ? 'bottom' : 'top'];
  const bottom = Math.min(scroller.getBoundingClientRect().bottom, innerHeight);
  const range = new Range();
  const walker = document.createTreeWalker(region, NodeFilter.SHOW_TEXT);
  let anchor;
  while (!anchor && walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.textContent.trim()) continue;
    for (let i = 0; i < node.length; i++) {
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      const rect = range.getBoundingClientRect();
      if (rect.width && rect.top >= Math.max(0, visibleTop) && rect.bottom <= bottom) {
        anchor = node;
        break;
      }
    }
  }
  if (!anchor) throw Error('no visible reading anchor');
  action.focus({preventScroll:true});
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  const offset = selection.anchorOffset;
  const selected = selection.toString();
  const start = range.getBoundingClientRect();
  const scroll = scroller.scrollTop;
  let frames = 0, peak = 0, invalid = false, frame;
  const measure = () => {
    const now = range.getBoundingClientRect();
    peak = Math.max(peak, Math.abs(now.x - start.x), Math.abs(now.y - start.y),
      Math.abs(scroller.scrollTop - scroll));
    frames++;
    invalid ||= !anchor.isConnected || document.activeElement !== action ||
      selection.anchorNode !== anchor || selection.anchorOffset !== offset ||
      selection.toString() !== selected || !!document.querySelector('dialog[open]') ||
      document.documentElement.scrollWidth > innerWidth ||
      scroller.scrollWidth > scroller.clientWidth;
    frame = requestAnimationFrame(measure);
  };
  measure();
  return async () => {
    await nextFrame();
    await nextFrame();
    cancelAnimationFrame(frame);
    if (invalid || peak > 1 || frames < 5)
      throw Error(JSON.stringify({frames, peak, invalid, scroll}));
    return {frames, peak};
  };
};
"""


COMPLETED_ROUND = r"""
const original = fetch.bind(window);
window.model = 'SyntheticModel'.repeat(12) + '-v2';
window.passage = '这是带有标点、原始空格和换行的合成来信。'.repeat(20) + '\n  原文结尾';
window.monologue = '这是授权显示的合成独白。'.repeat(40) + '\n  独白结尾';
window.fetch = async (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/overview')
    return Response.json({thinking:false,current_task:'待机',energy_level:null,
      state_text:'我现在在待机。\n精力 不限（没设月度上限），信心 没有数据\n第三行\n第四行'});
  if (url.pathname === '/api/inbox/typing') return Response.json({typing:false});
  if (url.pathname !== '/api/timeline' || url.searchParams.get('limit') !== '60')
    return original(path, options);
  const conversation = JSON.parse(url.searchParams.get('conversation'));
  const other = conversation && conversation.recipient_id !== 'g';
  const record = {time:'2026-01-01T00:00:00Z', channel:'qq', visibility:'group'};
  return Response.json({records:[
    {...record, id:10, actor:'person', actor_id:'合成联系人', event_type:'message',
      content:other ? '另一会话的来信' : passage, metadata:{}},
    {...record, id:11, round_id:10, actor:'me', event_type:'reply_reference', content:'建议回复',
      metadata:{actions:[
        {action:'query_memory', status:'requested'},
        {action:'query_memory', status:'completed', reason:'合成依据'},
      ]}},
    {...record, id:12, round_id:10, actor:'me', event_type:'reply_delivered', content:'合成回复',
      metadata:{reply_id:11, segment:1, segment_total:1, stage_timings:{context_ms:121},
        total_first_token_ms:2500, total_end_to_end_ms:2800, organ_calls:[
          {organ:'planner',model:other ? '另一个模型' : 'vendor/' + model,
            duration_ms:820,status:'completed'},
          {organ:'reranker', model:'排序模型', duration_ms:80, status:'completed'},
          {organ:'replyer', model:'回复模型', duration_ms:700, status:'completed'},
        ]}},
    ...(window.followup ?? []).map(item => ({...record, actor:'me', ...item})),
  ],reply_monologues:[{plan_id:11, content:other ? '另一会话的独白' : monologue}]});
};
"""


@pytest.mark.parametrize("width", [375, 1440])
def test_round_reading_parity_keyboard_zoom_and_scope(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=COMPLETED_ROUND)
        observations = []
        for path in ("/overview", "/inbox"):
            if path == "/overview":
                _login_to(browser, path)
                _wait_head(browser, "总览")
            else:
                _navigate(browser, path)
                _wait_head(browser, "平台桌面")
                activate(browser, "QQ")
            _evaluate(
                browser,
                """
const panel = window.panel = await wait(() => {
  const route = document.querySelector('.console-route:not([inert])');
  const region = route?.querySelector('[aria-label="调用阶段"],.ui-thread-activity');
  return region?.textContent.includes(model) && region;
}, 'shared completed round');
const outcome = panel.querySelector('.ui-outcome-title');
const body = panel.innerText;
const compact = window.compact = location.pathname === '/overview';
const expected = compact ? ['规划 ' + model,'重排序 排序模型','生成回复 回复模型'] :
  ['收到消息','规划','内心独白','重排序','生成回复','投递','阶段计时'];
const stages = [...panel.querySelectorAll('.ui-stage-row')];
const actions = window.actions = [...panel.querySelectorAll('.ui-stage-row > summary')];
const labels = stages.map(node => node.querySelector('.ui-stage-label').textContent);
const planner = window.planner = stages[compact ? 0 : 1].querySelector('summary');
if (outcome.innerText !== '文字已送达' || outcome.getBoundingClientRect().bottom >
    panel.getBoundingClientRect().bottom + 1 || JSON.stringify(labels) !== JSON.stringify(expected)
    || !planner || actions.length !== (compact ? 1 : stages.length))
  throw Error('missing outcome or disclosure: ' + labels);
const calls = compact ? stages : [stages[1], stages[3], stages[4]];
for (const [index, duration] of ['0.8 秒', '0.1 秒', '0.7 秒'].entries()) {
  const row = calls[index];
  const elapsed = row.querySelector('.ui-stage-duration');
  if (row.querySelector('.ui-stage-status') || elapsed?.innerText !== duration ||
      Math.abs(elapsed.getBoundingClientRect().right - row.getBoundingClientRect().right) > 1)
    throw Error('expected right-aligned elapsed time: ' + row.innerText);
}
if (!compact && actions[5].querySelector('.ui-stage-status')?.innerText !== '1/1')
  throw Error('expected a single receipt count');
for (const value of ['首字用时','收件至首次送达','2.50 秒','2.80 秒'])
  if (body.split(value).length !== 2) throw Error('missing or repeated measurement ' + value);
const timing = panel.querySelector('.ui-metrics');
if (/本轮用时|指标说明/.test(body) || !timing.querySelector(':scope > dl:only-child'))
  throw Error('redundant timing heading or column');
for (const [name, start] of [['首字用时', '开始处理'], ['收件至首次送达', '通道收件']]) {
  const term = [...timing.querySelectorAll('dt button')].find(node => node.innerText === name);
  term.click();
  const tip = await wait(() => timing.querySelector('[role=tooltip]:popover-open'), name);
  if (tip.id !== term.getAttribute('aria-describedby') ||
      !tip.innerText.endsWith('从' + start + '到首次确认送达。'))
    throw Error('incorrect timing definition: ' + name);
  term.click();
}
if (/原文结尾|独白结尾/.test(body) || body.includes(model) !== compact ||
    panel.querySelector('details[open]'))
  throw Error('verbose initial state');
await document.fonts.ready;
const viewportLeft = panel.getBoundingClientRect().left + panel.clientLeft;
const viewportRight = panel.getBoundingClientRect().right - (panel.offsetWidth - panel.clientWidth);
const metrics = timing.getBoundingClientRect();
// 总览与图标后的标题文字对齐，平台页从计时区左缘开始。
let start = metrics.left;
if (compact) {
  const title = panel.closest('article').querySelector('.ui-dashboard-title');
  const label = new Range();
  label.selectNodeContents(title.lastChild);
  start = label.getBoundingClientRect().left;
}
if (Math.abs(timing.querySelector('dt button').getBoundingClientRect().left - start) > 1)
  throw Error('首项耗时未对齐');
for (const [index, row] of stages.entries()) {
  const action = row.querySelector('summary') ?? row;
  const box = action.getBoundingClientRect();
  const icon = action.querySelector('.ui-icon')?.getBoundingClientRect();
  const duration = action.querySelector('.ui-stage-duration')?.getBoundingClientRect();
  if (box.left < viewportLeft || box.right > viewportRight ||
      (action !== row && (!icon || icon.left - box.left < 8 ||
        (duration && box.right - duration.right < 8))))
    throw Error('clipped or unpadded highlight: ' + labels[index]);
  if (index === stages.length - 1) continue;
  const top = index ? row.getBoundingClientRect().top + row.clientTop : metrics.bottom;
  const bottom = stages[index + 1].getBoundingClientRect().top;
  const center = (top + bottom) / 2;
  for (const part of [action, ...action.children]) {
    const rect = part.getBoundingClientRect();
    if (Math.abs((rect.top + rect.bottom) / 2 - center) > 1)
      throw Error('off-center stage: ' + labels[index] + ' ' + part.className);
  }
}
planner.focus();
if (document.activeElement !== planner) throw Error('keyboard cannot reach the planner');
""",
            )
            for kind in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=kind,
                    key=" ",
                    code="Space",
                    text=" " if kind == "keyDown" else "",
                    windowsVirtualKeyCode=32,
                )
            observations.append(
                _evaluate(
                    browser,
                    r"""
await wait(() => planner.parentElement.open && panel.innerText.includes('查询记忆'), 'Space');
if (document.activeElement !== planner) throw Error('focus changed during disclosure');
for (const node of actions) if (!node.parentElement.open) node.click();
await wait(() => panel.innerText.includes('独白结尾'), 'authorized monologue');
await document.fonts.ready;
if (compact) {
  const facts = [...planner.parentElement.querySelectorAll('.ui-facts > div')].map(n =>
    [n.querySelector('dt').textContent, n.querySelector('dd').textContent]);
  if (JSON.stringify(facts) !== JSON.stringify([['内心独白', monologue],['行动','查询记忆']]) ||
      panel.querySelector('details details,.ui-stage-status,.ui-stage-reason') ||
      /原文结尾|第 1 段|合成依据|合成故障|查询梗百科|vendor|毫秒/.test(panel.textContent))
    throw Error('unexpected compact evidence: ' + panel.innerText);
  await wait(() => panel.scrollHeight > panel.clientHeight, 'scrolling call details');
  const edge = panel.getBoundingClientRect().right - (panel.offsetWidth - panel.clientWidth);
  const round = panel.querySelector('.ui-outcome-context');
  const durations = [...panel.querySelectorAll('.ui-stage-duration')];
  if (!round || !durations.length) throw Error('missing round label or duration');
  const clearance = nodes => Math.min(...nodes.map(n => edge - n.getBoundingClientRect().right));
  if (clearance(actions) < 8 || clearance([round, ...durations]) < 16 ||
      panel.scrollWidth > panel.clientWidth)
    throw Error('insufficient call details scrollbar clearance');
} else {
  for (const evidence of ['原文结尾','第 1 段','合成依据','121 毫秒'])
    if (!panel.innerText.includes(evidence)) throw Error('missing Inbox detail: ' + evidence);
}
const stack = panel.querySelector('.ui-outcome').parentElement;
const originalWidth = stack.getBoundingClientRect().width;
stack.style.zoom = '200%';
await sleep(400);
const longMessage = [...stack.querySelectorAll(compact ? '.ui-facts dd' : '.ui-text')].find(n =>
  n.textContent === (compact ? monologue : passage));
const longModel = compact ? planner.querySelector('.ui-stage-label') :
  [...stack.querySelectorAll('dd')].find(node => node.textContent === model);
if (!longMessage || !longModel || getComputedStyle(longMessage).whiteSpace !== 'pre-wrap' ||
    longModel.offsetHeight <= parseFloat(getComputedStyle(longModel).lineHeight) ||
    panel.scrollWidth > panel.clientWidth + 1 || stack.scrollWidth > stack.clientWidth + 1 ||
    stack.clientWidth > originalWidth * .55 || document.documentElement.scrollWidth > innerWidth)
  throw Error(JSON.stringify({originalWidth, panel:panel.clientWidth, width:panel.scrollWidth,
    stack:stack.clientWidth, overflow:stack.scrollWidth, model:longModel?.offsetHeight}));
stack.style.zoom = '';
if (location.pathname === '/overview' && innerWidth === 375) {
  document.body.style.zoom = '200%';
  await sleep(400);
  const board = panel.closest('.ui-packed-grid');
  const route = board.closest('.console-route');
  for (const region of [board, route, panel]) {
    if (region.scrollWidth > region.clientWidth + 1)
      throw Error(region.className + ' overflow: ' + (region.scrollWidth - region.clientWidth));
  }
  route.scrollTo({top:route.scrollHeight, behavior:'instant'});
  await wait(() => route.scrollTop > 0, 'magnified overview scrolls');
  document.body.style.zoom = '';
}
return {outcome:panel.querySelector('.ui-outcome').textContent,
  timing:panel.querySelector('.ui-metrics').textContent,
  durations:[...panel.querySelectorAll('.ui-stage-duration')].map(node => node.textContent)};
""",
                )
            )
        assert observations[0] == observations[1]
        if width == 375:
            activate(browser, "返回会话列表")
        _evaluate(
            browser,
            """
const contact = await wait(() => [...document.querySelectorAll('.ui-thread-open')]
  .find(node => node.innerText.includes('合成私聊') && node.getClientRects().length &&
    !node.closest('[inert]')), 'second conversation');
contact.click();
const next = await wait(() => {
  const panel = document.querySelector('.ui-thread-activity');
  return panel?.textContent.includes('另一个模型') && panel;
}, 'same round ID in different scope');
if (next.querySelector('details[open]') || next.textContent.includes(model) ||
    next.textContent.includes(monologue) ||
    next.textContent.includes(passage)) throw Error('disclosure or evidence leaked between scopes');
""",
        )


@pytest.mark.parametrize("width", [375, 1440])
def test_overview_keeps_reply_monologue_until_next_round(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=COMPLETED_ROUND)
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
const panel = await wait(() => document.querySelector('[aria-label="调用阶段"]'), '调用详情');
const planner = await wait(() => panel.querySelector('.ui-stage-row > summary'), '规划');
planner.click();
await wait(() => panel.innerText.includes('独白结尾'), '展开独白');
const refresh = () => document.querySelector('[aria-label="刷新最近动态"]');
window.followup = [{id:13, round_id:10, event_type:'reply_reference',
  content:'已复查送达的回复，决定结束本轮',
  metadata:{actions:[{action:'stop', status:'completed'}]}}];
refresh().click();
await wait(() => panel.textContent.includes('结束规划'), '同轮送达复查');
if (!planner.isConnected || !planner.parentElement.open || !panel.innerText.includes('独白结尾'))
  throw Error('结束规划后已展开的回复独白丢失');
followup.push({id:14, round_id:14, event_type:'judgment', content:'下一轮判断', metadata:{}});
await wait(() => refresh().ariaBusy === 'false', '可刷新');
refresh().click();
await wait(() => panel.textContent.includes('轮次 #14'), '下一轮到达');
if (panel.textContent.includes(monologue)) throw Error('下一轮仍展示旧独白');
""",
        )


@pytest.mark.parametrize("width", [375, 1440])
def test_overview_refresh_keeps_reading_position(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=ROUND_EVENTS
            + """
const original = fetch.bind(window);
window.reads = {recent: [], snapshot: []};
window.fetch = async (path, options) => {
  const url = new URL(path, location.href);
  const key = {'/api/timeline':'recent','/api/overview':'snapshot'}[url.pathname];
  if (!key) return original(path, options);
  return new Promise(resolve => reads[key].push(resolve));
};
""",
        )
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        result = _evaluate(
            browser,
            READING_PROBE
            + """
const record = {id: 1, actor: 'user', event_type: 'message', content: '合成活动',
  metadata: {}, time: '2026-01-01T00:00:00Z'};
const snapshot = {thinking:false, current_task:'合成任务', restart_required:true,
  state_text:'合成状态'.repeat(100)};
const respond = async (key, index, data, status = 200) => {
  (await wait(() => reads[key][index], key + index))(Response.json(data, {status}));
  await nextFrame();
  await nextFrame();
};
const byName = name => document.querySelector(`button[aria-label="${name}"]`);
const automatic = () => {
  if (byName('刷新运行状态') || byName('重试运行状态'))
    throw Error('unexpected manual snapshot action');
};
await respond('snapshot', 0, snapshot);
await respond('recent', 0, {detail:'合成初读失败'}, 504);
await wait(() => text('合成任务') && text('配置待重启') && byName('重试最近动态'), 'initial');
automatic();
if (text('暂无动态') || text('待机中')) throw Error('false empty result');
byName('重试最近动态').click();
await respond('recent', 1, {records:[]});
await wait(() => text('暂无动态') && text('待机中'), 'successful empty');
const empty = document.querySelector('article[aria-label="最近动态"]').innerText;
if (empty.split('近 24 小时').length !== 2) throw Error('missing or repeated activity range');
byName('刷新最近动态').click();
await respond('recent', 2, {records:[record]});
const activity = () => {
  const list = document.querySelector('.console-route:not([inert]) ul[aria-label="最近动态"]');
  const row = list?.querySelector(':scope > li:only-child');
  if (text(record.content)) throw Error('Overview exposed the message body');
  return row?.querySelector('span')?.textContent === '对话' &&
    row.querySelector('time')?.dateTime === record.time && list;
};
const region = await wait(activity, 'authorized content');
const scroller = region.closest('.console-route');
region.scrollIntoView({block:'center', behavior:'instant'});
await sleep(200);
const action = byName('刷新最近动态');
const finish = await trackReading(region, scroller, action);
action.click();
await respond('recent', 3, {detail:'合成超时'.repeat(100)}, 504);
await wait(() => byName('重试最近动态') && text('未更新'), 'stale');
if (activity() !== region || document.querySelector('.console-page-banner, :popover-open'))
  throw Error('stale data or unsolicited feedback');
byName('重试最近动态').click();
await wait(() => reads.recent[4] && action.getAttribute('aria-busy') === 'true', 'retry');
await sleep(100);
if (!text('未更新') || reads.snapshot.length !== 1) throw Error('wrong refresh target');
await respond('recent', 4, {records:[record]});
await wait(() => !text('未更新') && byName('刷新最近动态'), 'recovered');
notifyRound();
await wait(() => reads.snapshot[1], 'background snapshot');
automatic();
await respond('snapshot', 1, {detail:'状态超时'}, 504);
await wait(() => byName('重试运行状态') && text('合成任务'), 'stale snapshot');
byName('重试运行状态').click();
await respond('snapshot', 2, snapshot);
await wait(() => !text('未更新') && text('配置待重启'), 'snapshot recovered');
automatic();
if (reads.recent.length !== 5) throw Error('sibling refetched');
const measurement = await finish();
notifyRound();
await respond('snapshot', 3, {detail:'合成撤权'}, 404);
await wait(() => !text('合成任务') && !text('配置待重启') && byName('重试运行状态'), 'denied');
byName('重试运行状态').click();
await respond('snapshot', 4, {detail:'状态超时'}, 504);
await wait(() => byName('重试运行状态'), 'retry denied snapshot');
if (text('合成任务') || activity() !== region) throw Error('wrong cache invalidation');
return measurement;
""",
        )
        print(f"Overview {width}px {result}")


@pytest.mark.parametrize("width,height", [(1560, 955), (375, 844)])
def test_overview_disclosure_keeps_call_edges(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=COMPLETED_ROUND)
        _set_motion_preference(browser, reduced=False)
        _login_to(browser, "/overview")
        _evaluate(
            browser,
            """
const stage = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label="调用阶段"] .ui-stage-row > summary'), 'stage');
await document.fonts.ready;
const panel = stage.closest('.ui-bounded-feed');
const route = panel.closest('.console-route');
const edges = () => [stage.getBoundingClientRect().right, panel.getBoundingClientRect().right,
  panel.clientWidth, route.clientWidth];
const initial = edges();
const collapsed = panel.scrollHeight;
if (innerWidth > 1000 && collapsed > panel.clientHeight) throw Error('Expected a short feed');
stage.click();
await wait(() => panel.scrollHeight > Math.max(panel.clientHeight, collapsed), 'Overflow');
if (initial.some((n,i) => Math.abs(n - edges()[i]) > 0.5))
  throw Error('Disclosure shifted the call list: ' + initial + ' -> ' + edges());
stage.click();
await wait(() => panel.scrollHeight === collapsed, 'Collapse');
if (initial.some((n,i) => Math.abs(n - edges()[i]) > 0.5))
  throw Error('Closing the disclosure shifted the call list');
""",
        )


def test_overview_row_highlights_and_nested_scrollbars(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1280, 540) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=COMPLETED_ROUND)
        _set_motion_preference(browser, reduced=False)
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
const stage = await wait(() => document.querySelector(
  '.console-route:not([inert]) [aria-label="调用阶段"] .ui-stage-row > summary'), 'stage');
const panel = window.panel = stage.closest('.ui-bounded-feed');
const route = panel.closest('.console-route');
const more = await wait(() => route.querySelector('[aria-label="状态摘要"] summary'), 'more');
const state = route.querySelector('article[aria-label="运行状态"]').innerText;
const summary = more.closest('article').innerText;
if (!route.querySelector('[role=group][aria-label="运行状态"][data-phase=idle]'))
  throw Error('missing idle status feedback slot');
if (!state.includes('空闲') || state.includes('当前任务') || !summary.includes('第三行') ||
    /第四行|我现在在待机|精力|信心/.test(summary) || more.innerText !== '更多状态（1）')
  throw Error('redundant status or expanded auxiliary lines');
await document.fonts.ready;
// 通过画布读取实际透明度，兼容主题颜色及动画插值使用的不同色彩空间。
const pixel = document.createElement('canvas').getContext('2d', {willReadFrequently:true});
const opacity = color => {
  pixel.clearRect(0,0,1,1);
  pixel.fillStyle = color;
  pixel.fillRect(0,0,1,1);
  return pixel.getImageData(0,0,1,1).data[3];
};
for (const row of [more, stage]) {
  row.focus({preventScroll:true});
  const style = getComputedStyle(row);
  await wait(() => row.matches(':focus-visible') && style.outlineStyle === 'solid' &&
    style.outlineWidth === '1px' && style.outlineOffset === '-2px' && opacity(style.outlineColor),
    '键盘聚焦时显示内缩轮廓');
  if (document.activeElement !== row || !parseFloat(style.borderRadius) ||
      style.borderRadius !== style.getPropertyValue('--radius-inset').trim())
    throw Error('missing rounded row highlight: ' + row.textContent);
  if (Math.min(parseFloat(style.paddingLeft), parseFloat(style.paddingRight)) < 8)
    throw Error('missing highlight inset: ' + row.textContent);
}
stage.click();
await wait(() => [panel, route].every(n => n.scrollHeight > n.clientHeight), 'nested scrolling');
// 正文隐藏原生滚动条时，滑块由同级轨道绘制。
const alpha = window.alpha = node => {
  const separate = getComputedStyle(node).scrollbarWidth === 'none';
  const owner = separate ? node.parentElement.querySelector(':scope > [data-edge-rail]') : node;
  if (!owner || owner.hidden || node.hasAttribute('data-edge-owner') !== separate)
    throw Error('滚动条归属错误 ' + node.className);
  return opacity(getComputedStyle(owner, '::-webkit-scrollbar-thumb').backgroundColor);
};
const move = window.moveInPanel = inset => {
  const {right, top} = panel.getBoundingClientRect();
  panel.dispatchEvent(new PointerEvent('pointermove', {bubbles:true, pointerType:'mouse',
    isPrimary:true, clientX:right-inset, clientY:top+30}));
};
const widths = [panel.clientWidth, route.clientWidth];
const fade = async (node, end) => {
  await wait(() => { const a = alpha(node); return a > 0 && a < 255; }, 'partial thumb opacity');
  await wait(() => alpha(node) === end, 'thumb opacity ' + end);
  if (widths[0] !== panel.clientWidth || widths[1] !== route.clientWidth)
    throw Error('scrollbar visibility moved content');
};
if (alpha(route) || alpha(panel)) throw Error('visible idle thumb');
route.scrollTop = 120;
await fade(route, 255);
if (alpha(panel)) throw Error('outer scroll revealed inner thumb');
await fade(route, 0);
move(18);
await fade(panel, 255);
panel.scrollTop = 32;
await sleep(1100);
if (!panel.scrollTop || alpha(panel) !== 255 || alpha(route)) throw Error('edge hold');
move(90);
await fade(panel, 0);
panel.scrollTop = 0;
await fade(panel, 255);
if (alpha(route)) throw Error('inner scroll revealed outer thumb');
await fade(panel, 0);
""",
        )
        _set_motion_preference(browser, reduced=True)
        _evaluate(
            browser,
            """
moveInPanel(18);
await wait(() => alpha(panel) > 0, 'reduced motion thumb');
if (alpha(panel) !== 255) throw Error('interpolated despite reduced motion');
moveInPanel(90);
await wait(() => alpha(panel) < 255, 'reduced motion exit');
if (alpha(panel)) throw Error('interpolated exit despite reduced motion');
""",
        )


def test_overview_card_follows_pointer_and_resets(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1440, 900) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        points = cast(
            dict[str, float],
            _evaluate(
                browser,
                """
const slot = await wait(() => document.querySelector('article[aria-label="精力"]') &&
  document.querySelector('.console-route:not([inert]) .ui-packed-grid > [aria-label="运行状态"]'),
  'status card');
await document.fonts.ready;
if (!matchMedia('(hover:hover)').matches) throw Error('desktop hover unavailable');
const face = slot.querySelector('.ui-tile');
window.rotation = () => {
  const transform = getComputedStyle(face).transform;
  return transform === 'none' ? 0 : new DOMMatrixReadOnly(transform).m13;
};
const {left, top, width, height} = slot.getBoundingClientRect();
return {left:left + width * .2, right:left + width * .8, y:top + height / 2};
""",
            ),
        )

        def move(side: str) -> None:
            browser.command(
                "Input.dispatchMouseEvent", type="mouseMoved", x=points[side], y=points["y"]
            )

        move("left")
        _evaluate(browser, "await wait(() => rotation() > .001, 'card tilts left');")
        move("right")
        _evaluate(browser, "await wait(() => rotation() < -.001, 'card tilts right');")
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
        _evaluate(browser, "await wait(() => rotation() === 0, 'card resets on pointer exit');")
        move("left")
        _evaluate(browser, "await wait(() => rotation() > .001, 'card tracks again');")
        _set_motion_preference(browser, reduced=True)
        _evaluate(browser, "await wait(() => rotation() === 0, 'reduced motion clears tilt');")
        move("right")
        _evaluate(
            browser,
            """
await new Promise(requestAnimationFrame);
await new Promise(requestAnimationFrame);
if (rotation() !== 0) throw Error('reduced motion allowed tilt');
""",
        )


def test_overview_updates_only_changed_rows_and_stage_labels(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1440, 900) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
window.timelineReads = [];
window.liveReads = [];
window.fetch = (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/overview')
    return Promise.resolve(Response.json({thinking:true, state_text:'合成状态'}));
  if (url.pathname === '/api/timeline')
    return new Promise(resolve => timelineReads.push(resolve));
  if (url.pathname === '/api/live-round')
    return new Promise(resolve => liveReads.push(resolve));
  return original(path, options);
};
""",
        )
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
const check = (ok, label) => { if (!ok) throw Error(label); };
const frame = () => new Promise(requestAnimationFrame);
const feed = () => document.querySelector('.ui-activity-list[aria-label="最近动态"]');
const panel = await wait(() => document.querySelector('[aria-label="调用阶段"]'), 'round panel');
const rows = () => [...feed().children];
const refresh = () => document.querySelector('[aria-label="刷新最近动态"]');
const route = panel.closest('.console-route');
const read = async ids => {
  if (feed()) refresh().click();
  const resolve = await wait(() => timelineReads.shift(), 'timeline read');
  resolve(Response.json({records: ids.map(id => ({
    id, time:'2026-01-01T00:0' + id + ':00Z', actor:'me', content:'合成记录',
    event_type:'woke_up', metadata:{},
  }))}));
  await wait(() => feed() && refresh().ariaBusy === 'false', 'timeline settled');
  await frame();
};
const sample = async (status, duration_ms, expected) => {
  const resolve = await wait(() => liveReads.shift(), 'live sample');
  resolve(Response.json({active:true, round:{
    id:101, started_at:null, conversation:null,
    suggestion:{should_reply:true, monologue:'合成独白'.repeat(120), reason:'合成依据'},
    tools:[{action:'query_memory', status:'completed', duration_ms:20},
      {action:'query_meme', status:'failed', duration_ms:80, reason:'合成故障'}],
    calls:[
      {organ:'planner', status:'completed'},
      ...['a/文本模型','b/图片模型','c/文本模型'].map(model =>
        ({organ:'text_embedding', model, status:'completed', duration_ms:45})),
      {organ:'replyer', model:'合成模型', status, duration_ms},
    ],
    stage_timings:{}, total_first_token_ms:null, total_end_to_end_ms:null,
  }}));
  await wait(() => panel.querySelector('.ui-stage-duration')?.innerText === expected,
    'live clock ' + expected);
};
await wait(() => !route.inert, 'route revealed before the slow reads');
await read([1,2,3]);
await sample('running', 100, '0.1 秒');
const initial = rows();
const stage = panel.querySelector('details.ui-stage-row');
const planner = stage.querySelector('summary');
const reply = panel.querySelector('.ui-stage-row:last-child');
const cursor = reply.querySelector('.ui-stage-cursor');
const outcome = panel.querySelector('.ui-outcome-title');
const effects = node => node.getAnimations({subtree:true}).filter(a =>
  !(a instanceof CSSTransition) && a.effect.getTiming().iterations !== Infinity &&
  a.playState === 'running');
const idle = () => !effects(route).length;
const labels = [...panel.querySelectorAll('.ui-stage-label')].map(n => n.textContent);
check(initial.length === 3 && idle() && cursor && outcome.innerText === '正在生成回复',
  'initial group replay');
const expected = ['规划','向量召回 文本模型、图片模型','生成回复 合成模型'];
check(JSON.stringify(labels) === JSON.stringify(expected)
  && panel.querySelectorAll('details').length === 1 && reply.matches('div.ui-stage-row')
  && panel.querySelectorAll('.ui-stage-duration').length === 1, 'grouped compact calls');
planner.focus();
planner.click();
await wait(() => stage.open && idle() && panel.scrollHeight > panel.clientHeight + 48 &&
  !stage.getAnimations({subtree:true}).length, 'expanded planning details');
check(stage.innerText.includes('查询记忆') &&
  !/合成依据|合成故障|查询梗百科/.test(panel.textContent), 'only completed tool labels');
panel.scrollTop = 48;
const checkReading = () => {
  check(stage.open && reply.isConnected, 'replaced an unchanged call');
  check(document.activeElement === planner, 'lost planning focus: ' + document.activeElement);
  check(panel.scrollTop === 48, 'changed reading position: ' + panel.scrollTop);
  check(!panel.querySelector('.ui-stage-status,.ui-stage-reason'), 'unexpected diagnostics');
};
checkReading();
await read([1,2,3]);
check(rows().length === 3 && rows().every((row,i) => row === initial[i]) && idle(),
  'identical refresh replay');
await read([2,3,4]);
const inserted = rows()[0];
const [entry, extra] = effects(feed());
check(entry?.id === 'ui-insert' && entry.effect.target === inserted && !extra &&
  rows()[1] === initial[0] && rows()[2] === initial[1] && !initial[2].isConnected,
  'only the replacement enters');
await wait(() => {
  const opacity = Number(getComputedStyle(inserted).opacity);
  return opacity > 0 && opacity < 1;
}, 'visible insertion');
await wait(idle, 'insertion settled');
await read([2,4,3]);
const ordered = effects(feed());
check(ordered.length === 2 && ordered.some(a => a.id === 'ui-up' && a.effect.target === initial[0])
  && ordered.some(a => a.id === 'ui-down' && a.effect.target === inserted), 'only moved rows');
await wait(idle, 'reorder settled');
await read([2,4]);
const [gap, duplicate] = effects(feed());
check(gap?.id === 'ui-remove' && gap.effect.target === inserted && !duplicate &&
  !initial[0].isConnected, 'removal leaves no obsolete record');
await wait(idle, 'removal settled');
await sample('running', 400, '0.4 秒');
checkReading();
check(idle() && cursor.isConnected, 'clock tick replayed the attempt');
for (const [state, duration, time, title] of [
  ['failed', 700, '0.7 秒', '生成回复失败'], ['completed', 900, '0.9 秒', '等待投递回执'],
]) {
  await sample(state, duration, time);
  const changes = effects(route);
  checkReading();
  check(!reply.querySelector('.ui-stage-cursor') &&
    reply.querySelector('.ui-stage-duration')?.innerText === time, 'settled call: ' + state);
  check(outcome.innerText === title && changes.length === 1 &&
    changes[0].id === 'ui-status' && changes[0].effect.target === outcome,
    'changed outcome only: ' + state);
  await wait(idle, 'labels settled');
}
await read([2,4,5]);
const leaving = effects(feed())[0];
check(leaving?.id === 'ui-insert', 'insertion before navigation');
leaving.pause();
link('/timeline').click();
await wait(() => location.pathname === '/timeline' && leaving.playState === 'idle' &&
  !stage.isConnected, 'navigation cancels in-flight list motion');
""",
        )


@pytest.mark.parametrize("width", [375, 1200])
def test_scoped_live_round_switch_and_recovery(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
const Socket = window.WebSocket;
window.WebSocket = class extends Socket {
  constructor(...args) { super(...args); window.connection = this; }
};
window.mode = 'hold';
window.archives = 0;
window.failures = 0;
window.fetch = async (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/inbox/typing') return Response.json({typing:true});
  if (url.pathname === '/api/timeline' && url.searchParams.has('conversation')) {
    window.archives++;
    if (window.mode === 'hold' && !window.finishActivity)
      await new Promise(resolve => window.finishActivity = resolve);
    if (window.mode === 'archive-error')
      return Response.json({detail:'活动记录读取失败'}, {status:503});
    if (JSON.parse(url.searchParams.get('conversation')).recipient_id !== 'g')
      return Response.json({records:[{id:102, round_id:101, actor:'me', content:'合成规划',
        event_type:'reply_reference', time:'2026-01-01T00:00:00Z', metadata:{}}],
        reply_monologues:[{plan_id:102, content:'合成独白'}]});
  }
  if (url.pathname !== '/api/live-round') return original(path, options);
  const key = JSON.parse(url.searchParams.get('conversation'));
  if (key.recipient_id === 'g' && window.mode === 'hold') {
    window.oldSignal = options.signal;
    await new Promise(resolve => window.finishGroup = resolve);
    return Response.json({detail:'旧群撤权'}, {status:404});
  }
  if (window.mode === 'denied') return Response.json({detail:'合成撤权'}, {status:404});
  if (window.mode === 'error') {
    if (++window.failures === 3) await new Promise(resolve => window.third = resolve);
    if (window.failures === 4) await new Promise(resolve => window.manual = resolve);
    return Response.json({detail:'合成故障'}, {status:500});
  }
  const group = key.recipient_id === 'g';
  const reason = group ? '群聊工具' : '私聊工具';
  return Response.json({active:true,round:{
    id:group ? 100 : 101, started_at:null, conversation:key, suggestion:null,
    calls:[], tools:[
      {action:'query_meme', status:'completed', duration_ms:31, reason:''},
      {action:'query_memory', status:'failed', duration_ms:80,
       reason:reason+'合成很长的工具记录'.repeat(60)+'a'.repeat(300)+'记录结尾'}],
    stage_timings:{inbox_wait_ms:0, debounce_ms:0, channel_wait_ms:0},
    total_first_token_ms:group ? 2000 : 3000, total_end_to_end_ms:null,
  }});
};
""",
        )
        _login_to(browser, "/inbox")
        _wait_head(browser, "平台桌面")
        activate(browser, "QQ")
        _evaluate(
            browser,
            """
await wait(() => window.finishGroup && window.finishActivity && text('正在读取活动…'),
  'in-flight group round');
window.finishActivity();
""",
        )
        if width == 375:
            _evaluate(
                browser,
                "await wait(() => document.querySelector('.console-route:not([inert]) "
                ".ui-thread-back'), 'inbox back button interactive');",
            )
            activate(browser, "返回会话列表")
            _evaluate(
                browser,
                """
await wait(() => document.activeElement.matches('.ui-thread-open[aria-pressed="true"]'),
  'focus restored to selected conversation');
""",
            )
        _evaluate(
            browser,
            """
const item = await wait(() => [...document.querySelectorAll('.ui-thread-open')]
  .find(node => node.innerText.includes('合成私聊') && node.getClientRects().length &&
    !node.closest('[inert]')), 'private conversation ready');
item.focus();
if (document.activeElement !== item) throw Error('private conversation not focusable');
""",
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key=" ",
            code="Space",
            text=" ",
            windowsVirtualKeyCode=32,
        )
        browser.command(
            "Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32
        )
        result = _evaluate(
            browser,
            READING_PROBE
            + """
await wait(() => text('私聊工具') && window.oldSignal.aborted, 'switch cancels group round');
window.finishGroup();
await sleep(200);
const activity = document.querySelector('.ui-thread-activity');
const tool = [...activity.querySelectorAll('.ui-stage-row')]
  .find(row => row.querySelector('.ui-stage-label').innerText === '查询梗百科');
const duration = tool?.querySelector('.ui-stage-duration button');
if (!duration || tool.matches('details') || duration.innerText !== '<0.1 秒')
  throw Error('expected a compact tool time without a disclosure');
duration.click();
const exact = await wait(() => tool.querySelector('[role=tooltip]:popover-open'), 'tool duration');
if (!exact.innerText.includes('31 毫秒') || exact.id !== duration.getAttribute('aria-describedby'))
  throw Error('missing exact tool duration');
duration.click();
const stage = activity.querySelector('.ui-stage-row[data-tone="error"]:has(.ui-stage-reason)');
const summary = stage.querySelector('summary');
const reason = summary.querySelector('.ui-stage-reason');
if (stage.open || !summary.innerText.includes('查询记忆') ||
    getComputedStyle(reason).textOverflow !== 'ellipsis') throw Error('tool preview missing');
summary.click();
await wait(() => stage.open && reason.offsetHeight > 120, 'full tool reason');
if (getComputedStyle(summary).display !== 'grid' || !text('记录结尾') || !text('3.00 秒') ||
    activity.scrollWidth > activity.clientWidth ||
    document.documentElement.scrollWidth > innerWidth)
  throw Error('shared styling or full scoped tool record missing');
if (text('群聊工具') || text('旧群撤权') || text('2.00 秒')) throw Error('stale group result');
const action = activity.querySelector('[aria-label="刷新活动"]');
const monologue = await wait(() => [...activity.querySelectorAll('details.ui-stage-row')]
  .find(row => row.querySelector('.ui-stage-label').textContent === '内心独白'), 'monologue');
monologue.querySelector('summary').click();
await wait(() => text('合成独白'), 'archived monologue');
window.mode = 'archive-error';
action.click();
await wait(() => text('同步失败') && action.getAttribute('aria-busy') === 'false',
  'failed activity refresh');
if (!text('合成独白') || !text('私聊工具')) throw Error('valid activity removed');
window.mode = 'ok';
action.click();
await wait(() => !text('同步失败') && action.getAttribute('aria-busy') === 'false',
  'archive recovered');
reason.scrollIntoView({block:'center', behavior:'instant'});
const finish = await trackReading(stage, activity, action, activity.querySelector('header'));
const initialReads = archives;
window.mode = 'error';
await wait(() => window.third && text('同步失败'), 'two completed samples');
if (text('实时读取失败') || action.getAttribute('aria-busy') !== 'false')
  throw Error('warning or busy state before third failure');
window.third();
await wait(() => text('实时读取失败'), 'three failed samples');
action.click();
await wait(() => window.manual && action.getAttribute('aria-busy') === 'true', 'manual retry');
if (archives !== initialReads || !text('私聊工具') || activity.querySelector('[role=alert]'))
  throw Error('activity reloaded an authorized sibling or inserted a banner');
window.manual();
await wait(() => action.getAttribute('aria-busy') === 'false', 'manual failure');
window.mode = 'ok';
await wait(() => !text('实时读取失败') && text('私聊工具'), 'next successful sample');
const measurement = await finish();
if (!stage.open || !monologue.open) throw Error('same attempt closed after refresh');
const oldConnection = window.connection;
oldConnection.close();
await wait(() => window.connection !== oldConnection && window.connection.readyState === 1 &&
  !text('实时读取失败') && text('私聊工具'), 'reconnect and recover');
window.mode = 'denied';
await wait(() => text('合成撤权') && !text('私聊工具') && !text('3.00 秒'), 'revoke current');
if (text('私聊合成正文') || document.body.textContent.includes('合成独白') || stage.isConnected)
  throw Error('stale message after access denial');
window.mode = 'ok';
document.querySelector('.ui-thread-actions .ui-region-feedback[data-phase=error] button').click();
await wait(() => text('私聊工具') && text('私聊合成正文') && archives > initialReads &&
  !text('合成撤权'), 'fresh thread and activity after restoring access');
if (document.querySelector('.ui-thread-activity details[open]')) throw Error('stale disclosure');
return measurement;
""",
        )
        print(f"QQ {width}px {result}")


def test_overview_warns_after_three_cold_start_failures(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=ROUND_EVENTS
            + """
const original = window.fetch.bind(window);
window.traceActive = true;
window.samples = [];
window.fetch = async (path, options) => {
  if (path === '/api/overview') {
    const response = await original(path, options);
    return Response.json({...await response.json(), thinking:window.traceActive});
  }
  if (path !== '/api/live-round') return original(path, options);
  return new Promise(resolve => window.samples.push({
    signal:options.signal,
    fail:(detail, status = 500) => resolve(Response.json({detail}, {status})),
    succeed:id => resolve(Response.json({active:true, round:{
      id, calls:[], tools:[], started_at:null, conversation:null, suggestion:null,
      stage_timings:{}, total_first_token_ms:null, total_end_to_end_ms:null,
    }})),
  }));
};
""",
        )
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
const sample = index => wait(() => window.samples[index - 1], 'live sample ' + index);
const warning = () => text('实时未更新');
(await sample(1)).fail('首次失败');
(await sample(2)).fail('再次失败');
const third = await sample(3);
if (warning()) throw Error('warning before the third completion');
third.fail('第三次失败');
await wait(() => warning() && document.querySelector('[aria-label="重试调用详情"]'),
  'cold warning');
const inspect = document.querySelector('[aria-label="实时调用详情"]');
inspect.click();
await wait(() => text('第三次失败'), 'latest completed read');
const retry = await sample(4);
await sleep(100);
if (!warning() || !text('第三次失败')) throw Error('warning lost during retry');
inspect.click();
retry.succeed(98);
await wait(() => text('轮次 #98') && !warning(), 'cold recovery');
""",
        )
        _evaluate(
            browser,
            """
const sample = index => wait(() => window.samples[index - 1], 'live sample ' + index);
const warning = () => text('实时未更新');
const changeTrace = active => {
  window.traceActive = active;
  notifyRound();
};
(await sample(5)).fail('上一轮首次失败');
(await sample(6)).fail('上一轮再次失败');
const abandoned = await sample(7);
if (warning()) throw Error('streak survived recovery');
changeTrace(false);
await wait(() => abandoned.signal.aborted && !text('轮次 #98') && !warning(), 'stop trace');
changeTrace(true);
const next = await sample(8);
abandoned.fail('上一轮迟到的撤权', 404);
next.fail('新一轮首次失败');
(await sample(9)).succeed(100);
if (warning() || text('上一轮迟到的撤权')) throw Error('stale failure in new trace');
await wait(() => text('轮次 #100') && !warning(), 'new trace');
(await sample(10)).fail('撤销实时访问', 404);
await wait(() => warning() && !text('轮次 #100'), 'immediate revocation');
document.querySelector('[aria-label="实时调用详情"]').click();
await wait(() => text('撤销实时访问'), 'revocation reason');
document.querySelector('[aria-label="重试调用详情"]').click();
const deniedRetry = await sample(11);
if (text('轮次 #100')) throw Error('denied data exposed on retry');
deniedRetry.fail('重试超时', 504);
await wait(() => document.querySelector('[aria-label="重试调用详情"][aria-busy="false"]'),
  'retry after denial');
if (text('轮次 #100')) throw Error('denied data exposed after timeout');
(await sample(12)).succeed(101);
await wait(() => text('轮次 #101') && !warning(), 'fresh data after access restored');
""",
        )


def test_overview_live_round_failure_threshold_and_recovery(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const original = window.fetch.bind(window);
window.samples = 0;
window.fetch = async (path, options) => {
  if (path === '/api/overview') {
    const response = await original(path, options);
    return Response.json({...await response.json(), thinking:true});
  }
  if (path !== '/api/live-round') return original(path, options);
  window.samples++;
  if (window.samples === 1) return Response.json({active:true,round:{
    id:99, calls:[], tools:[], started_at:null, conversation:null, suggestion:null,
    stage_timings:{}, total_first_token_ms:null, total_end_to_end_ms:null,
  }});
  if (window.samples === 4) await new Promise(resolve => window.failThird = resolve);
  if (window.samples === 5) await new Promise(resolve => window.finishRetry = resolve);
  if (window.leave) {
    window.pending = options.signal;
    await new Promise(resolve => window.finishLate = resolve);
    return Response.json({detail:'离页后故障'}, {status:500});
  }
  if (!window.recovered) return Response.json({detail:'合成故障'}, {status:500});
  return Response.json({active:false, round:null});
};
""",
        )
        _login_to(browser, "/overview")
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
await wait(() => text('轮次 #99') && window.failThird, 'third failed live sample');
if (text('实时未更新')) throw Error('early warning');
window.failThird();
await wait(() => text('实时未更新'), 'third failure');
await wait(() => window.finishRetry, 'pending warm retry');
if (!text('实时未更新') || !text('轮次 #99')) throw Error('lost warm warning or data');
window.recovered = true;
window.finishRetry();
await wait(() => text('待机中') && !text('实时未更新'), 'idle recovery');
link('/timeline').click();
await wait(() => heading('时间线'), 'leave idle overview');
window.leave = true;
link('/overview').click();
await wait(() => window.finishLate, 'request before leaving overview');
link('/timeline').click();
await wait(() => heading('时间线') && window.pending.aborted, 'abort on leaving overview');
window.finishLate();
await sleep(200);
if (text('离页后故障') || text('实时未更新')) throw Error('late overview error');
""",
        )
