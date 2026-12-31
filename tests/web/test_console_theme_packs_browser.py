"""用独立生产包和合成数据验证材质包的浏览器入口。"""

from collections.abc import Iterator
from pathlib import Path
from typing import cast

import pytest

from aureus.web import server
from aureus.web.console_assets import register_console_assets
from aureus.web.theme_packs import ThemePackService
from tests.web.browser_harness import Browser
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_gallery_browser import _close_gallery, _open_gallery
from tests.web.test_console_models_candidate import production_console as production_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_settings_api import GOOD
from tests.web.test_theme_pack_service import _files, _zip

pytestmark = pytest.mark.browser

_THEME_PACK_SELECT = """
const themePackSelect = () =>
  [...document.querySelectorAll('[aria-label=外观与材质] select')].find(
  field => [...field.labels].some(label => label.textContent.trim() === '控制台材质包'));
"""


def test_theme_pack_first_paint_and_management(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, production_console: Path
) -> None:
    monkeypatch.setattr(
        server,
        "register_console_assets",
        lambda app, _: register_console_assets(app, production_console),
    )
    with app_fixture(tmp_path) as (origin, fixture, _):
        assert fixture.service is not None
        config = fixture.service
        packs = ThemePackService(config.paths.themes_dir)
        files = _files("demo", entry_css=["tokens.css"], motion_presets={"route-enter": "instant"})
        files["tokens.css"] = (
            b":root { --mat-card-bg: #abc123; } "
            b"@keyframes demo-spin { to { rotate: 360deg; } } "
            b".ui-template-task { animation: demo-spin 1s linear infinite !important; }"
        )
        packs.install(_zip(files))
        config.activate_theme_pack("demo")
        upload = tmp_path / "candidate.zip"
        upload.write_bytes(
            _zip(
                _files("candidate", name="陶瓷材质", entry_css=["tokens.css"])
                | {
                    "tokens.css": b":root { --mat-card-bg: #dabc34; }",
                }
            )
        )
        with _console_browser(tmp_path / "chrome", origin, 375, 844) as browser:
            browser.command(
                "Emulation.setEmulatedMedia",
                features=[
                    {
                        "name": "prefers-reduced-motion",
                        "value": "reduce",
                    }
                ],
            )
            _navigate(browser, "/config", location="/auth")
            assert _evaluate(
                browser,
                """
const auth = await wait(() => heading('登录 Aureus')?.closest('.ui-template-task'), '登录首屏');
return [getComputedStyle(auth).backgroundColor, getComputedStyle(auth).animationName,
  document.documentElement.dataset.motionRouteEnter];
""",
            ) == ["rgb(171, 193, 35)", "none", "instant"]
            _evaluate(
                browser,
                """
await document.fonts.ready;
const submit = button('登录');
const top = submit.getBoundingClientRect().top;
const change = mode => window.dispatchEvent(new StorageEvent('storage', {
  key: 'aureus-theme', newValue: mode,
}));
const warning = () => text('已使用默认材质');
change('dark');
await wait(() => warning() && !document.querySelector('link[data-theme-pack-stylesheet]'),
  '登录页收到跨标签页深色切换');
if (Math.abs(submit.getBoundingClientRect().top - top) > 1 ||
    !submit.form.querySelector('[role=status]').innerText.includes('已使用默认材质')) {
  throw Error('材质提示挤动登录操作或未进入表单反馈区');
}
change('light');
await wait(() => !warning() &&
  document.querySelector('link[data-theme-pack-stylesheet]')?.media === 'all',
  '材质恢复后清除提示');
if (Math.abs(submit.getBoundingClientRect().top - top) > 1) throw Error('恢复材质挤动登录操作');
""",
            )
            _form(browser, GOOD)
            _evaluate(
                browser,
                _THEME_PACK_SELECT
                + "await wait(() => themePackSelect()?.value === 'demo', '当前包');",
            )
            _open_gallery(browser)
            assert (
                _evaluate(
                    browser,
                    """
const gallery = document.querySelector('.ui-gallery-group');
return getComputedStyle(gallery).backgroundColor;
""",
                )
                == "rgb(171, 193, 35)"
            )
            _close_gallery(browser)
            _evaluate(
                browser,
                """
const theme = document.querySelector('.config-toolbar [aria-label="深色主题"]');
const links = () => document.querySelector('link[data-theme-pack-stylesheet]');
theme.click(); await wait(() => text('已使用默认材质') && !links(), '深色回退');
theme.click(); await wait(() => links()?.media === 'all', '浅色恢复');
""",
            )
            document = browser.command("DOM.getDocument")["root"]
            picker = browser.command(
                "DOM.querySelector",
                nodeId=document["nodeId"],
                selector="[aria-label=外观与材质] form input[type=file]",
            )
            browser.command("DOM.setFileInputFiles", nodeId=picker["nodeId"], files=[str(upload)])
            _evaluate(
                browser,
                _THEME_PACK_SELECT
                + """
(await wait(() => button('安装材质包'), '安装按钮可操作')).click();
const select = await wait(() => {
  const field = themePackSelect();
  return field && !field.disabled &&
    [...field.options].some(option => option.value === 'candidate') && field;
}, '安装成功');
select.value = 'candidate'; select.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => themePackSelect().value === 'candidate' && !themePackSelect().disabled,
  '激活陶瓷材质');
""",
            )
            _open_gallery(browser)
            _evaluate(
                browser,
                """
await wait(() => getComputedStyle(document.querySelector('.ui-gallery-group')).backgroundColor
  === 'rgb(218, 188, 52)', '激活与画廊同步');
""",
            )
            _close_gallery(browser)
            _evaluate(
                browser,
                _THEME_PACK_SELECT
                + """
(await wait(() => document.querySelector('[aria-label="删除材质包 陶瓷材质"]:enabled'),
  '激活回读完成')).click();
const confirm = await wait(() => button('确认删除'), '确认删除');
confirm.click();
await wait(() => themePackSelect()?.value === 'builtin-warm-paper', '删除启用包恢复默认');
""",
            )


@pytest.fixture
def motion_gallery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, production_console: Path
) -> Iterator[Browser]:
    monkeypatch.setattr(
        server,
        "register_console_assets",
        lambda app, _: register_console_assets(app, production_console),
    )
    with app_fixture(tmp_path) as (origin, fixture, _):
        assert fixture.service is not None
        quiet = {
            "route-enter": "instant",
            "nav-expand": "instant",
            "press": "none",
            "card-hover": "none",
            "tab-switch": "instant",
            "control-feedback": "instant",
            "dialog-enter": "instant",
            "item-enter": "instant",
        }
        packs = ThemePackService(fixture.service.paths.themes_dir)
        packs.install(_zip(_files("quiet", motion_presets=quiet)))
        with _console_browser(tmp_path / "chrome", origin, 1280, 900) as browser:
            _set_motion_preference(browser, reduced=False)
            _navigate(browser, "/config", location="/auth")
            _form(browser, GOOD)
            _evaluate(
                browser,
                _THEME_PACK_SELECT
                + """
await wait(() => themePackSelect()?.value === 'builtin-warm-paper', '默认材质包');
""",
            )
            _open_gallery(browser)
            _evaluate(browser, _GALLERY + "await settleEntrance();")
            yield browser


_GALLERY = """
const gallery = document.querySelector('.ui-gallery');
const group = label => [...gallery.querySelectorAll('h3')].find(h => h.textContent === label)
  .closest('.ui-gallery-group');
const sample = (label, selector) => group(label).querySelector(selector);
const frame = () => new Promise(requestAnimationFrame);
const check = (ok, label) => { if (!ok) throw Error(label); };
const select = (field, value) => {
  field.value = value;
  field.dispatchEvent(new Event('change', {bubbles:true}));
};
const effects = node => node.getAnimations({subtree:true});
// 懒加载和切换类别会让面板内的可见内容逐项入场，不属于样本自己的试播。
const panelEntrance = a => a.effect.getKeyframes()[0]?.filter === 'blur(8px)';
const settleEntrance = () =>
  Promise.all(effects(gallery).filter(panelEntrance).map(a => a.finished));
const faceStyle = button => getComputedStyle(button.querySelector(':scope > [data-button-face]'));
const thumb = () => sample('表单输入', '.ui-switch-track');
const toggle = () => sample('表单输入', '[role=switch]');
const translation = () => new DOMMatrix(getComputedStyle(thumb(), '::after').transform).m41;
const thumbTravel = 14;
"""


def test_preset_previews_play_stop_and_settle(motion_gallery: Browser) -> None:
    """Compare live animation objects with the actual preset choices, including nested samples."""
    _evaluate(
        motion_gallery,
        _GALLERY
        + """
button('动效').click();
await wait(() => gallery.querySelector('.ui-gallery-stage'), 'Motion samples');
const stages = [...gallery.querySelectorAll('.ui-gallery-stage')];
check(stages.length === 14, 'Every slot has a sample');
for (const stage of stages) check(effects(stage).every(panelEntrance), '切换类别时不应自动试播');
await settleEntrance();
for (const stage of stages) {
  const card = stage.closest('.ui-gallery-group');
  const options = card.querySelector('select');
  const name = card.querySelector('h3').textContent;
  const play = card.querySelector('[aria-label^=试播]');
  const off = value => ['none','instant'].includes(value);
  const stopButton = card.querySelector('[aria-label=停止]');
  check(stopButton.disabled && [...options.options].every(item => /[一-龥]/.test(item.textContent)),
    name + ' 未试播时应禁用停止，所有预设应显示中文名称');
  check(!off(options.value) && [...options.options].some(item => off(item.value)),
    name + ' 默认启用，且提供关闭选项');
  check(!effects(stage).length, name + ' started without a request');
  for (const option of options.options) {
    if (!option.selected) select(options, option.value);
    await frame();
    // 切到扁平按钮时先收起静态底影，不能将换肤过渡计作按压试播。
    const rest = effects(stage).filter(a => a.transitionProperty === 'box-shadow');
    await Promise.all(rest.map(a => a.finished));
    check(option.selected && !effects(stage).length, name + ' 切换预设不应自动试播');
    const position = play.offsetLeft;
    play.click();
    const stop = await wait(() => button('停止'), name + ' started');
    check(stop === stopButton && position === play.offsetLeft, name + ' 试播后操作区移位');
    await frame(); await frame(); await frame();
    const running = effects(stage);
    check(Boolean(running.length) === !off(option.value),
      name + ' ' + options.value + ' live effects');
    stop.click();
    await wait(() => !button('停止'), name + ' stopped');
    check(document.activeElement === play && stopButton.disabled, name + ' 停止后焦点未回到试播');
    check(!effects(stage).length && running.every(a => a.playState !== 'running'),
      name + ' cleanup');
  }
}
const card = group('控件反馈');
select(card.querySelector('select'), 'responsive');
await frame();
card.querySelector('[aria-label^=试播]').click();
await wait(() => effects(card.querySelector('.ui-gallery-stage')).length, 'Active playback');
""",
    )
    _set_motion_preference(motion_gallery, reduced=True)
    _evaluate(
        motion_gallery,
        _GALLERY
        + """
await wait(() => !button('停止') && !gallery.querySelector('[aria-label^=试播]:enabled'),
  'Reduced motion stops playback');
for (const stage of gallery.querySelectorAll('.ui-gallery-stage')) {
  check(!effects(stage).length && stage.checkVisibility(), 'Visible still sample');
}
""",
    )


def test_switch_pack_and_motion_preference_mid_effect(motion_gallery: Browser) -> None:
    """Freeze an actual intermediate frame before requesting a pack or OS preference change."""
    browser = motion_gallery
    _evaluate(
        browser,
        _THEME_PACK_SELECT
        + _GALLERY
        + """
toggle().focus();
toggle().click();
const movement = effects(thumb()).find(a => a.transitionProperty === 'transform');
check(movement, 'Thumb transition: ' + effects(thumb()).map(a => a.transitionProperty));
movement.pause();
movement.currentTime = movement.effect.getTiming().duration / 2;
check(translation() > 0 && translation() < thumbTravel, 'Switch intermediate position');
const details = sample('状态与数据', 'details');
const collapsed = details.offsetHeight;
const region = () => getComputedStyle(details, '::details-content');
details.querySelector('summary').click();
await wait(() => region().overflow === 'clip' && details.offsetHeight > collapsed,
  'Disclosure opening ' + region().transition);
button('打开弹窗').click();
const dialog = await wait(() => gallery.querySelector('dialog[open]'), 'Open dialog');
dialog.querySelector('.ui-dialog-actions button').click();
await wait(() => dialog.dataset.closing === 'true', 'Closing dialog');
for (const effect of effects(dialog)) effect.pause();
// 保持示例和暂停中的动画挂载，通过后台设置的 change 模拟材质包在播放中生效。
select(themePackSelect(), 'quiet');
await wait(() => document.documentElement.dataset.motionControlFeedback === 'instant', 'Quiet');
await wait(() => !dialog.open, 'Closing settles on instant');
check(!gallery.querySelector('dialog[open]') && !effects(details).length &&
  !effects(thumb()).length && movement.playState === 'idle', 'No interrupted effects');
check(details.open && region().overflow === 'visible' && details.offsetHeight > collapsed &&
  !toggle().checked && translation() === 0, 'Visible final states');
details.querySelector('summary').click();
toggle().click();
check(translation() === thumbTravel && !effects(thumb()).length &&
  details.offsetHeight === collapsed, 'Instant reversal');
await wait(() => !themePackSelect().disabled, 'Pack selector available');
select(themePackSelect(), 'builtin-warm-paper');
await wait(() => document.documentElement.dataset.motionControlFeedback === 'responsive', 'Reset');
check(!effects(details).length && !effects(thumb()).length, 'No replay on restore');
toggle().focus();
toggle().click();
const interrupted = effects(thumb()).find(a => a.transitionProperty === 'transform');
interrupted.pause();
interrupted.currentTime = interrupted.effect.getTiming().duration / 2;
check(translation() > 0 && translation() < thumbTravel, 'Restored switch transition');
""",
    )
    _set_motion_preference(browser, reduced=True)
    _evaluate(
        browser,
        _GALLERY
        + """
await wait(() => translation() === 0 && !effects(thumb()).length, 'Reduced settles motion');
check(document.activeElement === toggle() && !toggle().checked, 'No focus loss');
toggle().click();
check(translation() === thumbTravel && !effects(thumb()).length, 'Reduced feedback');
""",
    )


def test_mouse_keyboard_and_touch_feedback(motion_gallery: Browser) -> None:
    browser = motion_gallery

    def point(selector: str) -> dict[str, float]:
        return cast(
            dict[str, float],
            _evaluate(
                browser,
                _GALLERY
                + f"const target = {selector};"
                + """
target.scrollIntoView({block:'center', behavior:'instant'});
await frame();
const rect = target.getBoundingClientRect();
return {x:rect.left + rect.width / 2, y:rect.top + rect.height / 2};
""",
            ),
        )

    for title, selector in [("容器与面板", ".ui-panel"), ("操作按钮", "button:disabled")]:
        target = f"sample('{title}', '{selector}')"
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point(target))
        _evaluate(
            browser,
            _GALLERY
            + f"const target = {target};"
            + """
await wait(() => target.matches(':hover'), 'Pointer over target');
check(getComputedStyle(target).transform === 'none' &&
  (!target.disabled || faceStyle(target).transform === 'none') &&
  getComputedStyle(target).translate === 'none' && !effects(target).length,
  'Static panel and disabled control stay still');
""",
        )
    coords = point("sample('操作按钮', 'button')")
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", **coords)
    _evaluate(
        browser,
        _GALLERY
        + """
const action = sample('操作按钮', 'button');
await wait(() => action.matches(':hover') && !effects(action).length, 'Hover');
check(new DOMMatrix(faceStyle(action).transform).m42 === -1, 'Button lift');
check(getComputedStyle(group('操作按钮')).translate === '0px -2px', 'Interactive card');
""",
    )
    browser.command("Input.dispatchMouseEvent", type="mousePressed", button="left", **coords)
    _evaluate(
        browser,
        _GALLERY
        + """
const action = sample('操作按钮', 'button');
await wait(() => action.matches(':active') && !effects(action).length, 'Press');
check(new DOMMatrix(faceStyle(action).transform).m42 === 1, 'Press depth');
""",
    )
    browser.command("Input.dispatchMouseEvent", type="mouseReleased", button="left", **coords)
    _evaluate(
        browser,
        _GALLERY
        + """
const action = sample('操作按钮', 'button');
await wait(() => !action.matches(':active') && !effects(action).length, 'Release');
check(new DOMMatrix(faceStyle(action).transform).m42 === -1, 'Release to hover');
""",
    )
    browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)
    _evaluate(
        browser,
        _GALLERY
        + """
const action = sample('操作按钮', 'button');
await wait(() => !action.matches(':hover') && !effects(action).length &&
  !effects(group('操作按钮')).length, 'Pointer out');
check(getComputedStyle(action).transform === 'none' && faceStyle(action).transform === 'none' &&
  getComputedStyle(group('操作按钮')).translate === 'none', 'Controls returned to rest');
""",
    )
    for event in ["keyDown", "keyUp"]:
        browser.command(
            "Input.dispatchKeyEvent", type=event, key="Tab", code="Tab", windowsVirtualKeyCode=9
        )
    _evaluate(
        browser,
        _GALLERY
        + """
const next = sample('操作按钮', 'button:nth-child(2)');
check(next === document.activeElement && next.matches(':focus-visible') &&
  getComputedStyle(next).outlineStyle !== 'none', 'Immediate keyboard focus');
""",
    )
    browser.command(
        "Emulation.setDeviceMetricsOverride",
        width=375,
        height=844,
        deviceScaleFactor=1,
        mobile=True,
    )
    browser.command("Emulation.setTouchEmulationEnabled", enabled=True)
    browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point("thumb()")])
    browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
    _evaluate(
        browser,
        _GALLERY
        + """
await wait(() => !toggle().checked && !effects(thumb()).length, 'Tap switch');
check(!matchMedia('(hover:hover)').matches && translation() === 0 &&
  getComputedStyle(group('表单输入')).translate === 'none', 'No sticky touch hover');
""",
    )


@pytest.mark.parametrize("mode", ["default", "instant", "reduced"])
def test_control_state_matrix(motion_gallery: Browser, mode: str) -> None:
    """Separate motion from immediate signals that must not wait for an effect."""
    browser = motion_gallery
    if mode == "instant":
        _close_gallery(browser)
        _evaluate(
            browser,
            _THEME_PACK_SELECT
            + _GALLERY
            + """
select(themePackSelect(), 'quiet');
await wait(() => document.documentElement.dataset.motionControlFeedback === 'instant', 'Quiet');
""",
        )
        _open_gallery(browser)
    elif mode == "reduced":
        _set_motion_preference(browser, reduced=True)

    _evaluate(
        browser,
        _GALLERY
        + f"const active = {str(mode == 'default').lower()};"
        + """
// Discrete React events commit in a microtask. Read the real CSS timelines before a busy
// renderer can skip over a short effect, then check the rendered controls on the next frame.
const observed = (node, property) => {
  const moving = effects(node).filter(effect =>
    effect instanceof CSSTransition && effect.transitionProperty === property);
  check(moving.length === Number(active), node.className + ' transition ' + property);
  return moving[0];
};
const input = (node, value) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(node, value);
  node.dispatchEvent(new Event('input', {bubbles:true}));
};
const name = sample('表单输入', '.ui-input');
const error = getComputedStyle(name).borderColor;
name.focus();
input(name, '测试');
await frame();
check(!name.ariaInvalid && getComputedStyle(name).borderColor !== error, 'Validation recovery');
input(name, '');
await frame();
check(name.ariaInvalid === 'true' && getComputedStyle(name).borderColor === error &&
  document.getElementById(name.getAttribute('aria-describedby')).checkVisibility(), 'Error');
const search = sample('筛选与选择', 'input[type=search]');
const icon = sample('筛选与选择', '.ui-search-icon');
const clear = [...group('筛选与选择').querySelectorAll('button')]
  .find(b => b.ariaLabel === '清除筛选');
const backup = () => sample('筛选与选择', '[aria-label="备用主机"]');
search.focus();
const emptyColor = getComputedStyle(icon).color;
input(search, '本地');
await Promise.resolve();
const forward = observed(icon, 'color');
await frame();
check(!backup() && !clear.disabled && document.activeElement === search, 'Filter and focus');
if (active) await forward.finished;
check(getComputedStyle(icon).color !== emptyColor, 'Filtered icon color');
clear.click();
await Promise.resolve();
const reverse = observed(icon, 'color');
await frame();
check(!search.value && backup() && clear.disabled, 'Clear and disable');
if (active) await reverse.finished;
check(getComputedStyle(icon).color === emptyColor, 'Restored icon color');
const connected = sample('筛选与选择', 'input[type=checkbox]');
connected.click();
await frame();
check(connected.checked && !backup() && !clear.disabled, 'Linked filter');
connected.click();
await frame();
check(!connected.checked && backup() && clear.disabled, 'Restore linked controls');
backup().click();
await Promise.resolve();
observed(backup(), 'background-color');
await frame();
check(backup().ariaPressed === 'true', 'Row selection');
const region = sample('回执与重试', '.ui-feedback-text');
sample('回执与重试', '[aria-label="重新读取"]').click();
await Promise.resolve();
observed(region, 'color');
await frame();
check(region.textContent === '列表已更新' && region.role === 'status', 'Live region retained');
const receipt = sample('回执与重试', '[aria-label="保存示例"]');
const phase = sample('回执与重试', 'select');
receipt.focus();
const width = receipt.offsetWidth;
for (const [state, label] of [['pending','处理中'], ['error','重试保存'], ['success','已保存']]) {
  select(phase, state);
  await frame();
  if (state === 'pending') {
    receipt.click();
    await frame();
    check(receipt.ariaBusy === 'true' && receipt.ariaDisabled === 'true' &&
      getComputedStyle(receipt).transform === 'none', 'Pending lock');
  }
  check(!receipt.innerText.trim() && receipt.ariaLabel === '保存示例' &&
    receipt.querySelector('svg') &&
    receipt.dataset.tooltip === label && receipt.ariaDescription === label &&
    receipt.offsetWidth === width && document.activeElement === receipt, 'Stable receipt ' + state);
}
const progress = sample('状态与数据', 'progress');
const meter = sample('状态与数据', '[role=meter]');
const old = sample('状态与数据', 'li');
sample('状态与数据', '.ui-pager button:last-child').click();
await Promise.resolve();
observed(meter, 'transform');
const inserted = sample('状态与数据', 'li');
check(effects(inserted).filter(a => a.id === 'ui-insert').every(a =>
  a.effect.getKeyframes().every(frame => !frame.translate && !frame.scale && !frame.transform)),
  'List updates preserve hit targets');
check(!old.isConnected && effects(inserted).some(a => a.id === 'ui-insert') === active,
  'Only the new activity animates');
await frame();
check(progress.value === 2 && !effects(progress).length && meter.ariaValueNow === '60',
  'Native progress exposes the value immediately');
const tabs = sample('导航与页头', '.ui-tabs');
const [first, second] = tabs.querySelectorAll('[role=tab]');
first.focus();
second.click();
await Promise.resolve();
const panel = document.getElementById(second.getAttribute('aria-controls'));
check(effects(panel).length === Number(active), 'Single panel entrance');
observed(tabs.querySelector('.ui-tab-indicator'), 'transform');
await frame();
check(second.ariaSelected === 'true' && panel.checkVisibility(), 'Single selected panel');
first.click();
await frame();
check(first.ariaSelected === 'true' && panel.hidden && !effects(panel).length, 'Reversal');
const restored = document.getElementById(first.getAttribute('aria-controls'));
await wait(() => !effects(restored).length, 'Panel settled');
first.click();
await frame();
check(!effects(restored).length && restored.checkVisibility(), 'Re-select without replay');
""",
    )


def test_quiet_pack_interrupts_route_and_navigation(motion_gallery: Browser) -> None:
    """Complete a pending theme selection while the next page is still entering."""
    _close_gallery(motion_gallery)
    _evaluate(
        motion_gallery,
        _THEME_PACK_SELECT
        + _GALLERY
        + """
const send = window.fetch.bind(window);
let resume;
window.fetch = async (input, options) => {
  if (new URL(input, location.href).pathname === '/api/theme-packs/active' &&
      options?.method === 'PUT') await new Promise(resolve => { resume = resolve; });
  return send(input, options);
};
select(themePackSelect(), 'quiet');
await wait(() => resume, 'Quiet pack pending');
const route = document.querySelector('.console-route');
link('/overview').click();
const entering = await wait(() => location.pathname === '/overview' && !route.inert &&
  !route.hasAttribute('data-route-waiting') && effects(route).find(a =>
    a.effect.target.matches('h1') && a.effect.getKeyframes()[0]?.filter?.includes('blur(')
  ), '切页时标题开始对焦，正文可以交互');
const active = effects(route).filter(a =>
  !(a instanceof CSSAnimation || a instanceof CSSTransition));
for (const animation of active) animation.pause();
entering.currentTime = entering.effect.getTiming().duration / 2;
const opacity = Number(getComputedStyle(entering.effect.target).opacity);
check(opacity > 0 && opacity < 1, 'Focal entrance has an intermediate frame');
window.pendingTheme = { active, entering, resume, route, check, effects };
""",
    )
    motion_gallery.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    _evaluate(
        motion_gallery,
        """
const { active, entering, resume, route, check, effects } = window.pendingTheme;
const nav = document.querySelector('.console-nav');
const backdrop = document.querySelector('.shell-backdrop');
await wait(() => effects(nav).some(a => a.transitionProperty === 'width') &&
  effects(backdrop).length, 'Navigation expanding');
const transitions = [...effects(nav), ...effects(backdrop)];
for (const transition of transitions) transition.pause();
resume();
await wait(() => document.documentElement.dataset.motionRouteEnter === 'instant', 'Quiet pack');
check(!route.inert && !route.hasAttribute('data-route-waiting') &&
  !document.querySelector('.console-route-skeleton') && heading('总览') &&
  active.every(a => a.playState === 'idle') &&
  getComputedStyle(entering.effect.target).opacity === '1', 'No hidden or inert page after switch');
check(!effects(nav).length && !effects(backdrop).length &&
  transitions.every(a => a.playState === 'idle') &&
  getComputedStyle(backdrop).opacity === '1' &&
  getComputedStyle(backdrop).backdropFilter === 'blur(4px)', 'No residual navigation movement');
""",
    )
