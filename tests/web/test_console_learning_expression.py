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
  writes: [], release: null,
  total: () => [...document.querySelectorAll('dt')]
    .find(label => label.innerText === '全部表达')?.nextElementSibling?.innerText,
};
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  const root = '/api/webui/expression';
  if (!path.startsWith(root + '/')) return upstream(input, options);
  const fixture = expressionFixture;
  if (path === root + '/1' && options?.method === 'PATCH') {
    const update = JSON.parse(options.body);
    fixture.writes.push(update);
    await new Promise(resolve => { fixture.release = resolve; });
    fixture.rows[0] = {...fixture.rows[0], ...update};
    return Response.json({success:true, data:fixture.rows[0]});
  }
  if (path === root + '/1') return Response.json({success:true, data:fixture.rows[0]});
  if (path === root + '/list') {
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
valueSetter.call(field, '合成修订表达');
field.dispatchEvent(new Event('input', {bubbles:true}));
(await wait(() => button('保存表达'), '保存表达')).click();
await wait(() => expressionFixture.release &&
  document.querySelector('dialog[open] button[aria-busy="true"]:disabled'), '保存正在进行');
const close = [...document.querySelectorAll('dialog[open] button')]
  .find(node => node.innerText === '取消');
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
""",
        )
