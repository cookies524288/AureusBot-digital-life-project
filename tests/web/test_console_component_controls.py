"""Exercise the real controls, not a duplicate component fixture."""

from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_gallery_browser import _open_gallery
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

_CONTROLS = """
const search = () => document.querySelector('input[aria-label="筛选主机"]:enabled');
const sample = () => search()?.closest('.ui-gallery-group');
const row = name => sample()?.querySelector('button[aria-label="' + name + '"]');
const action = name => [...sample().querySelectorAll('button')]
  .find(node => (node.ariaLabel || node.innerText.trim()) === name);
const dialog = () => sample()?.querySelector('dialog[open]');
const box = name => [...sample().querySelectorAll('label')]
  .find(label => label.textContent === name)?.querySelector('input[type=checkbox]');
const check = (ok, message) => { if (!ok) throw Error(message); };
const tip = () => document.getElementById(action('连接说明').getAttribute('aria-describedby'));
const visible = () => tip().matches(':popover-open') && tip().textContent.includes('当前未连接');
const hidden = () => !tip().matches(':popover-open') && !tip().textContent.includes('当前未连接');
const range = document.querySelector('.ui-gallery input[aria-label=已读章节]');
const progress = document.querySelector('.ui-gallery progress[aria-label=章节进度]');
"""


@pytest.mark.parametrize("width", [375, 1280])
def test_gallery_controls(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, _fixture, _sessions),
        httpx.Client(base_url=origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )

        def key(name: str, code: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=name,
                    code=name,
                    windowsVirtualKeyCode=code,
                )

        def exercise(script: str) -> None:
            _evaluate(browser, _CONTROLS + script)

        _navigate(browser, "/config")
        _open_gallery(browser)
        exercise("""
check(range.valueAsNumber === progress.value && progress.hasAttribute('data-segmented'),
  '滑块和分段进度同步');
range.focus();
""")
        key("ArrowRight", 39)
        exercise("""
const meter = document.querySelector('.ui-gallery [aria-label=剩余阅读比例]');
const option = name => [...document.querySelectorAll('.ui-gallery label')]
  .find(label => label.innerText === name).querySelector('input');
await wait(() => range.valueAsNumber === 8 && progress.value === 8 &&
  meter.ariaValueNow === '33', '方向键更新示例阅读进度');
option('分段显示').click();
option('锁定滑块').click();
await wait(() => range.disabled && !progress.hasAttribute('data-segmented'), '局部显示选项');
const input = await wait(() => search()?.getClientRects().length && !search().closest('[inert]')
  && search(), '主机筛选可用');
check(action('清除筛选').disabled, '没有条件时禁止清除');
check(sample().scrollWidth <= sample().clientWidth + 1, '窄屏筛选和行操作不溢出');
const name = document.querySelector('input[placeholder="例如暖纸"]');
const form = name.closest('.ui-gallery-group');
const material = field => {
  const style = getComputedStyle(field);
  return [style.border, style.background, style.boxShadow, style.outlineStyle].join('|');
};
check(name.ariaInvalid === 'true', '空名称展示校验错误');
for (const field of [name, form.querySelector('textarea'), form.querySelector('select'), input]) {
  const resting = material(field);
  field.focus();
  await Promise.all(field.getAnimations().map(animation => animation.finished));
  check(document.activeElement === field && material(field) === resting &&
    getComputedStyle(field).outlineStyle === 'none', field.type + ' 聚焦不改变边框、底色或阴影');
}
""")
        browser.command("Input.insertText", text="本地")
        exercise("""
await wait(() => row('本地主机') && !row('备用主机'), '输入后筛选列表');
check(document.activeElement === search(), '过滤后保留搜索焦点');
""")
        browser.command(
            "Emulation.setEmulatedMedia", features=[{"name": "forced-colors", "value": "active"}]
        )
        exercise("""
await wait(() => getComputedStyle(search()).outlineStyle === 'solid', '强制颜色模式保留焦点轮廓');
""")
        browser.command("Emulation.setEmulatedMedia", features=[])
        key("Tab", 9)
        exercise("""
check(document.activeElement === box('仅显示已连接'), '搜索后 Tab 到复选框');
box('仅显示已连接').click();
await wait(() => box('仅显示已连接').checked, '复选框更新');
action('清除筛选').click();
await wait(() => row('备用主机') && !search().value && !box('仅显示已连接').checked, '重置条件');
row('备用主机').click();
await wait(() => row('备用主机').ariaPressed === 'true', '选择备用主机');
const inspect = row('查看本地主机');
check(!row('本地主机').contains(inspect), '行内操作是独立按钮');
inspect.focus();
inspect.click();
await wait(() => dialog()?.contains(document.activeElement), '焦点进入确认框');
check(row('备用主机').ariaPressed === 'true', '查看不改变选中项');
box('模拟处理中').click();
await wait(() => dialog()?.ariaBusy === 'true', '锁定确认框');
check(dialog().querySelectorAll('button:disabled').length === 2, '禁用确认和取消');
""")
        key("Escape", 27)
        exercise("""
await new Promise(requestAnimationFrame);
check(dialog()?.ariaBusy === 'true', '处理中 Escape 不关闭');
box('模拟处理中').click();
await wait(() => dialog()?.ariaBusy === 'false', '解除锁定');
""")
        key("Escape", 27)
        exercise("""
await wait(() => !dialog() && document.activeElement === row('查看本地主机'), '关闭后返回行操作');
const edit = action('编辑示例');
edit.focus();
edit.click();
await wait(() => dialog()?.querySelector('input[name=name]') === document.activeElement,
  '首字段焦点');
""")
        key("Escape", 27)
        exercise("""
await wait(() => !dialog() && document.activeElement === action('编辑示例'),
  '取消编辑后返回触发按钮');
action('编辑示例').click();
const field = await wait(() => dialog()?.querySelector('input[name=name]'), '编辑字段');
field.value = '合成主机';
dialog().querySelector('[type=submit]').click();
await wait(() => !dialog() && row('合成主机'), '表单提交同步演示数据');
const summary = [...document.querySelectorAll('summary')]
  .find(el => el.innerText === '已同步 6 个文件');
const details = summary.parentElement;
summary.click();
await wait(() => details.open && details.querySelector('dd').innerText === '4', '展开摘要和明细');
// Chromium 不会把 ::details-content 的高度过渡列进父节点的 getAnimations()。
// 内容结束裁切后，排在摘要后面的提示入口才不会继续下移。
await wait(() => getComputedStyle(details, '::details-content').overflow === 'visible',
  '摘要展开完成');
const trigger = action('连接说明');
trigger.scrollIntoView({ block: 'center', behavior: 'instant' });
// 正文滚动后，ScrollEdge 的同步轨道会在下一帧派发滚动事件并关闭已打开的提示。
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
check(hidden() && tip().role === 'tooltip', '关联提示，按需读取状态');
action('编辑示例').focus({preventScroll: true});
""")
        key("Tab", 9)
        exercise("""
check(document.activeElement === action('连接说明'), '键盘聚焦提示入口');
check(getComputedStyle(document.activeElement).outlineStyle === 'none', '文字提示没有焦点框');
await wait(visible, '键盘打开提示');
const rect = tip().getBoundingClientRect();
check(rect.left >= -1 && rect.right <= innerWidth + 1, '提示左右不越界');
""")
        key("Escape", 27)
        exercise("""
await wait(hidden, '退出提示且卸载实时状态');
check(document.activeElement === action('连接说明'), '键盘退出后保留焦点');
document.activeElement.blur();
""")
        if width == 375:
            browser.command("Emulation.setTouchEmulationEnabled", enabled=True)
        point = cast(
            dict[str, float],
            _evaluate(
                browser,
                _CONTROLS
                + """
const trigger = action('连接说明');
const frame = trigger.closest('[data-surface-frame=card]');
await new Promise(requestAnimationFrame);
await wait(() => !frame.getAnimations().length && !sample().getAnimations().length,
  '提示所在卡片位置稳定');
const { left, top, width, height } = trigger.getBoundingClientRect();
const x = left + width / 2, y = top + height / 2;
check(trigger.contains(document.elementFromPoint(x, y)), '触摸或悬停位置命中提示入口');
return {x, y};
""",
            ),
        )
        if width == 375:
            browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
            browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            exercise("await wait(visible, '触摸打开提示');")
            browser.command(
                "Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": 2, "y": 2}]
            )
            browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            exercise("await wait(hidden, '触摸外部关闭提示');")
        else:
            exercise("""
let entered;
action('连接说明').addEventListener('pointerenter', event => { entered = event.timeStamp; });
tip().addEventListener('beforetoggle', event => {
  performance.measure('help-delay', {start: entered, end: event.timeStamp});
}, {once: true});
""")
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
            exercise("await sleep(150);")
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
            for event in ("mousePressed", "mouseReleased"):
                browser.command(
                    "Input.dispatchMouseEvent", type=event, **point, button="left", clickCount=1
                )
            exercise("""
check(hidden(), '鼠标点击不能提前显示提示');
await wait(visible, '悬停打开提示');
const delay = performance.getEntriesByName('help-delay')[0].duration;
check(delay >= 599 && delay < 1200, '重新进入后应连续悬停 0.6 秒，实测 ' + delay + ' ms');
const style = getComputedStyle(action('连接说明'));
check(style.textDecorationLine === 'none' && style.backgroundColor === 'rgba(0, 0, 0, 0)' &&
  style.borderWidth === '0px' && style.outlineStyle === 'none' && style.boxShadow === 'none',
  '悬停文字无下划线、底色、边框或阴影');
""")
            browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
            exercise("await wait(hidden, '移出关闭提示');")

        _set_motion_preference(browser, reduced=False)
        exercise("""
check(!document.querySelector('.ui-gallery-icons, .ui-gallery-stage'), '首次打开不挂载隐藏样本');
const icons = button('图标');
icons.focus();
icons.click();
await wait(() => document.querySelector('.ui-gallery-icons code'), '打开图标样本');
check(!document.querySelector('.ui-gallery-stage'), '尚未加载动效');
""")
        key("ArrowRight", 39)
        exercise("""
await wait(() => document.activeElement === button('动效'), '键盘转到动效');
check(!document.querySelector('.ui-gallery-icons'), '离开图标即卸载');
const stage = document.querySelector('.ui-gallery-stage[data-motion-route-enter]');
const preset = stage.closest('.ui-gallery-group').querySelector('select');
preset.value = 'fade';
preset.dispatchEvent(new Event('change', {bubbles: true}));
await wait(() => stage.dataset.motionRouteEnter === 'fade', '选择动效预设');
document.querySelector('[aria-label="试播切页入场"]').click();
await wait(() => button('停止'), '试播');
button('图标').click();
await wait(() => !document.querySelector('.ui-gallery-stage'), '离开动效即卸载');
button('动效').click();
await wait(() => document.querySelector('.ui-gallery-stage[data-motion-route-enter=fade]'),
  '返回后保留预设');
check(!button('停止'), '返回时不自动试播');
""")
        _set_motion_preference(browser, reduced=True)
        exercise("""
await wait(() => document.querySelector('[aria-label="试播切页入场"]').disabled,
  '减少动态禁用试播');
check(!document.querySelector('button[aria-label^="试播"]:enabled'), '所有试播按钮均禁用');
""")
