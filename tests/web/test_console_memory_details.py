"""Exercise text details inside the isolated console with synthetic records."""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_text_candidate import FIXTURE, INPUT, _seed
from tests.web.test_console_memory_text_candidate import text_assets as text_assets
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_memory_details_read_edit_and_confirm(
    tmp_path: Path, text_assets: Path, width: int
) -> None:
    with (
        _picture_service(tmp_path, text_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 720) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        _seed(service)
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
const action = title => [...dialog().querySelectorAll('button:enabled')]
  .find(control => control.innerText.trim() === title);
const panel = () => dialog()?.querySelector('[role=region]');
const openRecord = async value => {
  const entry = await wait(() => row(value), 'record in directory');
  const opener = entry.querySelector('button[aria-haspopup=dialog]');
  if (!opener.innerText.includes(value)) throw Error('Excerpt is not part of the button');
  opener.focus();
  opener.click();
  await wait(() => panel()?.innerText.includes(value), 'full text');
  return opener;
};
await wait(ready, 'initial directory');
const opener = await openRecord('事实原文');
if (!panel().innerText.includes('合成证据') || !panel().innerText.startsWith('事实原文'))
  throw Error('Missing evidence or text is not first');
action('纠错历史').click();
await wait(() => panel().innerText.includes('没有已执行的操作'), 'empty history');
action('返回详情').click();
await wait(() => action('编辑'), 'return from history');
dialog().querySelector('[aria-label=关闭]').click();
await wait(() => !dialog() && document.activeElement === opener, 'focus returns to the record');
await openRecord('段落原文 00');
action('编辑').click();
const field = await wait(() => dialog().querySelector('textarea'), 'edit from details');
if (document.activeElement !== field) throw Error('Editor missing focus');
fill(field, '长文开头' + 'abcdef'.repeat(650) + '长文结尾');
(await wait(() => action('保存'), 'allow saving')).click();
await wait(() => !dialog() && row('长文开头'), 'saved from nested editor');
await openRecord('长文开头');
const body = panel();
if (!body.innerText.includes('长文结尾') || body.scrollHeight <= body.clientHeight ||
    body.scrollWidth > body.clientWidth + 1 || dialog().scrollHeight > dialog().clientHeight + 1)
  throw Error('The full text must scroll vertically inside the dialog');
body.scrollTop = body.scrollHeight;
await wait(() => body.scrollTop > 0, 'body scroll');
const bounds = dialog().getBoundingClientRect();
if (dialog().querySelector('h2').getBoundingClientRect().top < bounds.top ||
    action('删除').getBoundingClientRect().bottom > bounds.bottom)
  throw Error('Heading or actions scrolled off screen');
dialog().querySelector('summary').click();
await wait(() => body.innerText.includes('段落原文 00'), 'original available');
action('删除').click();
await wait(() => action('确认删除') && !panel().scrollTop, 'confirmation starts at top');
action('返回详情').click();
await wait(() => action('编辑'), 'cancel removal without losing details');
action('删除').click();
(await wait(() => action('确认删除'), 'confirm removal')).click();
await wait(() => !dialog() && !row('长文开头') && text('记忆已删除'), 'removed');
button('已移除').click();
await openRecord('长文开头');
if (action('编辑') || action('删除')) throw Error('Removed record still editable');
action('恢复').click();
(await wait(() => action('确认恢复'), 'confirm restoration')).click();
await wait(() => !dialog() && !row('长文开头') && text('记忆已恢复'), 'restored');
button('参与召回').click();
await wait(() => row('长文开头'), 'restored record returns to recall');
""",
        )
