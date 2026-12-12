"""D384：验证常驻源码入口、键盘焦点和同源下载状态。"""

from pathlib import Path

import pytest

from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [320, 1280])
def test_source_license_navigation_and_downloads(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const send = window.fetch.bind(window);
window.sourceRequests = [];
window.fetch = async (input, init) => {
  if (input !== '/console/source.zip') return send(input, init);
  sourceRequests.push(init.method);
  if (sourceRequests.length === 2) return new Response(null, {status:404});
  if (sourceRequests.length === 3) throw new TypeError('合成网络错误');
  return new Response(null, {headers:{'Content-Type':'application/zip'}});
};
""",
        )
        _navigate(browser, "/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => heading('总览') && !document.getElementById('startup-shell'), '总览就绪');
const trigger = await wait(() => document.querySelector('nav button[aria-label="源码与许可"]'),
  '源码入口');
const bounds = trigger.getBoundingClientRect();
if (bounds.left < 0 || bounds.top < 0 || bounds.right > innerWidth || bounds.bottom > innerHeight ||
    !trigger.contains(document.elementFromPoint(
      bounds.x + bounds.width/2, bounds.y + bounds.height/2))) {
  throw Error('源码入口未显示或被遮挡');
}
if (sourceRequests.length) throw Error('未打开窗口就请求了源码');
trigger.focus();
""",
        )
        for action in ("rawKeyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=action,
                key=" ",
                code="Space",
                windowsVirtualKeyCode=32,
            )
        _evaluate(
            browser,
            """
const dialog = await wait(() => document.querySelector('dialog[open]'), '键盘打开源码与许可');
await wait(() => dialog.querySelector('a[href="/console/source.zip"][download]'), '配套源码下载');
if (!dialog.innerText.includes('AGPL-3.0') ||
    !dialog.querySelector('a[href="/console/notices.txt"][download]') ||
    !dialog.contains(document.activeElement)) throw Error('许可、通知或焦点不符');
if (dialog.scrollWidth > dialog.clientWidth || document.documentElement.scrollWidth > innerWidth) {
  throw Error('源码与许可横向溢出');
}
""",
        )
        for action in ("rawKeyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent", type=action, key="Escape", windowsVirtualKeyCode=27
            )
        _evaluate(
            browser,
            """
const trigger = document.querySelector('nav button[aria-label="源码与许可"]');
await wait(() => !document.querySelector('dialog[open]') && document.activeElement === trigger,
  '关闭后焦点回归');
for (const state of ['未附带配套源码', '无法检查配套源码']) {
  trigger.click();
  const dialog = await wait(() => document.querySelector('dialog[open]'), '重新打开源码与许可');
  await wait(() => dialog.innerText.includes(state), state);
  if (dialog.querySelector('a[href="/console/source.zip"]') ||
      !dialog.querySelector('a[href="/console/notices.txt"][download]')) {
    throw Error('下载状态不符');
  }
  dialog.querySelector('.ui-dialog-actions button').click();
  await wait(() => !document.querySelector('dialog[open]'), '关闭源码与许可');
}
if (sourceRequests.join(',') !== 'HEAD,HEAD,HEAD') throw Error('检查次数或方法错误');
""",
        )
