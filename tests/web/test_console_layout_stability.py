"""Sample the shipped UI while independent reads and actions are outstanding (D563)."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from tests.web.browser_harness import Browser
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_learning_emoji import EMOJI_FIXTURE
from tests.web.test_console_models_candidate import models_service
from tests.web.test_console_people_profiles import _login_cookie

pytestmark = pytest.mark.browser

_REQUESTS = """
const send = window.fetch;
const pending = new Map();
window.hold = path => {
  const gate = Promise.withResolvers();
  pending.set(path, gate);
  return gate;
};
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  const path = url.pathname.replace('/api/webui/emoji/', '');
  const feed = path + ':' + url.searchParams.get('hours');
  const key = pending.has(feed) ? feed : path;
  const gate = pending.get(key);
  if (gate) {
    gate.calls = (gate.calls ?? 0) + 1;
    gate.request = url.searchParams;
    const response = await gate.promise;
    pending.delete(key);
    if (response) return response.clone();
  }
  if (path === 'list') {
    const size = Number(url.searchParams.get('page_size'));
    const offset = (Number(url.searchParams.get('page')) - 1) * size;
    const total = url.searchParams.has('status') ? 0 : 497;
    const data = Array.from({length: Math.min(size, total - offset)}, (_, i) => {
      const id = row.id + offset + i;
      const hash = id.toString(16).padStart(64, '0');
      return id === row.id ? row : {...row, id, emoji_hash:hash, entry_key:'asset:' + hash,
        is_registered:false, status:'known', review:'unreviewed'};
    });
    return Response.json({success:true, total, data});
  }
  if (path === 'stats/summary') {
    const adopted = Number(row.is_registered);
    return Response.json({success:true, data:{total:497, known:497-adopted, adopted,
      unknown:0, discarded:0, candidate_count:adopted, formats:{gif:497},
      registration_limit:1000, review_auto_register:false}});
  }
  if (path.endsWith('/thumbnail'))
    return new Response(bytes(), {headers:{'Content-Type':'image/gif'}});
  return send(input, options);
};
"""

_MEASURE = """
const find = selector => document.querySelector(selector);
const labelled = label => find(`button[aria-label="${label}"]`);
const frames = async () => {
  await new Promise(requestAnimationFrame);
  await new Promise(requestAnimationFrame);
};
const settle = async element => {
  await frames();
  await Promise.allSettled(element.getAnimations({subtree:true})
    .filter(a => Number.isFinite(a.effect.getComputedTiming().endTime)).map(a => a.finished));
  await frames();
};
await wait(() => !find('#startup-shell') && find('.console-route:not([inert])'), 'Route open');
await document.fonts.ready;
const hit = node => {
  const box = node.getBoundingClientRect();
  const top = document.elementFromPoint(box.x + box.width/2, box.y + box.height/2);
  if (!node.contains(top))
    throw Error(`${node.ariaLabel || node.innerText} covered by ${top?.className}`);
};
const checkIcon = (node, label) => {
  if (node?.ariaLabel !== label || node.dataset.tooltip !== label || node.innerText.trim() ||
      !node.querySelector('svg.ui-icon path[d]') ||
      !node.offsetWidth || node.offsetWidth !== node.offsetHeight)
    throw Error('Invalid action for ' + label + ': ' + JSON.stringify({
      name:node?.ariaLabel, tooltip:node?.dataset.tooltip, caption:node?.innerText,
      glyph:!!node?.querySelector('svg.ui-icon path[d]'),
      size:[node?.offsetWidth, node?.offsetHeight]
    }));
};
// Sample every painted frame, including the frame between data arrival and remeasurement.
const track = (...nodes) => {
  const initial = nodes.map(node => node.getBoundingClientRect());
  const errors = new Map();
  let frame;
  function sample() {
    nodes.forEach((node, i) => {
      const box = node.getBoundingClientRect();
      const delta = ['x','y','width','height'].map(key => box[key] - initial[i][key]);
      if (!node.isConnected || !box.width || !box.height || delta.some(d => Math.abs(d) > 0.5))
        errors.set(i, `${node.ariaLabel || node.textContent} changed by [${delta}]`);
    });
    frame = requestAnimationFrame(sample);
  }
  sample();
  return async () => {
    await frames();
    cancelAnimationFrame(frame);
    if (errors.size) throw Error([...errors.values()].join(', '));
  };
};
"""

_EMOJI = """
const cards = () => [...document.querySelectorAll('.ui-asset-card')];
const refresh = () => labelled('刷新表情包');
const select = () => find('.ui-asset-batch button');
const ready = () => cards().length && button('下一页') && button('刷新表情包');
"""


@contextmanager
def _page(
    tmp_path: Path, script: str = "", *, overview: bool = False, narrow: bool = False
) -> Iterator[Browser]:
    width, height = (390, 844) if narrow else (1560, 990)
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument", source=EMOJI_FIXTURE + _REQUESTS + script
        )
        if overview:
            _navigate(browser, "/overview")
        else:
            _navigate(browser, "/learning?tab=emoji&emojiStatus=all", location="/learning")
        yield browser


@pytest.mark.parametrize("narrow", [False, True])
def test_overview_independent_reads_and_retry(
    tmp_path: Path, built_console: None, narrow: bool
) -> None:
    with _page(
        tmp_path, "window.snapshot = hold('/api/overview');", overview=True, narrow=narrow
    ) as browser:
        _evaluate(
            browser,
            _MEASURE
            + """
const recent = await wait(() => snapshot.request && button('刷新最近动态'), 'Recent activity');
await settle(find('.console-route'));
const links = [...document.querySelectorAll('nav[aria-label="常用页面"] a')];
if (links.length !== 4) throw Error('Missing dashboard links');
const theme = labelled('深色主题');
const header = track(theme);
snapshot.resolve();
await wait(() => text('测试状态'), 'Overview snapshot');
await settle(find('.console-route'));
await header();
if (!recent.isConnected || links.some(link => !link.isConnected))
  throw Error('Controls replaced while packing optional cards');
recent.scrollIntoView({block:'center', behavior:'instant'});
await frames();
recent.focus({preventScroll:true});
hit(recent);
const check = track(recent, theme, ...links);
const same = hold('/api/timeline');
recent.click();
await wait(() => same.request && recent.ariaBusy === 'true', 'Pending identical refresh');
await frames();
same.resolve();
await wait(() => button('刷新最近动态') && recent.ariaBusy !== 'true', 'Identical refresh');
await frames();
const failure = hold('/api/timeline');
recent.click();
await wait(() => failure.request && recent.ariaBusy === 'true', 'Pending refresh');
failure.resolve(Response.json({detail:'合成故障'}, {status:504}));
await wait(() => button('重试最近动态') && text('未更新'), 'Failed refresh');
await frames();
button('重试最近动态').click();
await wait(() => button('刷新最近动态') && !text('未更新'), 'Refresh recovered');
await check();
if (document.activeElement !== recent) throw Error('Refresh lost focus');
hit(recent);
for (const link of links) {
  link.scrollIntoView({block:'center', behavior:'instant'});
  await frames();
  hit(link);
}
""",
        )


def test_emoji_counts_selection_and_refresh(tmp_path: Path, built_console: None) -> None:
    with _page(tmp_path, "window.stats = hold('stats/summary');") as browser:
        _evaluate(
            browser,
            _MEASURE
            + _EMOJI
            + """
await wait(() => stats.request && cards().length && button('回收站'), 'Catalog before stats');
await settle(find('.console-route'));
const approve = button('通过表情包 #17');
const batch = find('.ui-asset-batch button[aria-label^="批量 "]');
checkIcon(button('回收站'), '回收站');
checkIcon(select(), '选择本页');
checkIcon(batch, batch.ariaLabel);
const check = track(button('回收站'), select(), batch, refresh(), button('下一页'), approve);
stats.resolve();
await wait(() => ready() && text('登记 0 / 1000'), 'Registration counts');
select().focus();
select().click();
await wait(() => cards().every(card => card.querySelector('input').checked), 'Select page');
checkIcon(select(), '取消本页选择');
const count = batch.ariaLabel.slice('批量 '.length);
if (!count.startsWith(cards().length + '/') || !batch.parentElement.innerText.includes(count))
  throw Error('Batch count must be visible outside the button');
await frames();
const reload = hold('list');
refresh().click();
await wait(() => reload.request && refresh().ariaBusy === 'true', 'Pending refresh');
await frames();
if (!cards().length || document.activeElement !== select())
  throw Error('Refresh lost rows or focus');
reload.resolve();
await wait(ready, 'Refresh completed');
select().click();
await wait(() => cards().every(card => !card.querySelector('input').checked), 'Clear selection');
const readback = hold('list');
approve.click();
await wait(() => readback.request && text('表情包已登记。'), 'Registration receipt');
await frames();
readback.resolve();
await wait(() => ready() && approve.disabled, 'Registration readback');
await check();
""",
        )


def test_emoji_pages_keep_authorized_rows_until_replacement(
    tmp_path: Path, built_console: None
) -> None:
    with _page(tmp_path) as browser:
        _evaluate(
            browser,
            _MEASURE
            + _EMOJI
            + """
await wait(ready, 'First page');
await settle(find('.console-route'));
const original = cards();
const total = Math.ceil(497 / original.length);
const page = () => find('.ui-pager-info').textContent;
const next = button('下一页');
const check = track(select(), next, refresh());
const second = hold('list');
next.focus();
next.click();
await wait(() => second.request?.get('page') === '2', 'Requested second page');
await frames();
if (document.activeElement !== next || next.ariaDisabled !== 'true')
  throw Error('Pending pager lost focus or accepted activation');
next.click();
await frames();
if (second.calls !== 1 || second.request.get('page') !== '2')
  throw Error('Repeated activation requested another page');
if (cards().length !== original.length || !original.every(card => card.isConnected) ||
    page().trim() !== '1 / ' + total)
  throw Error(`Pending page ${page()} with ${cards().length} cards`);
if (!select().disabled || original.some(card => !card.closest('[inert]') &&
    card.querySelector('.ui-asset-actions button:enabled')))
  throw Error('Stale review enabled');
second.resolve();
await wait(() => ready() && page().includes('2 / ' + total) &&
  cards()[0].ariaLabel === '表情包 #' + (17 + original.length), 'New page');
await check();
if (document.activeElement !== next || next.ariaDisabled === 'true')
  throw Error('Pager did not recover in place');
hit(button('下一页'));
hit(button('通过表情包 #' + (17 + original.length)));
""",
        )


def test_emoji_filter_and_access_boundaries(tmp_path: Path, built_console: None) -> None:
    with _page(tmp_path) as browser:
        _evaluate(
            browser,
            _MEASURE
            + _EMOJI
            + """
await wait(ready, 'Initial catalog');
const status = find('select[aria-label="表情包状态"]');
const choose = value => {
  status.value = value;
  status.dispatchEvent(new Event('change', {bubbles:true}));
};
const filtered = hold('list');
choose('discarded');
await wait(() => filtered.request?.get('status') === 'discarded', 'New filter');
await frames();
if (cards().length) throw Error('Previous page visible across filters');
filtered.resolve();
await wait(() => text('没有符合条件的表情包'), 'Empty result');
choose('all');
await wait(ready, 'All stickers restored');
const denied = hold('list');
button('下一页').click();
await wait(() => denied.request?.get('page') === '2', 'Page authorization');
denied.resolve(Response.json({detail:'合成权限撤销'}, {status:403}));
await wait(() => text('合成权限撤销'), 'Access revoked');
if (cards().length || text('合成表情示例')) throw Error('Revoked results retained');
""",
        )


def test_cache_dialog_stats_validation_and_receipt(tmp_path: Path, built_console: None) -> None:
    with _page(tmp_path) as browser:
        _evaluate(
            browser,
            _MEASURE
            + _EMOJI
            + """
await wait(ready, 'Catalog');
const stats = hold('thumbnail-cache/stats');
button('表情包工具').click();
(await wait(() => button('缩略图缓存'), 'Tools')).click();
await wait(() => stats.request && button('清理孤立缓存'), 'Pending cache statistics');
const dialog = find('dialog:modal');
await settle(dialog);
const clear = button('清空缓存');
const close = button('关闭');
const check = track(clear, close, button('清理孤立缓存'));
stats.resolve();
await wait(() => text('1 / 1 张'), 'Statistics loaded');
await frames();
const field = dialog.querySelector('input[type=number]');
const edit = value => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
field.focus();
edit('0');
await wait(() => text('请输入 1 到 1000'), 'Invalid preheat count');
await frames();
edit('100');
await wait(() => button('预热缓存'), 'Valid preheat count');
if (document.activeElement !== field) throw Error('Validation lost focus');
const cleanup = hold('thumbnail-cache/cleanup');
button('清理孤立缓存').click();
await wait(() => cleanup.request && clear.disabled, 'Pending cleanup');
await frames();
cleanup.resolve();
await wait(() => text('缓存清理完成。') && !clear.disabled, 'Cleanup receipt');
await check();
hit(clear);
hit(close);
""",
        )


def test_narrow_error_keeps_pager_and_review_stationary(
    tmp_path: Path, built_console: None
) -> None:
    socket = """
window.WebSocket = class extends WebSocket {
  constructor(url) { super(url); window.connection = this; }
};
"""
    with _page(tmp_path, socket, narrow=True) as browser:
        _evaluate(
            browser,
            _MEASURE
            + _EMOJI
            + """
await wait(() => ready() && window.connection?.readyState === WebSocket.OPEN, 'Live catalog');
await settle(find('.console-route'));
const targets = [button('下一页'), ...cards().at(-1).querySelectorAll('.ui-asset-actions button')];
targets.forEach(hit);
targets[0].focus();
const check = track(...targets);
const status = hold('/api/status');
connection.dispatchEvent(new MessageEvent('message', {data:JSON.stringify({
  type:'event', topic:'console', data:{section:'persona'}
})}));
await wait(() => status.request, 'Shell read');
status.resolve(Response.json({detail:'合成故障'}, {status:500}));
const notice = await wait(() => find('.toast-host .notice-card'), 'Shell error');
await settle(notice);
const bounds = notice.getBoundingClientRect();
if (Math.abs(innerHeight - bounds.bottom) > 40 || Math.abs(innerWidth - bounds.right) > 40)
  throw Error('Error moved away from the lower right to avoid a page control');
const dismiss = notice.querySelector('button[aria-label="关闭提示"]');
hit(dismiss);
dismiss.click();
await wait(() => !notice.isConnected, 'Notice dismissed');
await check();
targets.forEach(hit);
if (document.activeElement !== targets[0]) throw Error('Notice took focus');
""",
        )


@pytest.mark.parametrize("width", [390, 1560])
def test_people_controls_survive_first_read_paging_and_refresh(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=_REQUESTS + "window.people = hold('/api/people/overview');",
        )
        _navigate(browser, "/people")
        _evaluate(
            browser,
            _MEASURE
            + """
const refresh = await wait(() => people.request && labelled('刷新人物列表'), 'People first read');
await settle(find('.console-route'));
const rows = (start, count) => Array.from({length:count}, (_, i) => ({
  person_id:start+i, name:'合成人物' + (start+i), first_seen:'2026-01-01',
  accounts:[], affinity:null
}));
const overview = {enabled:true, can_change_special:true, special:[], robots:[], others:rows(1,36)};
const header = track(refresh, find('input[type=search]'));
people.resolve(Response.json(overview));
await wait(() => button('登记并锁定机器人') && button('下一页'), 'People actions ready');
const list = find('.ui-toolbar-body');
const jump = find('.ui-pager-jump');
const tabs = [...document.querySelectorAll('[role=tab]')];
const next = button('下一页');
checkIcon(button('登记并锁定机器人'), '登记并锁定机器人');
checkIcon(next, '下一页');
const controls = track(jump, next, ...tabs);
next.focus();
next.click();
await wait(() => text('第 2 / 3 页'), 'People page 2');
if (document.activeElement !== next || !list.isConnected) throw Error('Paging remounted controls');
list.scrollTop = 100;
const top = list.scrollTop;
if (innerWidth < 500 && !top) throw Error('Expected narrow scrolling');
const update = hold('/api/people/overview');
refresh.focus();
refresh.click();
await wait(() => update.request && list.ariaBusy === 'true', 'Refresh');
update.resolve(Response.json({...overview, special:rows(100,10), can_change_special:false}));
await wait(() => tabs[0].textContent.includes('10') && !button('登记并锁定机器人'), 'Read only');
await controls();
if (document.activeElement !== refresh || list.scrollTop !== top ||
    tabs[2].ariaSelected !== 'true' || !text('第 2 / 3 页')) throw Error('Refresh reset the view');
hit(jump);
const revoked = hold('/api/people/overview');
refresh.click();
revoked.resolve(Response.json({detail:'合成拒绝访问'}, {status:403}));
await wait(() => text('合成拒绝访问') && !find('.ui-preview-card'), 'Revoked');
await header();
hit(refresh);
""",
        )


@pytest.mark.parametrize("width", [390, 1560])
def test_monitor_independent_reads_and_refresh(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=_REQUESTS
            + """
window.monitorReads = () => [
  hold('/api/overview'), hold('/api/monitor/pseudo-cli'),
  ...[72, 24, 720].map(hours => hold('/api/timeline:' + hours)),
];
window.first = monitorReads();
""",
        )
        _navigate(browser, "/monitor")
        _evaluate(
            browser,
            _MEASURE
            + """
const [status, terminal, hormones, recent, persona] = first;
const refresh = labelled('刷新状态');
const headings = ['激素', '最近活动', '人设变化'].map(name =>
  find(`[role=region][aria-label="${name}"] header`));
const time = '2026-01-01T00:00:00Z';
const snapshot = revision => Response.json({
  thinking:false, current_task:revision === 1 ? '' : '合成任务'.repeat(50),
  state_text:revision === 1 ? '' : '合成摘要'.repeat(50), energy_level:0.25, energy_tier:'节省',
  memos_enabled:true, memos_max_items:20, memos_over_capacity:false,
  memos:[{id:3, revision, content:'合成备忘录' + revision, created_at:time, updated_at:time}],
});
const feed = title => Response.json({records:[{
  id:1, time, actor:'me', event_type:'judgment', channel:'web', visibility:'user_only',
  content:title, metadata:{},
}]});
await wait(() => first.every(g => g.request) && refresh.disabled, 'Five independent reads');
await settle(find('.console-route'));
const initial = track(refresh, ...headings);
persona.resolve(Response.json({detail:'合成人设读取失败'}, {status:503}));
const retry = await wait(() => labelled('重试人设变化'), 'Independent retry');
const keepRetry = track(retry);
status.resolve(snapshot(1));
const add = await wait(() => labelled('新增备忘录'), 'Memo ready before terminal');
const edit = labelled('编辑备忘录 #3');
const remove = labelled('删除备忘录 #3');
const keepMemos = track(add, edit, remove);
terminal.resolve(Response.json({mode:'idle', model_context_text:'第一份请求'}));
await wait(() => text('第一份请求'), 'Terminal ready');
recent.resolve(feed('第一份活动'));
await wait(() => text('第一份活动'), 'Recent ready');
hormones.resolve(feed('第一份判断'));
await wait(() => text('第一份判断') && !refresh.disabled, 'All reads finished');
await Promise.all([initial(), keepRetry(), keepMemos()]);
retry.scrollIntoView({block:'center', behavior:'instant'});
await frames();
hit(retry);
const onlyPersona = hold('/api/timeline:720');
retry.click();
await wait(() => onlyPersona.request && retry.ariaBusy === 'true', 'Retry only persona');
hit(retry);
onlyPersona.resolve(feed('第一份人设'));
await wait(() => text('第一份人设') && !refresh.disabled, 'Persona recovered');
edit.scrollIntoView({block:'center', behavior:'instant'});
await frames();
edit.focus({preventScroll:true});
[add, edit, remove].forEach(hit);
const copy = labelled('复制上下文');
const check = track(refresh, add, edit, remove, copy, ...headings);
const clipboard = Promise.withResolvers();
Object.defineProperty(navigator, 'clipboard', {value: {writeText: value => {
  clipboard.text = value;
  return clipboard.promise;
}}});
copy.click();
if (clipboard.text !== '第一份请求') throw Error('Wrong request copied');
const next = monitorReads();
refresh.click();
await wait(() => next.every(g => g.request) && refresh.disabled, 'Monitor refresh');
if (!text('第一份人设') || !text('合成备忘录1')) throw Error('Lost authorized data');
next[0].resolve(snapshot(2));
await wait(() => text('合成备忘录2') && text('合成任务'), 'Updated snapshot');
next[1].resolve(Response.json({mode:'lobby', model_context_text:'第二份请求'.repeat(200)}));
await wait(() => text('第二份请求'), 'Long terminal');
next[2].resolve(feed('第二份判断'.repeat(100)));
next[3].resolve(Response.json({detail:'合成刷新故障'}, {status:504}));
next[4].resolve(Response.json({records:[]}));
await wait(() => text('第二份判断') && labelled('重试最近活动') && !refresh.disabled,
  'Refresh done');
clipboard.resolve();
await check();
if (text('已复制')) throw Error('Stale receipt on a different request');
if (!text('第一份活动') || document.activeElement !== edit) throw Error('Lost data or focus');
[add, edit, remove].forEach(hit);
""",
        )


@pytest.mark.parametrize("width", [375, 1560])
def test_model_commands_stay_in_place_during_cold_read_and_retry(
    tmp_path: Path, built_console: None, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=CONSOLE_ROOT) as (origin, rig, trace),
        _console_browser(tmp_path / "chrome", origin, width, 900) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="North"\nprotocol="openai"\n'
            '[[models]]\nname="First"\nprovider="North"\nidentifier="first"\n',
            encoding="utf-8",
        )
        _set_motion_preference(browser, reduced=width == 375)
        _login_cookie(browser, origin)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=_REQUESTS + "window.firstModels = hold('/api/models');",
        )
        _navigate(browser, "/overview")
        _evaluate(
            browser,
            _MEASURE
            + """
const models = link('/models');
models.dispatchEvent(new MouseEvent('mouseover', {bubbles:true}));
await sleep(200);
if (firstModels.request) throw Error('Navigation intent read private configuration');
models.click();
const table = await wait(() => firstModels.request && find('table[aria-label="模型列表"]') &&
  find('.console-route:not([inert]) table[aria-label="模型列表"]'), 'Model shell');
const pending = table.querySelector('.ui-loading-dots');
if (!pending || !table.querySelector('thead')) throw Error('Missing table or local read indicator');
const action = title => [...document.querySelectorAll('.ui-directory-editor button')]
  .find(control => control.ariaLabel === title);
const add = action('添加模型'), provider = action('添加厂商');
const filter = find('select[aria-label="按类型筛选"]');
const search = find('input[type=search]');
if (![add, provider, filter].every(control => control?.disabled))
  throw Error('Incomplete model data enabled controls');
await document.fonts.ready;
checkIcon(add, '添加模型');
checkIcon(provider, '添加厂商');
const glyph = control => control.querySelector('path').getAttribute('d');
if (glyph(add) === glyph(provider))
  throw Error('Model and provider creation need distinct icons');
await settle(table.closest('.console-route'));
const check = track(add, provider, filter, search);
const pixels = pending.querySelector('[aria-hidden]');
const animation = pixels.getAnimations().find(a => a.animationName === 'motion-loading-dots');
const reduced = matchMedia('(prefers-reduced-motion:reduce)').matches;
if (reduced === Boolean(animation)) throw Error('Unexpected loading motion');
if (animation) {
  const timing = animation.effect.getTiming();
  if (timing.delay !== 150 || timing.duration !== 900 ||
      animation.effect.getKeyframes().length !== 4) throw Error('Unexpected dot timing');
}
await sleep(3200);
if (find('#console-wait-status:not([hidden]), .toast-host .notice-card') ||
    !pending.isConnected || text('后端忙')) throw Error('Slow read leaked into notices');
firstModels.resolve(Response.json({detail:'合成模型读取失败'}, {status:500}));
const retry = await wait(() => text('合成模型读取失败') && labelled('重新读取模型配置'),
  'Genuine error and retry');
if (pending.isConnected || !provider.disabled || !add.disabled) throw Error('Failed read state');
const second = hold('/api/models');
retry.click();
await wait(() => second.request && find('table .ui-loading-dots'), 'Pending retry');
await frames();
second.resolve();
await wait(() => find('input[aria-label="启用模型 First"]') && !add.disabled && !provider.disabled,
  'Enable after successful read');
await settle(find('.console-route'));
await check();
[add, provider, filter, search].forEach(hit);
link('/overview').click();
await wait(() => heading('总览') && !table.isConnected, 'Return to Overview');
const duplicate = hold('/api/models');
link('/models').click();
await wait(() => find('input[aria-label="启用模型 First"]'), 'Fresh model cache');
await frames();
if (duplicate.request || find('.ui-directory-editor .ui-loading-dots'))
  throw Error('Reopening a fresh model page restarted its read');
""",
        )
        assert trace.reads == 1 and trace.writes == 0
