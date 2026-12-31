"""D384：验证常驻源码入口、键盘焦点和同源下载状态。"""

from pathlib import Path

import pytest

from tests.web.browser_harness import Browser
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


def _check_console_frame(browser: Browser) -> None:
    _evaluate(
        browser,
        """
await wait(() => heading('总览') && !document.getElementById('startup-shell'), 'overview');
const root = document.documentElement;
const frame = getComputedStyle(document.querySelector('.console-layout'));
const rail = document.querySelector('.console-nav');
const nav = getComputedStyle(rail);
const bar = document.querySelector('.desktop-titlebar');
const matchesNavigation = color => {
  if (bar && getComputedStyle(bar).backgroundColor !== color) return false;
  if (innerWidth <= 820) return nav.backgroundColor === color;
  // 宽屏收起时透出框架，展开时由伪元素绘制导航材质。
  if (nav.backgroundColor !== 'rgba(0, 0, 0, 0)') return false;
  const overlay = getComputedStyle(rail, '::after');
  if (overlay.backdropFilter === 'none') return overlay.backgroundColor === color;
  const sample = document.createElement('span');
  sample.style.backgroundColor = `color-mix(in srgb, ${color} 68%, transparent)`;
  document.body.append(sample);
  const expected = getComputedStyle(sample).backgroundColor;
  sample.remove();
  return overlay.backgroundColor === expected;
};
const matchesFrame = color => frame.backgroundColor === color && matchesNavigation(color);
if (!matchesFrame('rgb(245, 239, 225)') ||
    nav.borderRightWidth !== '0px' || nav.borderTopWidth !== '0px' ||
    (bar && getComputedStyle(bar).borderBottomWidth !== '0px')) throw Error('Light frame seams');
if (innerWidth > 820) {
  const panel = getComputedStyle(document.querySelector('.console-main'));
  const foot = getComputedStyle(document.querySelector('.shell-foot'));
  if (panel.borderTopWidth !== '1px' || foot.borderTopStyle !== 'dashed') {
    throw Error('Missing panel or group separator');
  }
}
root.dataset.theme = 'dark';
if (!matchesFrame('rgb(31, 35, 37)')) throw Error('Dark frame');
root.dataset.theme = 'light';
root.style.setProperty('--mat-nav-bg', 'rgb(12, 34, 56)');
if (!matchesNavigation('rgb(12, 34, 56)')) {
  throw Error('Navigation material override');
}
root.style.removeProperty('--mat-nav-bg');
""",
    )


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
        _check_console_frame(browser)
        _evaluate(
            browser,
            """
if (document.querySelector('.desktop-titlebar')) throw Error('Desktop controls in web mode');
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
const downloads = [...dialog.querySelectorAll('a[download]')];
if (downloads.length !== 2 || downloads.some(item =>
    !item.matches('.ui-btn-icon') || !item.ariaLabel?.includes('下载') || item.innerText.trim() ||
    item.dataset.tooltip !== item.ariaLabel || !item.querySelector('svg') || item.tabIndex !== 0)) {
  throw Error('下载按钮需保留链接名称与键盘操作');
}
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


@pytest.mark.parametrize("width", [760, 1280])
def test_desktop_controls_and_source_entry(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
window.__AUREUS_DESKTOP__ = true;
window.commands = [];
window.chrome.webview = new EventTarget();
chrome.webview.postMessage = command => commands.push(command);
""",
        )
        _navigate(browser, "/auth")
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('form input[name=password]'), 'login');
await wait(() => commands.join() === 'theme-light,ready', 'desktop handshake');
const scheme = document.querySelector('meta[name="color-scheme"]');
for (const mode of ['dark', 'light']) {
  window.dispatchEvent(new StorageEvent('storage', {key: 'aureus-theme', newValue: mode}));
  if (scheme.content !== mode || getComputedStyle(document.documentElement).colorScheme !== mode ||
      commands.at(-1) !== 'theme-' + mode) throw Error('Desktop theme drift');
}
const bar = document.querySelector('.desktop-titlebar');
if (!bar || bar.querySelectorAll('button').length !== 7 ||
    document.documentElement.scrollHeight > innerHeight) throw Error('Login title bar layout');
const noDrag = node => getComputedStyle(node).webkitAppRegion === 'no-drag';
if (getComputedStyle(bar.querySelector('.desktop-drag')).webkitAppRegion !== 'drag' ||
    ![...bar.querySelectorAll('button')].every(noDrag)) {
  throw Error('Drag area or actionable title bar controls lost their desktop regions');
}
if (!bar.querySelector('[aria-label="后退"]').disabled ||
    !bar.querySelector('[aria-label="前进"]').disabled) throw Error('Unexpected login history');
""",
        )
        _form(browser, GOOD)
        _check_console_frame(browser)
        _evaluate(
            browser,
            """
const bar = document.querySelector('.desktop-titlebar');
const action = label => bar.querySelector('button[aria-label="' + label + '"]');
const layout = document.querySelector('.console-layout').getBoundingClientRect();
if (layout.top !== bar.getBoundingClientRect().bottom || layout.bottom !== innerHeight ||
    document.documentElement.scrollHeight > innerHeight ||
    document.querySelector('nav').getBoundingClientRect().bottom > innerHeight) {
  throw Error('The title bar must reserve space for the console and navigation');
}
if (document.querySelector('nav [aria-label="源码与许可"]') || bar.innerText.trim()) {
  throw Error('Expected one icon-only license action');
}
const source = action('源码与许可');
source.focus();
const tip = await wait(() => document.querySelector('[role=tooltip]:popover-open'),
  'license tooltip');
if (!tip.textContent.includes('源码与许可') ||
    !getComputedStyle(tip).fontFamily.includes('Ark Pixel') ||
    bar.querySelector('[title]') || getComputedStyle(source, '::after').content !== 'none') {
  throw Error('Missing pixel tooltip');
}
source.click();
const dialog = await wait(() => document.querySelector('dialog[open]'), 'source dialog');
if (!dialog.querySelector('a[href="/console/notices.txt"][download]')) throw Error('Notices');
dialog.querySelector('.ui-dialog-actions button').click();
await wait(() => !document.querySelector('dialog[open]'), 'close dialog');
const back = action('后退');
const forward = action('前进');
const atEnd = path => location.pathname === path && !back.disabled && forward.disabled;
const atOverview = () => location.pathname === '/overview' && !forward.disabled && heading('总览');
link('/timeline').click();
await wait(() => atEnd('/timeline'), 'timeline');
back.click();
await wait(atOverview, 'back');
forward.click();
await wait(() => atEnd('/timeline'), 'forward');
back.click();
await wait(atOverview, 'back');
link('/people').click();
await wait(() => atEnd('/people'), 'branch');
action('打开根目录').click();
action('最小化').click();
action('最大化').click();
chrome.webview.dispatchEvent(new MessageEvent('message', { data: 'maximized' }));
await wait(() => action('还原窗口'), 'restore icon');
action('还原窗口').click();
chrome.webview.dispatchEvent(new MessageEvent('message', { data: 'restored' }));
await wait(() => action('最大化'), 'maximize icon');
action('关闭到托盘').click();
if (commands.join() !== 'theme-light,ready,theme-dark,theme-light,' +
    'open-root,minimize,toggle-maximize,toggle-maximize,hide') {
  throw Error(commands.join());
}
""",
        )
