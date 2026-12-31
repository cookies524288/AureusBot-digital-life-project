"""Check the actual gap between populated filters and results, including busy states."""

from pathlib import Path

import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_image_memory import CONTROL
from tests.web.test_console_learning_expression import EXPRESSION_FIXTURE
from tests.web.test_console_memory_home import TRACE
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import INPUT, _seed

pytestmark = pytest.mark.browser

MEASURE = """
const find = selector => document.querySelector(selector);
const box = node => node.getBoundingClientRect();
const settled = async node => {
  await wait(() => node.isConnected && !node.closest('[inert]'), 'ready panel');
  await document.fonts.ready;
  await Promise.all(document.getAnimations()
    .filter(a => Number.isFinite(a.effect.getComputedTiming().endTime))
    .map(a => a.finished.catch(() => {})));
};
const gap = (before, after, inset = 0) => {
  const expected = parseFloat(getComputedStyle(after).getPropertyValue('--layout-stack-gap'));
  const distance = box(after).top - inset - box(before).bottom;
  if (!(Math.abs(distance - expected) <= 1))
    throw Error(`filter gap ${distance}, expected ${expected}`);
};
// 结果滚动区借用行距绘制阴影。以首张卡片为准，扣除网格为焦点框预留的内边距。
const mediaGap = (before, grid) => {
  const inset = parseFloat(getComputedStyle(grid).getPropertyValue('--space-xs'));
  gap(before, grid.querySelector('.ui-media-card'), inset);
};
"""


@pytest.mark.parametrize("width", [1560, 390])
def test_filter_results_spacing(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 955) as browser,
    ):
        _seed(service)
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=TRACE)
        _navigate(browser, "/memory")
        _evaluate(
            browser,
            MEASURE
            + INPUT
            + """
await settled(await wait(() => row('段落原文 00'), 'loaded text'));
const list = find('[aria-label=文字记忆结果] [aria-label=文字记忆]');
gap(find('[aria-label=召回状态]').parentElement, list);
const top = box(list).top;
fill(search(), '新草稿');
await wait(() => text('关键词尚未查询'), 'idle draft feedback');
fill(search(), '');
window.memoryStatus = 500;
find('button[aria-label=刷新文字记忆]').click();
const retry = await wait(() => text('合成主页错误 500') &&
  find('button[aria-label=重新读取]'), 'retry');
if (Math.abs(box(list).top - top) > 1 || !retry.clientWidth || box(retry).right > innerWidth)
  throw Error('list moved or retry unavailable');
window.memoryStatus = 0;
retry.click();
await wait(() => !text('合成主页错误 500'), 'recovered');
fill(search(), '另一个草稿');
await wait(() => text('关键词尚未查询'), 'draft before switch');
const nav = find('nav[aria-label=长期记忆工作台]');
const before = box(nav).top;
nav.querySelector('a[href="/memory/flow"]').click();
await settled(await wait(() => heading('记忆流'), 'switch panel'));
if (text('关键词尚未查询') || Math.abs(box(nav).top - before) > 1)
  throw Error('feedback leaked or header shifted');
""",
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, "/memory/images")
        _evaluate(
            browser,
            MEASURE
            + """
await settled(await wait(() => find('[aria-label=图片记忆结果] .ui-media-card'), 'loaded images'));
mediaGap(find('[aria-label=筛选结果]'), find('[aria-label=图片记忆结果]'));
example.readFailure = true;
find('form[aria-label=查询图片记忆]').requestSubmit();
const retry = await wait(() => text('目录读回失败') && button('重试图片记忆'), 'retry images');
const error = find('[aria-label=读取图片记忆] [role=alert]');
if (!error.clientWidth || error.scrollHeight > error.clientHeight + 1 ||
    !retry.clientWidth || box(retry).right > innerWidth)
  throw Error(`clipped: ${error.clientWidth} ${error.scrollHeight} ${box(retry).right}`);
example.readFailure = false;
retry.click();
await wait(() => find('[aria-label=图片记忆结果] .ui-media-card'), 'restored images');
button('原图目录').click();
await settled(await wait(() => find('[aria-label=图片结果] .ui-media-card'), 'loaded catalog'));
mediaGap(find('form[aria-label=查询原图]'), find('[aria-label=图片结果]'));
""",
        )


@pytest.mark.parametrize("width", [1560, 390])
def test_expression_filter_and_scope_rows(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 955) as browser,
    ):
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=service.sessions.create(),
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=EXPRESSION_FIXTURE
            + """
const load = window.fetch;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.pathname === '/api/webui/expression/chats')
    return Response.json({success:true, data:Array.from({length:30}, (_, i) => ({
      chat_id:'demo-' + i, chat_name:'合成会话 ' + i + ' 示例'.repeat(10),
      account_id:'account-' + i, expression_count:i
    }))});
  return load(input, options);
};
""",
        )
        _navigate(browser, "/learning?tab=expression", location="/learning")
        _evaluate(
            browser,
            MEASURE
            + """
await settled(await wait(() => find('[aria-label=表达方式列表]'), 'loaded expressions'));
const cards = document.querySelectorAll('.ui-collection-content > [data-surface-frame] > .ui-card');
const disclosure = find('.ui-collection-sidebar summary');
if (disclosure) disclosure.click();
const description = await wait(() => find('[aria-label=表达方式浏览范围] small'), 'scope ids');
await settled(description);
const option = description.closest('button');
const pad = parseFloat(getComputedStyle(option).paddingBlockEnd);
const space = box(option).bottom - box(description).bottom;
if (space < pad - 1) throw Error(`account row clearance ${space}, expected ${pad}`);
gap(cards[0], cards[1]);
""",
        )
