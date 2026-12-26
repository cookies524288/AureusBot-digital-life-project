"""Replay concurrent memo edits against the published console and synthetic HTTP state."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


MEMO_RESPONSES = """
const original = window.fetch.bind(window);
const row = {id: 3, revision: 1, content: '初稿', created_at: '2026-12-24T12:00:00Z',
  updated_at: '2026-12-24T12:00:00Z'};
window.memo = row;
window.writes = [];
window.fetch = async (path, options) => {
  const url = new URL(path, location.href);
  if (url.pathname === '/api/overview') {
    if (window.deny) return Response.json({detail: '权限已撤回'}, {status: 403});
    if (window.failRead) return Response.json({detail: '刷新暂时失败'}, {status: 503});
    const other = {...row, id: 6, content: '另一条'};
    const memos = !window.memo ? [other] : row.revision === 1 ? [row, other] : [other, row];
    const overview = await (await original(path, options)).json();
    return Response.json({...overview, memos, memos_enabled: true,
      memos_max_items: window.overflow ? 1 : 2, memos_over_capacity: !!window.overflow});
  }
  if (!url.pathname.startsWith('/api/memos')) return original(path, options);
  const body = options.body && JSON.parse(options.body);
  const revision = body?.revision ?? Number(url.searchParams.get('revision'));
  writes.push([options.method, url.pathname, revision, body?.content]);
  if (window.overflow && options.method === 'POST')
    return Response.json({
      detail: {code: 'memo_over_capacity', message: '超出上限'}
    }, {status: 409});
  if (writes.length === 1) await new Promise(resolve => window.release = resolve);
  if (!window.memo) return Response.json({detail: '已删除'}, {status: 404});
  if (revision !== row.revision)
    return Response.json({
      detail: {code: 'memo_revision_conflict', message: '版本冲突', current: row}
    }, {status: 409});
  if (options.method === 'DELETE') {
    window.memo = null;
    return new Response(null, {status: 204});
  }
  row.content = body.content;
  row.revision++;
  return Response.json(row);
};
"""


def test_memo_editor_preserves_reviewed_version_and_draft(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "browser", service.origin, 390, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MEMO_RESPONSES)
        _navigate(browser, "/monitor")
        _form(browser, GOOD)
        _wait_head(browser, "观察")
        _evaluate(
            browser,
            """
const byLabel = label => document.querySelector(`button[aria-label="${label}"]:enabled`);
const dialog = () => document.querySelector('dialog[open]');
const edit = await wait(() => byLabel('编辑备忘录 #3'), 'edit available');
await wait(() => !edit.closest('[inert]'), 'interactive monitor');
edit.focus();
if (document.activeElement !== edit) throw Error('edit button not focusable');
edit.click();
const field = await wait(() => dialog()?.querySelector('textarea'), 'open editor');
field.focus();
Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(field, '我的修改');
field.dispatchEvent(new Event('input', {bubbles: true}));
Object.assign(memo, {revision: 2, content: '其他页面修改'});
(await wait(() => byLabel('刷新状态'), 'refresh ready')).click();
await wait(() => text('其他页面修改'), 'background refresh');
if (document.activeElement !== field || field.value !== '我的修改')
  throw Error('draft or focus lost');
window.failRead = true;
button('保存').click();
await wait(() => window.release && !button('保存'), 'double submit disabled');
window.release();
const review = () => button('已核对，保存我的草稿');
await wait(() => review() && text('刷新暂时失败'), 'conflict during failed refresh');
if (!dialog().innerText.includes('其他页面修改') || !dialog().innerText.includes('我的草稿') ||
    document.activeElement !== field || field.value !== '我的修改') throw Error('first conflict');
window.failRead = false;
Object.assign(memo, {revision: 3, content: '又改过一次'});
review().click();
await wait(() => dialog()?.innerText.includes('又改过一次') && review(), 'second conflict');
if (writes.length !== 2 || field.value !== '我的修改') throw Error('automatic retry or draft loss');
review().click();
await wait(() => !dialog() && text('我的修改'), 'save reviewed revision');
if (document.activeElement !== edit) throw Error('focus failed to return to original row');
for (const [i, [method, path, revision, draft]] of writes.entries()) {
  if (method !== 'PATCH' || path !== '/api/memos/3' || revision !== i + 1 || draft !== '我的修改')
    throw Error(JSON.stringify(writes));
}
byLabel('删除备忘录 #3').click();
await wait(() => button('确认删除'), 'open delete confirmation');
Object.assign(memo, {revision: 5, content: '不能直接删除'});
button('确认删除').click();
await wait(() => button('删除最新版本') && dialog().innerText.includes('不能直接删除'),
  'delete conflict requires new confirmation');
button('取消').click();
await wait(() => !dialog() && text('不能直接删除'), 'cancel deletion');
if (writes.length !== 4 || writes[3][2] !== 4) throw Error('delete cancel changed row');
edit.click();
await wait(() => button('保存'), 'edit before eviction');
window.memo = null;
button('保存').click();
await wait(() => text('仍可复制草稿'), 'missing row notice');
if (button('保存') || dialog().querySelector('textarea').value !== '不能直接删除')
  throw Error('missing row recreated or draft lost');
button('关闭').click();
await wait(() => !dialog() && !byLabel('编辑备忘录 #3'), 'evicted row removed');
byLabel('编辑备忘录 #6').click();
await wait(() => dialog(), 'different row');
if (dialog().querySelector('textarea').value !== '另一条') throw Error('unrelated draft');
window.deny = true;
(await wait(() => byLabel('刷新状态'), 'ready for revocation')).click();
await wait(() => text('权限已撤回') && !dialog() && !text('另一条'), 'revoke read permission');
""",
        )


def test_memo_delete_conflict_uses_latest_confirmed_revision(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "browser", service.origin, 1200, 800) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MEMO_RESPONSES)
        _navigate(browser, "/monitor")
        _form(browser, GOOD)
        _wait_head(browser, "观察")
        _evaluate(
            browser,
            """
const remove = await wait(() => document.querySelector('button[aria-label="删除备忘录 #3"]'),
  'delete available');
remove.click();
await wait(() => button('确认删除'), 'open confirmation');
Object.assign(memo, {revision: 2, content: '已更新'});
button('确认删除').click();
await wait(() => window.release && !button('确认删除'), 'submitting');
window.release();
const confirmLatest = await wait(() => button('删除最新版本'), 'review latest');
if (!document.querySelector('dialog[open]').innerText.includes('已更新') || writes.length !== 1)
  throw Error('missing review');
confirmLatest.click();
await wait(() => !document.querySelector('dialog[open]') && !remove.isConnected,
  'delete submitted');
if (writes.length !== 2 || writes.some(([method, path, revision], i) =>
    method !== 'DELETE' || path !== '/api/memos/3' || revision !== i + 1))
  throw Error(JSON.stringify(writes));
""",
        )


def test_new_memo_draft_survives_overflow_before_submit(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "browser", service.origin, 390, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MEMO_RESPONSES)
        _navigate(browser, "/monitor")
        _form(browser, GOOD)
        _wait_head(browser, "观察")
        _evaluate(
            browser,
            """
const add = await wait(() => document.querySelector('button[aria-label="新增备忘录"]:enabled'),
  'add allowed at capacity');
await wait(() => !add.closest('[inert]'), 'interactive monitor');
add.click();
const field = await wait(() => document.querySelector('dialog[open] textarea'), 'new memo draft');
Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')
  .set.call(field, '刚写的草稿');
field.dispatchEvent(new Event('input', {bubbles: true}));
window.overflow = true;
(await wait(() => button('保存'), 'create allowed before refresh')).click();
await wait(() => text('请先复制草稿') && add.disabled, 'overflow after rejected save');
if (field.value !== '刚写的草稿' || button('保存') || writes.length !== 1)
  throw Error('draft lost or insertion retried');
button('取消').click();
await wait(() => !field.isConnected && text('备忘录 · 2 / 1'), 'overflow visible');
for (const label of ['编辑备忘录 #3', '删除备忘录 #3']) {
  if (!document.querySelector(`button[aria-label="${label}"]:enabled`))
    throw Error('overflow blocked ' + label);
}
window.overflow = false;
(await wait(() => document.querySelector('button[aria-label="刷新状态"]:enabled'),
  'refresh ready')).click();
await wait(() => !add.disabled && !text('暂停新增'), 'add resumes');
""",
        )
