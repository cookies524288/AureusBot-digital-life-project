"""Exercise the gallery in the real settings route, including its local plugin renderer."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    GOOD,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import app_fixture

pytestmark = pytest.mark.browser

_CONTROLS = """
const gallery = await wait(() => document.querySelector('.console-route:not([inert]) .ui-gallery'),
  '设置内的部件与动效预览');
const preview = gallery.querySelector('.ui-gallery-preview');
const action = (name, parent = gallery) => [...parent.querySelectorAll('button:enabled')]
  .find(node => node.getClientRects().length &&
    (node.ariaLabel || node.innerText.trim()) === name);
const dropdown = label => [...gallery.querySelectorAll('select')].find(select =>
  select.getAttribute('aria-label') === label ||
  [...select.labels].some(node => node.textContent.trim() === label));
const select = (field, value) => {
  field.value = value;
  field.dispatchEvent(new Event('change', {bubbles:true}));
};
const search = () => gallery.querySelector('[role=combobox][aria-label=按名称查找示例]');
const list = () => gallery.querySelector('[role=listbox][aria-label=示例索引]');
const fits = node => {
  if (!node?.clientWidth || node.scrollWidth > node.clientWidth + 1)
    throw Error('预览被裁切或横向滚动 ' + node?.className);
};
const focused = node => {
  if (document.activeElement !== node) throw Error('焦点丢失 ' + node?.innerText);
  const rect = node.getBoundingClientRect();
  const center = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
  if (!node.contains(center) || rect.left < -1 || rect.right > innerWidth + 1)
    throw Error('聚焦项被遮挡或超出屏幕 ' + node.innerText);
};
const loaded = name => performance.getEntriesByType('resource').some(entry =>
  new URL(entry.name).pathname.includes('/' + name + '-'));
const frame = () => new Promise(resolve =>
  requestAnimationFrame(() => requestAnimationFrame(resolve)));
"""


def _exercise(browser: Browser, script: str) -> None:
    _evaluate(browser, _CONTROLS + script)


def _press(browser: Browser, key: str, code: int) -> None:
    for event in ("keyDown", "keyUp"):
        browser.command(
            "Input.dispatchKeyEvent",
            type=event,
            key=key,
            code=key,
            windowsVirtualKeyCode=code,
            **({"text": "\r"} if event == "keyDown" and key == "Enter" else {}),
        )


@contextmanager
def _gallery(tmp_path: Path, width: int) -> Iterator[Browser]:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, width, 844) as browser,
    ):
        _navigate(browser, "/config", location="/auth")
        _form(browser, GOOD)
        _exercise(
            browser,
            """
await wait(() => action('查找示例') && action('窄屏预览'), '可交互的画廊索引');
await document.fonts.ready;
await frame();
if (loaded('TemplateExamples') || loaded('PluginExamples') ||
    gallery.querySelector('[aria-label=页面模板],[aria-label=插件预览],.ui-gallery-stage'))
  throw Error('尚未选择的示例已加载');
const preferences = () => ['font','density','theme'].map(key =>
  [document.documentElement.dataset[key], localStorage.getItem('aureus-' + key)]);
const initial = JSON.stringify(preferences());
const address = location.href;
const count = history.length;
const changes = [];
const fetchRequest = window.fetch;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path.startsWith('/api/')) changes.push(path);
  return fetchRequest(input, options);
};
for (const method of ['setItem','removeItem','clear']) {
  const apply = Storage.prototype[method];
  Storage.prototype[method] = function(...args) {
    if (this === localStorage) changes.push(method);
    return apply.apply(this, args);
  };
}
window.checkGallery = () => {
  if (changes.length || initial !== JSON.stringify(preferences()) ||
      location.href !== address || history.length !== count)
    throw Error('预览发起接口调用、改写偏好或跳转了实际页面 ' + changes.join());
};
""",
        )
        yield browser
        _exercise(browser, "await frame(); window.checkGallery();")
        assert not fixture.config_writes


def _find(browser: Browser, name: str) -> None:
    _exercise(browser, "action('查找示例').focus();")
    _press(browser, "Enter", 13)
    _exercise(browser, "await wait(() => search() === document.activeElement, '检索焦点');")
    browser.command("Input.insertText", text=name)
    _press(browser, "ArrowDown", 40)
    _exercise(
        browser,
        f"const symbol = '{name}';"
        + """
await frame();
const target = document.getElementById(search().getAttribute('aria-activedescendant'));
if (!list()?.contains(target) || !target.innerText.startsWith(symbol))
  throw Error('当前选项未匹配公开名称 ' + symbol);
fits(list());
await Promise.all(search().parentElement.getAnimations().map(effect => effect.finished));
focused(search());
const view = document.querySelector('#cf-details').getBoundingClientRect();
for (const node of [search(), target]) {
  const rect = node.getBoundingClientRect();
  if (rect.top < Math.max(0, view.top) - 1 || rect.bottom > Math.min(innerHeight, view.bottom) + 1)
    throw Error('示例搜索框或当前结果被裁切 ' + symbol);
}
""",
    )
    _press(browser, "Enter", 13)
    _exercise(
        browser,
        """
await wait(() => !search() && document.activeElement === preview, '定位成功并移交焦点');
fits(preview);
const {left, right, top} = preview.getBoundingClientRect();
if (left < -1 || right > innerWidth + 1 || top < -1 || top >= innerHeight)
  throw Error('定位后预览起点不在视口');
""",
    )


def _native_cancel_visible(browser: Browser) -> bool:
    # Chromium reports the host's display for getComputedStyle(input, pseudo).
    # Inspect the actual cancel control inside the focused input instead.
    field = browser.command("Runtime.evaluate", expression="document.activeElement")["result"]
    node = browser.command("DOM.describeNode", objectId=field["objectId"], depth=3, pierce=True)[
        "node"
    ]
    clear = next(
        child
        for shadow in node["shadowRoots"]
        for container in shadow["children"]
        for child in container.get("children", [])
        if "-webkit-search-cancel-button" in child.get("attributes", [])
    )
    control = browser.command("DOM.resolveNode", backendNodeId=clear["backendNodeId"])["object"]
    result = browser.command(
        "Runtime.callFunctionOn",
        objectId=control["objectId"],
        functionDeclaration="function() {return this.getClientRects().length > 0}",
    )
    return result["result"]["value"]


@pytest.mark.parametrize(
    ("width", "height", "desktop"),
    [
        (390, 844, False),
        (627, 474, True),
        (640, 480, False),
        (960, 640, False),
        (1280, 800, False),
    ],
)
def test_short_settings_search_and_gallery(
    tmp_path: Path, built_console: None, width: int, height: int, desktop: bool
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, sessions),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        if desktop:
            browser.command(
                "Page.addScriptToEvaluateOnNewDocument",
                source="""
window.__AUREUS_DESKTOP__ = true;
window.chrome.webview = new EventTarget();
chrome.webview.postMessage = () => {};
""",
            )
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        _navigate(browser, "/config")
        _exercise(
            browser, "await document.fonts.ready; document.querySelector('#cf-search').focus();"
        )
        assert browser.evaluate("!!document.querySelector('.desktop-titlebar')") == desktop
        check_layout = """
await frame();
const details = document.querySelector('#cf-details');
const tabs = document.querySelector('.cfg-tabs');
const feedback = document.querySelector('.config-feedback [role=status]');
const row = tabs.querySelector('button').offsetHeight;
const font = details.querySelector('select[aria-label=界面字体]');
const reset = details.querySelector('button[aria-label=恢复界面字体默认值]');
// 短屏或搜索结果展开时，先在详情区滚到字体所在行。
font.scrollIntoView({block: 'center', behavior: 'instant'});
await frame();
const style = getComputedStyle(font);
const arrow = getComputedStyle(font.parentElement, '::after');
const context = document.createElement('canvas').getContext('2d');
context.font = style.fontSize + ' ' + style.fontFamily;
const selectedWidth = context.measureText(font.selectedOptions[0].textContent).width;
const available = font.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
if (selectedWidth > available + 1 || font.scrollWidth > font.clientWidth + 1 ||
    !parseFloat(arrow.width) || parseFloat(arrow.width) + parseFloat(arrow.right) >
      parseFloat(style.paddingRight))
  throw Error('界面字体的选项或箭头被裁切');
const field = font.getBoundingClientRect(), resetBox = reset.getBoundingClientRect();
if (field.right > resetBox.left || Math.abs(field.top - resetBox.top) > 1)
  throw Error('界面字体与重置按钮未对齐');
if (details.clientHeight < 3 * row || tabs.clientHeight < row)
  throw Error('设置详情、分区或反馈区域被压缩');
if (!feedback?.textContent.includes('重启后生效') || !feedback.getBoundingClientRect().height)
  throw Error('待重启设置提示不可见');
for (const region of [details, tabs, feedback, font, reset]) {
  const rect = region.getBoundingClientRect();
  const center = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
  if (!region.contains(center))
    throw Error('设置区域被遮挡 ' + region.className);
}
"""
        _exercise(browser, check_layout)
        browser.command("Input.insertText", text="模型")
        _exercise(
            browser,
            """
const first = await wait(() => document.querySelector('[data-result]'), '搜索结果');
const result = first.getBoundingClientRect(), listbox = first.parentElement.getBoundingClientRect();
if (result.top < listbox.top - 1 || result.bottom > listbox.bottom + 1)
  throw Error('搜索首项未完整显示');
""",
        )
        assert not _native_cancel_visible(browser)
        _press(browser, "ArrowDown", 40)
        _exercise(browser, check_layout + "focused(document.querySelector('[data-result]'));")
        _press(browser, "Escape", 27)
        _exercise(
            browser,
            """
const field = document.querySelector('#cf-search');
await wait(() => !field.value, '重置搜索');
focused(field);
""",
        )
        browser.command("Input.insertText", text="模型")
        _exercise(
            browser,
            """
const clear = await wait(() => document.querySelector(
  'button[aria-label=清空设置搜索]:not([hidden])'), '清空按钮');
clear.focus();
focused(clear);
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
const field = document.querySelector('#cf-search');
await wait(() => !field.value, '按钮清空搜索');
focused(field);
preview.querySelector('input[type=search]').focus();
""",
        )
        browser.command("Input.insertText", text="示例")
        assert _native_cancel_visible(browser)
        _find(browser, "StageRow")
        assert not fixture.config_writes


@pytest.mark.parametrize("width", [375, 1440])
def test_public_gallery_keyboard_and_narrow_layout(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with _gallery(tmp_path, width) as browser:
        _exercise(
            browser,
            """
const stackGap = () => parseFloat(
  getComputedStyle(preview.querySelector('.ui-layout-sample .ui-stack')).rowGap);
const variants = preview.querySelector('[aria-label=按钮变体]');
const single = action('开', variants), long = action('恢复默认设置', variants);
fits(variants);
fits(single);
fits(long);
if (single.offsetWidth !== single.offsetHeight || long.offsetHeight !== single.offsetHeight ||
    long.offsetWidth <= single.offsetWidth || (2 * long.offsetWidth) % long.offsetHeight !== 0)
  throw Error('单字按钮应为正方形，长按钮应按半高步进并保留单行');
const normal = getComputedStyle(preview).backgroundColor;
action('深色').click();
select(dropdown('预览密度'), 'compact');
await wait(() => preview.dataset.uiPreviewTheme === 'dark' && stackGap() === 8 &&
  getComputedStyle(preview).backgroundColor !== normal, '局部深色和紧凑密度');
select(dropdown('预览密度'), 'spacious');
await wait(() => stackGap() === 16, '局部宽松密度');
action('窄屏预览').focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
await wait(() => action('窄屏预览').ariaPressed === 'true' && preview.hasAttribute('data-narrow')
  && preview.getBoundingClientRect().width <= 376, '窄屏尺寸');
fits(preview);
action('查找示例').focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
await wait(() => list() && search() === document.activeElement, '键盘打开完整索引');
const keys = [...list().querySelectorAll('[role=option]')].map(node => node.firstChild.textContent);
for (const key of [
  'Button','StageRow','DirectoryDetail','ResourcePage','SettingsPage','DashboardPage',
  'ConversationPage','TaskPage','route-enter','dialog-enter','drawer-enter','press','notice',
  'status-pulse','activity-blink','flow-dash','ambient-orbit','nav-expand','card-hover',
  'tab-switch','control-feedback','item-enter',
]) if (!keys.includes(key)) throw Error('索引缺少公开名称 ' + key);
fits(list());
await Promise.all(search().parentElement.getAnimations().map(effect => effect.finished));
focused(search());
""",
        )
        _press(browser, "Escape", 27)
        _exercise(browser, "await frame(); focused(action('查找示例'));")
        _find(browser, "StageRow")
        _exercise(
            browser,
            """
const failed = await wait(() => preview.querySelector('.ui-stage-row[data-tone=error] > summary'),
  '定位到可展开的失败阶段');
failed.focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
await wait(() => preview.innerText.includes('文件仍保存在本机'), '键盘展开失败原因');
const usage = [...gallery.querySelectorAll('summary')]
  .find(s => s.innerText.includes('用法与来源'));
usage.focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
const usage = await wait(() => [...gallery.querySelectorAll('details[open]')]
  .find(item => item.innerText.includes('用法与来源')), '查阅公开用法');
if (preview.ariaLabel !== 'StageRow 示例' || !usage.innerText.includes('src/ui') ||
    !usage.innerText.includes('src/ui/gallery/DesignGallery.tsx'))
  throw Error('未展示所选名称和来源');
fits(usage);
if (loaded('TemplateExamples')) throw Error('索引部件时加载了页面示例');
""",
        )
        _find(browser, "ResourcePage")
        _exercise(
            browser,
            """
const sample = await wait(() => preview.querySelector('[aria-label=示例文档]'), '真实资料页');
if (!loaded('TemplateExamples')) throw Error('未按需载入模板');
const record = sample.querySelector('button[aria-label=月度归档]');
record.focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
const back = await wait(() => action('返回列表', preview), '窄屏详情返回操作');
await frame();
focused(back);
const value = preview.querySelector('.ui-directory-detail dd');
if (!value.innerText.includes('archive_2026_december_reference_materials_long_identifier'))
  throw Error('长文档标识缺失');
fits(value);
fits(preview);
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
await frame();
focused(preview.querySelector('button[aria-label=月度归档]'));
""",
        )
        for name, title in [("SettingsPage", "通知偏好"), ("DashboardPage", "阅读统计")]:
            _find(browser, name)
            _exercise(
                browser,
                f"""
await wait(() => preview.innerText.includes('{title}'), '已定位 {name}');
fits(preview);
""",
            )
        _find(browser, "ConversationPage")
        _exercise(
            browser,
            """
const draft = await wait(() => preview.querySelector('.ui-composer textarea'), '示例笔记');
fits(preview);
draft.focus();
""",
        )
        browser.command("Input.insertText", text="草稿仍在本地")
        _exercise(
            browser,
            """
const toggle = [...preview.querySelectorAll('label')].find(l => l.innerText.includes('模拟断线'));
toggle.click();
await wait(() => preview.querySelector('.ui-composer button[type=submit]').disabled,
  '断线后禁止发送');
preview.querySelector('.ui-composer textarea').focus();
""",
        )
        _press(browser, "Enter", 13)
        _exercise(
            browser,
            """
if (preview.querySelector('.ui-composer textarea').value !== '草稿仍在本地' ||
    !preview.innerText.includes('已记录 0 条'))
  throw Error('断线后仍发送或草稿丢失');
[...preview.querySelectorAll('label')].find(l => l.innerText.includes('模拟断线')).click();
const send = await wait(() => preview.querySelector('.ui-composer button[aria-label=发送]:enabled'),
  '恢复连接');
send.click();
await wait(() => preview.innerText.includes('已记录 1 条') &&
  preview.innerText.includes('草稿仍在本地'), '模拟发送成功');
""",
        )
        _find(browser, "TaskPage")
        _exercise(
            browser,
            """
const download = await wait(() => preview.querySelector('a[download]'), '下载书签示例');
fits(preview);
if (download.dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true})))
  throw Error('预览允许真实下载');
await wait(() => preview.innerText.includes('下载预览已完成'), '模拟下载');
action('归档', preview).click();
await wait(() => preview.innerText.includes('已归档'), '仅在示例内归档');
""",
        )
        _find(browser, "AppShell")
        _exercise(
            browser,
            """
action('预览导航与窗口', preview).click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '外壳预览');
for (const name of ['书架', '笔记']) {
  const link = [...dialog.querySelectorAll('a')]
    .find(node => node.innerText.includes('示例' + name));
  link.click();
  await wait(() => dialog.innerText.includes('预览' + name), '仅预览' + name);
  window.checkGallery();
}
action('退出预览', dialog).click();
await wait(() => !dialog.open, '退出外壳预览');
""",
        )
        _find(browser, "FlowBoard")
        _exercise(
            browser,
            """
const board = await wait(() => preview.querySelector('[aria-label=示例关系]'), '关系画布');
await wait(() => board.querySelector('path[marker-end]'), '已测量连线');
const nodes = [...board.querySelectorAll('button')];
if (nodes.length !== 3 || !board.querySelector('[data-core]')) throw Error('缺少示例节点');
for (const [index, node] of nodes.entries()) {
  fits(node.querySelector('strong'));
  const a = node.getBoundingClientRect();
  for (const other of nodes.slice(index + 1)) {
    const b = other.getBoundingClientRect();
    if (a.left <= b.right && b.left <= a.right && a.top <= b.bottom && b.top <= a.bottom)
      throw Error(node.ariaLabel + ' 和 ' + other.ariaLabel + ' 没有间距');
  }
}
""",
        )
        _set_motion_preference(browser, reduced=True)
        _find(browser, "route-enter")
        _exercise(
            browser,
            """
await wait(() => preview.querySelector('.ui-gallery-stage[data-motion-route-enter]') &&
  preview.querySelector('[aria-label=试播切页入场]')?.disabled, '减少动效时静态展示预设');
if (preview.querySelector('[aria-label^=试播]:enabled')) throw Error('仍能试播');
action('全部示例').click();
await wait(() => !action('全部示例'), '退出定位模式');
""",
        )


_PLUGIN = (
    _CONTROLS
    + """
const sample = await wait(() => preview.querySelector('[aria-label=插件预览]'), '插件预览');
const local = name => action(name, sample);
const expectPage = async title => {
  await wait(() => sample.querySelector('.ui-template .ui-page-header h1')?.innerText === title,
    '插件预览进入' + title);
  await frame();
  fits(preview);
  fits(sample);
  focused(local('返回插件页'));
};
"""
)


def _plugin(browser: Browser, script: str) -> None:
    _evaluate(browser, _PLUGIN + script)


@pytest.mark.parametrize("width", [375, 1440])
def test_plugin_gallery_actions_are_local(tmp_path: Path, built_console: None, width: int) -> None:
    with _gallery(tmp_path, width) as browser:
        _find(browser, "Text")
        _exercise(
            browser,
            """
if (preview.ariaLabel !== 'Text 示例' || preview.querySelector('[aria-label=插件预览]'))
  throw Error('通用 Text 部件误选同名插件段落');
""",
        )
        _find(browser, "text")
        _plugin(browser, "if (preview.ariaLabel !== 'text 示例') throw Error('插件 text');")
        _find(browser, "incremental_updates")
        _plugin(
            browser,
            """
if (!loaded('PluginExamples') || loaded('TemplateExamples') ||
    !sample.innerText.includes('本地示例') || !sample.innerText.includes('今天读完了 2 篇短文') ||
    !sample.innerText.includes('每周目标') || sample.querySelector('a,iframe'))
  throw Error('插件预览没有独立按需挂载、缺少说明或包含真实链接');
fits(preview);
const command = sample.querySelector('[aria-label=插件命令] button');
if (command !== local('继续阅读')) throw Error('未渲染命令入口');
command.focus();
""",
        )
        _press(browser, "Enter", 13)
        _plugin(
            browser,
            """
await expectPage('阅读清单');
if (sample.querySelector('.ui-facts dd')?.innerText !== '城市花园观察手册')
  throw Error('阅读清单缺少实际事实行');
""",
        )
        _press(browser, "Tab", 9)
        _plugin(browser, "await frame(); focused(local('查看同步状态'));")
        _press(browser, "Enter", 13)
        _plugin(
            browser,
            """
await expectPage('同步状态');
const result = dropdown('模拟读取结果');
const status = () => sample.querySelector('.ui-facts dd');
if (status().innerText !== '不可用') throw Error('默认值');
select(result, 'pending');
await wait(() => status().querySelector('[role=status]') && !local('刷新示例'), '等待期间只读');
select(result, 'failed');
await wait(() => status().querySelector('[role=alert]') && local('重试'), '状态错误可重试');
local('重试').focus();
""",
        )
        _press(browser, "Enter", 13)
        _plugin(
            browser,
            """
const result = dropdown('模拟读取结果');
const status = () => sample.querySelector('.ui-facts dd').innerText;
await wait(() => result.value === 'enabled' && status() === '开启', '重试后恢复');
focused(result);
select(result, 'disabled');
await wait(() => status() === '关闭', '模拟关闭');
local('刷新示例').click();
await wait(() => status() === '开启', '仅刷新示例');
local('查看插件命令').click();
await wait(() => local('继续阅读'), '回到命令位置');
await frame();
focused(local('继续阅读'));
local('阅读设置').click();
await expectPage('阅读设置');
if (!sample.innerText.includes('最近阅读优先')) throw Error('缺少插件设置');
local('返回插件页').click();
await frame();
focused(local('阅读设置'));
if (sample.querySelector('a,iframe')) throw Error('出现真实跳转或嵌入页面');
window.checkGallery();
action('部件').click();
await wait(() => !sample.isConnected, '离开预览后卸载插件示例');
""",
        )
