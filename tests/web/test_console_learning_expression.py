"""正式控制台表达编辑与实时刷新浏览器回归。"""

from pathlib import Path

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

EXPRESSION_FIXTURE = """
const upstream = window.fetch;
const expressionFixture = window.expressionFixture = {
  rows: [{id:1, entry_key:'entry-1', situation:'合成情境', style:'原始合成表达',
    chat_id:'synthetic', chat_name:'合成会话', last_active_time:1, create_date:1,
    checked:false, modified_by:null, is_enabled:true}],
  writes: [], release: null, readFailure: false, denied: false, conflict: false,
  total: () => [...document.querySelectorAll('dt')]
    .find(label => label.innerText === '全部表达')?.nextElementSibling?.innerText,
};
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  const root = '/api/webui/expression';
  if (path === '/api/resources/learning/quality')
    return Response.json({enabled:true, items:[], total:0, sources:[]});
  if (!path.startsWith(root + '/')) return upstream(input, options);
  const fixture = expressionFixture;
  if (path === root + '/1' && options?.method === 'PATCH') {
    const update = JSON.parse(options.body);
    fixture.writes.push(update);
    if (fixture.conflict) return Response.json({detail:'合成版本冲突'}, {status:409});
    await new Promise(resolve => { fixture.release = resolve; });
    fixture.rows[0] = {...fixture.rows[0], ...update};
    return Response.json({success:true, data:fixture.rows[0]});
  }
  if (path === root + '/1') return Response.json({success:true, data:fixture.rows[0]});
  if (path === root + '/list') {
    if (fixture.denied) return Response.json({detail:'合成访问已撤回'}, {status:403});
    if (fixture.readFailure) return Response.json({detail:'合成列表更新失败'}, {status:503});
    return Response.json({success:true, data:fixture.rows, total:fixture.rows.length,
      page:1, page_size:20});
  }
  if (path === root + '/stats/summary') {
    return Response.json({success:true,data:{total:fixture.rows.length, recent_7days:1,
      disabled_count:0, chat_count:1, top_chats:{}}});
  }
  if (path === root + '/chats' || path === root + '/groups') {
    return Response.json({success:true,data:[]});
  }
  throw Error(`意外表达请求 ${options?.method ?? 'GET'} ${path}`);
};
"""


def test_learning_expression_pending_save_and_live_refresh(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=EXPRESSION_FIXTURE)
        _navigate(browser, "/learning?tab=expression", location="/learning")
        _evaluate(
            browser,
            """
await wait(() => text('原始合成表达') && expressionFixture.total() === '1', '表达列表与统计');
(await wait(() => document.querySelector('button[aria-label="编辑表达 1"]:not([disabled])'),
  '表达编辑入口')).click();
const field = await wait(() => [...document.querySelectorAll('dialog[open] textarea')]
  .find(input => input.value === '原始合成表达'), '原表达编辑框');
const valueSetter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
valueSetter.call(field, ' ');
field.dispatchEvent(new Event('input', {bubbles:true}));
button('保存表达').click();
await wait(() => field.closest('dialog').innerText.includes('请填写情境和表达方式。'),
  '本地字段校验应留在编辑器');
if (expressionFixture.writes.length || findCornerNotice('bottom', '请填写情境和表达方式。'))
  throw Error('本地校验触发写入或重复提示');
valueSetter.call(field, '合成修订表达');
field.dispatchEvent(new Event('input', {bubbles:true}));
(await wait(() => button('保存表达'), '保存表达')).click();
await wait(() => expressionFixture.release &&
  document.querySelector('dialog[open] button[aria-busy="true"]:disabled'), '保存正在进行');
const close = [...document.querySelectorAll('dialog[open] button')]
  .find(node => node.ariaLabel === '取消');
if (!close?.disabled) throw Error('保存期间取消按钮仍可用');
close.click();
""",
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key="Escape",
            code="Escape",
            windowsVirtualKeyCode=27,
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyUp",
            key="Escape",
            code="Escape",
            windowsVirtualKeyCode=27,
        )
        assert _evaluate(
            browser,
            """
if (!document.querySelector('dialog[open]')) throw Error('保存过程中 Escape 关闭了对话框');
expressionFixture.release();
await wait(() => !document.querySelector('dialog[open]') &&
  text('合成修订表达') && !text('原始合成表达'), '保存返回后关闭编辑框并刷新列表');
expressionFixture.rows.push({...expressionFixture.rows[0], id:2,
  entry_key:'live-entry', style:'后台合成表达'});
return expressionFixture.writes;
""",
        ) == [{"situation": "合成情境", "style": "合成修订表达"}]
        service.live.publish(LiveEvent("resources", {"resource": "expression"}))
        _evaluate(
            browser,
            """
await wait(() => text('后台合成表达') && expressionFixture.total() === '2',
  '实时事件刷新列表和统计');
if (!text('本页 2 条') || !text('共 2 条')) throw Error('非空列表缺少计数');
expressionFixture.rows = [];
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "expression"}))
        _evaluate(
            browser,
            """
await wait(() => text('没有符合条件的表达方式'), '表达列表已清空');
const assertEmpty = name => {
  const pager = document.querySelector(`form[aria-label="${name}跳页"]`);
  if (text('共 0 条') || text('本页 0 条') || pager)
    throw Error(`${name}空列表仍显示计数或分页`);
};
assertEmpty('表达方式列表');
button('表达质检记录').click();
await wait(() => text('没有匹配的质检记录'), '质检列表为空');
assertEmpty('质检记录');
""",
        )


@pytest.mark.parametrize(("width", "height"), [(375, 540), (1440, 844)])
def test_learning_expression_draft_retry_receipt_and_revocation(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=EXPRESSION_FIXTURE + "expressionFixture.rows[0].situation = '示例'.repeat(120);",
        )
        _navigate(browser, "/learning?tab=expression", location="/learning")
        _evaluate(
            browser,
            """
const f = expressionFixture;
const entry = () => document.querySelector('button[aria-label="编辑表达 1"]');
await wait(() => text('原始合成表达') && entry()?.offsetHeight &&
  !entry().closest('[inert]'), '表达列表');
const tabs = document.querySelector('[role=tablist][aria-label="学习"]');
const active = tabs.querySelector('[aria-selected=true]');
const panel = document.getElementById(active.getAttribute('aria-controls'));
const rows = nodes => new Set([...nodes].map(node =>
  Math.round(node.getBoundingClientRect().top))).size;
if (rows(tabs.querySelectorAll('[role=tab]')) !== 1) throw Error('学习页签换行');
const toolbar = document.querySelector('.ui-collection-content > [data-surface-frame] > .ui-card');
if (document.querySelector('.ui-collection-feedback')) throw Error('表达页空闲时保留反馈占位');
if (rows(toolbar.querySelectorAll('.ui-button-group > button')) > 2) throw Error('按钮超过两排');
const sort = toolbar.querySelector('select[data-tooltip*="缺少活动时间"]');
if (sort.selectedOptions[0].text !== '最近活动') throw Error('排序名称不明');
for (const element of [panel, document.documentElement, document.querySelector('.ui-collection')])
  if (element.scrollWidth > element.clientWidth + 1) throw Error('表达列表横向溢出');
const pager = document.querySelector('form[aria-label="表达方式列表跳页"]');
const search = document.querySelector('input[aria-label="搜索表达方式"]');
for (const element of [search, pager, entry()]) {
  element.scrollIntoView({block:'center',behavior:'instant'});
  const box = element.getBoundingClientRect();
  if (box.top < 0 || box.bottom > innerHeight) throw Error('短屏无法浏览表达');
}
entry().focus();
if (document.activeElement !== entry()) throw Error('编辑入口不可聚焦');
entry().click();
const field = await wait(() => [...document.querySelectorAll('dialog[open] textarea')]
  .find(input => input.value === '原始合成表达'), '长情境编辑');
const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
set.call(field, '保留合成草稿');
field.dispatchEvent(new Event('input', {bubbles:true}));
f.conflict = true;
const save = button('保存表达');
await Promise.all(save.closest('dialog').getAnimations().map(animation => animation.finished));
const beforeConflict = save.getBoundingClientRect();
button('保存表达').click();
await wait(() => findCornerNotice('bottom', '合成版本冲突'), '右下角显示版本冲突');
const afterConflict = button('保存表达').getBoundingClientRect();
if (beforeConflict.x !== afterConflict.x || beforeConflict.y !== afterConflict.y ||
    field.closest('dialog').querySelector('.ui-region-feedback'))
  throw Error('冲突提示占位或按钮移动');
if (!field.isConnected || field.value !== '保留合成草稿') throw Error('冲突丢失草稿');
f.conflict = false;
f.readFailure = true;
button('保存表达').click();
await wait(() => f.release, '等待更新');
f.release();
await wait(() => findCornerNotice('top', '表达已保存') &&
  findCornerNotice('bottom', '合成列表更新失败'), '区分保存和重读');
await wait(() => document.activeElement === entry(), '恢复编辑入口焦点');
const top = entry().getBoundingClientRect().top;
f.readFailure = false;
document.querySelector('button[aria-label=重新读取表达]').click();
await wait(() => text('保留合成草稿') && !findCornerNotice('bottom', '合成列表更新失败'),
  '重读成功');
if (Math.abs(entry().getBoundingClientRect().top - top) > 1) throw Error('恢复时列表跳动');
entry().click();
await wait(() => document.querySelector('dialog[open] textarea'), '撤回前可见详情');
f.denied = true;
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "expression"}))
        _evaluate(
            browser,
            """
await wait(() => text('合成访问已撤回'), '撤回反馈');
if (document.querySelector('dialog[open]') || text('保留合成草稿') ||
    document.querySelector('button[aria-label="编辑表达 1"]')) throw Error('撤回后仍可见');
""",
        )
