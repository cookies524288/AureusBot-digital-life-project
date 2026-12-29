"""新壳全局弹窗入场动效的浏览器合同：普通弹窗、抽屉、遮罩和减少动态。"""

import json
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_model_editor_appearance import source_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

# 只测计算样式和真实运行的 CSS 动画，不读取样式表文本。
BACKDROP_TOKENS = """
const backdropTokens = dialog => {
  const reference = document.createElement('span');
  reference.style.backgroundColor = 'var(--mat-dialog-backdrop)';
  reference.style.backdropFilter = 'var(--ui-backdrop-filter)';
  dialog.append(reference);
  const style = getComputedStyle(reference);
  const tokens = {expectedBackground: style.backgroundColor, expectedFilter: style.backdropFilter};
  reference.remove();
  return tokens;
};
"""

MEASURE = (
    BACKDROP_TOKENS
    + """
const measure = (name, className, attributes = {}) => {
  const dialog = document.createElement('dialog');
  dialog.className = className;
  for (const [key, value] of Object.entries(attributes)) dialog.setAttribute(key, value);
  document.body.append(dialog);
  dialog.showModal();
  const style = getComputedStyle(dialog);
  const backdrop = getComputedStyle(dialog, '::backdrop');
  const frames = dialog.getAnimations().map(animation => animation.effect.getKeyframes());
  const token = name => style.getPropertyValue(name).trim();
  const normalize = document.createElement('span').style;
  const seconds = value => parseFloat(value) / (value.endsWith('ms') ? 1000 : 1);
  normalize.animationTimingFunction = token('--motion-ease');
  const sample = {
    name: style.animationName,
    duration: seconds(style.animationDuration),
    timing: style.animationTimingFunction,
    expectedDuration: seconds(token('--motion-dialog')),
    expectedTiming: normalize.animationTimingFunction,
    expectedFocusBlur: `blur(${token('--motion-dialog-blur')})`,
    expectedDrawerBlur: `blur(${token('--motion-drawer-blur')})`,
    expectedFocusOffset: token('--motion-dialog-offset'),
    expectedDrawerOffset: token('--motion-drawer-offset'),
    backdrop: backdrop.animationName,
    backdropDuration: seconds(backdrop.animationDuration),
    backdropFilter: backdrop.backdropFilter,
    backdropBackground: backdrop.backgroundColor,
    ...backdropTokens(dialog),
    animations: frames.length,
    firstOpacity: frames[0]?.[0]?.opacity,
    lastOpacity: frames[0]?.at(-1)?.opacity,
    firstFilter: frames[0]?.[0]?.filter,
    firstTranslate: frames[0]?.[0]?.translate,
    firstScale: frames[0]?.[0]?.scale,
  };
  dialog.close();
  dialog.remove();
  return sample;
};
"""
)

# 等入场结束后再取遮罩，验证常驻底色和模糊没有随动画一起消失。
SETTLE = (
    BACKDROP_TOKENS
    + """
const settle = async (name, className, attributes = {}) => {
  const dialog = document.createElement('dialog');
  dialog.className = className;
  for (const [key, value] of Object.entries(attributes)) dialog.setAttribute(key, value);
  document.body.append(dialog);
  dialog.showModal();
  await Promise.all(document.getAnimations()
    .filter(animation => animation.effect.getComputedTiming().iterations !== Infinity)
    .map(animation => animation.finished.catch(() => {})));
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const backdrop = getComputedStyle(dialog, '::backdrop');
  const sample = {
    name: getComputedStyle(dialog).animationName,
    backdrop: backdrop.animationName,
    filter: backdrop.backdropFilter,
    background: backdrop.backgroundColor,
    ...backdropTokens(dialog),
  };
  dialog.close();
  dialog.remove();
  return sample;
};
"""
)

FOCUS_DIALOGS = {
    "plain": "",
    "audit": "console-audit-dialog",
    "graph": "ui-dialog",
    "text": "ui-dialog",
    "people": "ui-dialog",
    "persona": "ui-dialog ui-confirm-dialog",
    "organ": "ui-dialog",
    "profile": "ui-dialog",
}


def _assert_focus(sample: dict[str, object]) -> None:
    assert sample["name"] == "ui-dialog-in"
    assert sample["duration"] == sample["expectedDuration"]
    assert sample["timing"] == sample["expectedTiming"]
    assert sample["backdrop"] == "ui-backdrop-in"
    assert sample["backdropDuration"] == sample["expectedDuration"]
    assert sample["animations"] == 1
    assert sample["firstOpacity"] == "0" and sample["lastOpacity"] == "1"
    assert sample["firstFilter"] == sample["expectedFocusBlur"]
    assert str(sample["expectedFocusOffset"]) in str(sample["firstTranslate"])


def _assert_drawer(sample: dict[str, object]) -> None:
    assert sample["name"] == "ui-drawer-in"
    assert sample["duration"] == sample["expectedDuration"]
    assert sample["timing"] == sample["expectedTiming"]
    assert sample["backdrop"] == "ui-backdrop-in"
    assert sample["backdropDuration"] == sample["expectedDuration"]
    assert sample["animations"] == 1
    assert sample["firstOpacity"] == "0" and sample["lastOpacity"] == "1"
    assert sample["firstFilter"] == sample["expectedDrawerBlur"]
    assert str(sample["expectedDrawerOffset"]) in str(sample["firstTranslate"])


def test_dialog_entrance_motion_covers_console_dialogs(tmp_path: Path) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "no-preference"}],
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览');")
        samples = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                MEASURE
                + f"""
const samples = {{
  ...Object.fromEntries(Object.entries({json.dumps(FOCUS_DIALOGS)}).map(([name, className]) =>
    [name, measure(name, className)])),
  drawer: measure('drawer', 'ui-drawer'),
  dataDrawer: measure('dataDrawer', '', {{'data-drawer': ''}}),
}};
return samples;
""",
            ),
        )
        for name in FOCUS_DIALOGS:
            _assert_focus(samples[name])
        assert float(str(samples["plain"]["firstScale"]).split()[0]) == pytest.approx(0.985)
        _assert_drawer(samples["drawer"])
        _assert_drawer(samples["dataDrawer"])

        # 已有类选择器动画的路由 CSS 优先级更高，不会被全局兜底覆盖。
        cascade = cast(
            dict[str, object],
            _evaluate(
                browser,
                MEASURE
                + """
const style = document.createElement('style');
style.textContent = '.custom-dialog[open]{animation:custom-dialog-in .2s linear}' +
  '@keyframes custom-dialog-in{from{opacity:0}to{opacity:1}}';
document.head.append(style);
const sample = measure('custom', 'custom-dialog');
style.remove();
return sample;
""",
            ),
        )
        assert cascade["name"] == "custom-dialog-in"
        assert cascade["duration"] == 0.2

        # 路由自己的 ::backdrop 背景优先级更高，统一底色只兜底。
        backdrop_cascade = _evaluate(
            browser,
            """
const style = document.createElement('style');
style.textContent = '.custom-backdrop-dialog::backdrop{background:rgb(255,0,0)}';
document.head.append(style);
const dialog = document.createElement('dialog');
dialog.className = 'custom-backdrop-dialog';
document.body.append(dialog);
dialog.showModal();
const background = getComputedStyle(dialog, '::backdrop').backgroundColor;
dialog.close();
dialog.remove();
style.remove();
return background;
""",
        )
        assert backdrop_cascade == "rgb(255, 0, 0)"

        settled = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                SETTLE
                + """
return {
  plain: await settle('plain', ''),
  organ: await settle('organ', 'ui-dialog'),
};
""",
            ),
        )
        for sample in settled.values():
            assert sample["filter"] == sample["expectedFilter"] != "none"
            assert sample["background"] == sample["expectedBackground"] != "rgba(0, 0, 0, 0)"

        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        reduced = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                MEASURE
                + """
return {
  plain: measure('plain', ''),
  drawer: measure('drawer', 'ui-drawer'),
  organ: measure('organ', 'ui-dialog'),
};
""",
            ),
        )
        for sample in reduced.values():
            assert sample["name"] == "none"
            assert sample["duration"] == 0
            assert sample["backdrop"] == "none"
            assert sample["backdropDuration"] == 0
            assert sample["animations"] == 0
            assert sample["backdropFilter"] == sample["expectedFilter"] != "none"
            assert (
                sample["backdropBackground"] == sample["expectedBackground"] != "rgba(0, 0, 0, 0)"
            )


# Reuse the source application's React instance to exercise real layout effects and events.
_MOUNT = """
await wait(() => document.querySelector('form input'), 'source ready');
const {h, createRoot, flushSync} = await import('/tests/dialog-runtime.ts');
const {Dialog, FormDialog} = await import('/src/ui/Dialog.tsx');
const {Drawer} = await import('/src/ui/Drawer.tsx');
const {ConfirmDialog} = await import('/src/ui/ConfirmDialog.tsx');
const host = document.body.appendChild(document.createElement('div'));
const trigger = document.body.appendChild(document.createElement('button'));
trigger.textContent = '启动';
trigger.focus();
const root = createRoot(host);
const render = element => flushSync(() => root.render(element));
const modal = () => host.querySelector('dialog');
const frame = () => new Promise(requestAnimationFrame);
const settled = element => Promise.allSettled(element.getAnimations().map(a => a.finished));
let requests = 0, closes = 0;
const show = (Component, open = true, props = {}) => render(h(Component, {
  title: '测试', open,
  onOpenChange(next) { requests++; show(Component, next); },
  onClose() { closes++; },
  ...props,
}, h('button', {}, '例子')));

const {applyMotionPresets} = await import('/src/ui/motion/presets.ts');
const {NoticeCard} = await import('/src/ui/NoticeCard.tsx');
const check = (ok, label) => { if (!ok) throw Error(label); };
const closeCount = () => [requests, closes].join('/');
const focused = () => trigger === document.activeElement;
const hidden = element => !element.open && !element.dataset.closing &&
  getComputedStyle(element).display === 'none' && !element.getAnimations().length;
// Sample the actual CSS timelines even when a busy browser skips an entire short exit.
const midpoint = async (element, label) => {
  const animations = element.getAnimations({subtree:true})
    .filter(animation => animation.effect.target === element);
  if (element instanceof HTMLDialogElement)
    check(animations.some(a => a.animationName === 'ui-backdrop-out'), 'backdrop exit');
  for (const animation of animations) {
    animation.pause();
    animation.currentTime = animation.effect.getComputedTiming().endTime / 2;
  }
  await frame();
  await frame();
  const alpha = Number(getComputedStyle(element).opacity);
  check(alpha > 0 && alpha < 1, label);
  return () => animations.forEach(animation => animation.play());
};
window.fixture = {h, host, render, frame, settled, modal, show, check, closeCount,
  focused, hidden, midpoint, applyMotionPresets, NoticeCard, Dialog, Drawer,
  ConfirmDialog, FormDialog};
"""

_FIXTURE = """
const {h, host, render, frame, settled, modal, show, check, closeCount,
  focused, hidden, midpoint, applyMotionPresets, NoticeCard, Dialog, Drawer,
  ConfirmDialog, FormDialog} = window.fixture;
"""


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (375, 580)])
def test_shared_form_and_pager_targets(tmp_path: Path, width: int, height: int) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        _navigate(browser, "/auth")
        _evaluate(browser, _MOUNT)
        _evaluate(
            browser,
            _FIXTURE
            + """
const {Field} = await import('/src/ui/Field.tsx');
const {Input} = await import('/src/ui/Input.tsx');
const {RegionFeedback} = await import('/src/ui/Feedback.tsx');
const {Pager} = await import('/src/ui/Pager.tsx');
await document.fonts.ready;
const stable = (...nodes) => {
  const initial = nodes.map(n => n.getBoundingClientRect());
  return async phase => {
    await frame();
    nodes.forEach((node, i) => {
      const box = node.getBoundingClientRect();
      const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
      check(node.isConnected && node.contains(hit), phase + ' unreachable ' + i);
      for (const key of ['x', 'y', 'width', 'height'])
        check(Math.abs(box[key] - initial[i][key]) < .5, phase + ' moved ' + i + ' ' + key);
    });
  };
};
let writes = 0;
const save = Promise.withResolvers();
const edit = (phase, error) => render(h(FormDialog, {
  open:true, title:'修改名称', busy:phase === 'pending', submitLabel:'保存', cancelLabel:'取消',
  onClose() {}, onSubmit() {
    writes++;
    edit('pending');
    save.promise.then(() => edit('success'));
  },
  feedback:h(RegionFeedback, {operation:'保存名称', phase,
    message:phase === 'success' ? '已保存' : phase === 'pending' ? '正在保存' : ''}),
}, h(Field, {label:'名称', error}, h(Input, {defaultValue:'草稿'})),
   h(Input, {'aria-label':'备注'}),
   phase === 'success' && h('p', {}, '保存记录'.repeat(500))));
edit('idle');
await settled(modal());
const [name, note] = modal().querySelectorAll('input');
const submit = modal().querySelector('button[type=submit]');
const body = modal().querySelector('.ui-dialog-body');
const footer = stable(...modal().querySelectorAll('.ui-dialog-actions button'));
const fields = stable(name, note);
edit('error', '请输入有效名称。'.repeat(25));
await fields('validation');
await footer('validation');
const issue = document.getElementById(name.getAttribute('aria-describedby'));
check(document.activeElement === name && issue.role === 'alert' &&
  issue.scrollHeight > issue.clientHeight, 'long field error');
issue.scrollTop = issue.scrollHeight;
check(issue.scrollTop > 0, 'field error is scrollable');
edit('idle');
await fields('corrected');
submit.focus();
submit.click();
await footer('pending');
check(submit.ariaBusy === 'true' && document.activeElement === submit, 'saving focus');
submit.click();
save.resolve();
await wait(() => modal().innerText.includes('已保存'), 'save receipt');
await footer('success');
body.scrollTop = body.scrollHeight;
check(body.scrollTop > 0 && !modal().scrollTop && writes === 1, 'isolated receipt scrolling');
await footer('scrolled');
edit('idle');
await footer('recovered');
check(!body.scrollTop && document.activeElement === submit && name.value === '草稿', 'restored');
render(null);
check(focused(), 'form returned focus');

const pages = (page, totalPages) => render(h(Dialog, {
  open:true, title:'选择页码', onOpenChange() {},
}, h(Pager, {page, totalPages, jumpLabel:'选择页码', onPageChange() {}})));
pages(9, 99);
await settled(modal());
const jump = modal().querySelector('input');
jump.focus();
const arrows = stable(...modal().querySelectorAll('button[type=button]'), jump);
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(jump, '100');
jump.dispatchEvent(new Event('input', {bubbles:true}));
await frame();
check(!jump.validity.valid, 'reject out of range page');
pages(10, 100);
await arrows('more digits');
check(document.activeElement === jump && jump.value === '100' && jump.validity.valid,
  'revalidate same focused input');
pages(9, 99);
await arrows('fewer digits');
check(!jump.validity.valid && document.activeElement === jump, 'restore upper bound');
render(null);
""",
        )


def test_picker_keeps_identity_across_catalog_updates(tmp_path: Path) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 375, 800) as browser,
    ):
        _navigate(browser, "/auth")
        _evaluate(browser, _MOUNT)
        _evaluate(
            browser,
            _FIXTURE
            + """
const {Picker} = await import('/src/ui/Picker.tsx');
const chosen = [];
const first = {label:'初版', value:'one', group:'小组'};
const second = {label:'再版', value:'two', group:'小组'};
const blocked = {label:'停用', value:'off', group:'小组', disabled:true};
const draw = (options, disabled = false) => render(h(Dialog, {
  open:true, title:'选择版本', onOpenChange:() => {throw Error('closed parent')},
}, h(Picker, {
  options, disabled, label:'选择', searchLabel:'搜索', listLabel:'版本',
  empty:'没有版本', onChoose:value => chosen.push(value),
})));
const trigger = () => host.querySelector('button[aria-haspopup=listbox]');
const search = () => host.querySelector('[role=combobox]');
const active = () => document.getElementById(search()?.getAttribute('aria-activedescendant'));
const open = async () => {
  trigger().click();
  await wait(() => search() && document.activeElement === search(), 'picker open');
};
const key = (key, isComposing = false) => search().dispatchEvent(
  new KeyboardEvent('keydown', {key,isComposing,bubbles:true,cancelable:true}));
draw([blocked, first, second]);
await open();
key('Enter', true);
check(!chosen.length && search(), 'IME confirmation is not a selection');
key('ArrowDown');
await wait(() => active()?.innerText === first.label, 'skip disabled');
draw([second, first]);
check(active()?.innerText === first.label, 'keep selection on reorder');
draw([second]);
key('Enter');
check(!chosen.length && !active(), 'removed option does not select its replacement');
draw([second], true);
check(trigger().disabled && !search(), 'close on disable');
draw([second]);
await frame();
check(!search() && trigger().ariaExpanded === 'false', 'remain closed on re-enable');
await open();
key('ArrowDown');
await wait(() => active()?.innerText === second.label, 'new choice');
key('Enter');
await wait(() => !search() && document.activeElement === trigger(), 'focus restored');
check(chosen.join() === second.value, 'confirmed exactly once');
""",
        )


@pytest.mark.parametrize(("width", "height"), [(1280, 800), (375, 580), (340, 480)])
def test_independent_notice_corner_lifecycle(tmp_path: Path, width: int, height: int) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        _navigate(browser, "/auth")
        _evaluate(browser, _MOUNT)
        setup = (
            _FIXTURE
            + """
const {ToastHost} = await import('/src/notices/ToastHost.tsx');
const {pushToast, dismissNotices, getToasts} = await import('/src/notices/toast.ts');
const cards = corner => [...document.querySelectorAll(
  '.toast-host [data-corner="' + corner + '"] .notice-card')];
const ids = corner => cards(corner).map(card =>
  card.querySelector('.notice-copy > span').textContent).join();
const close = card => card.querySelector('.notice-close');
const push = id => pushToast(id, id.startsWith('E') ? 'error' : id === 'A' ? '' : 'ok', 'test', id);
"""
        )
        _evaluate(
            browser,
            setup
            + """
render(h(ToastHost));
const clickPoint = card => {
  const box = close(card).getBoundingClientRect();
  const x = box.x + box.width/2, y = box.y + box.height/2;
  check(close(card).contains(document.elementFromPoint(x, y)), 'notice close target covered');
  return [x,y];
};
for (const id of ['A', 'E1']) push(id);
await wait(() => ids('top') === 'A' && ids('bottom') === 'E1', 'two corners');
const first = [cards('top')[0], cards('bottom')[0]];
await Promise.all(first.map(settled));
const positions = first.map(clickPoint);
const unchanged = () => first.forEach((card, i) => {
  const [x, y] = clickPoint(card);
  check(Math.abs(positions[i][0] - x) <= 0.5 && Math.abs(positions[i][1] - y) <= 0.5,
    'first slot moved');
});
const dialog = host.appendChild(document.createElement('dialog'));
const pane = dialog.appendChild(document.createElement('div'));
Object.assign(pane.style, {height:'120px', overflow:'auto'});
const input = pane.appendChild(document.createElement('input'));
pane.appendChild(document.createElement('div')).style.height = '800px';
dialog.showModal();
input.focus();
for (const id of ['E2', 'B', 'C', 'E3']) push(id);
await wait(() => ids('top') === 'A,B,C' && ids('bottom') === 'E1,E2,E3', 'two full stacks');
const all = [...cards('top'), ...cards('bottom').reverse()];
await Promise.all(all.map(settled));
pane.scrollTop = 240;
await frame();
check(pane.scrollTop > 0 && document.activeElement === input, 'receipt took focus');
unchanged();
const boxes = all.map(card => card.getBoundingClientRect());
check(boxes[0].top >= 0 && boxes[0].top < 40 && Math.abs(boxes.at(-1).bottom - innerHeight) < 40,
  'wrong vertical anchors');
boxes.forEach((box, i) => {
  check(box.left >= 0 && box.right <= innerWidth && innerWidth - box.right < 40, 'away from right');
  if (i) check(boxes[i-1].bottom <= box.top, 'overlapping notices');
  clickPoint(all[i]);
});
for (const i of [2, 3]) {
  const stack = all[i].closest('[data-corner]');
  const bounds = stack.getBoundingClientRect();
  const box = boxes[i];
  check(stack.scrollHeight <= stack.clientHeight && stack.scrollWidth <= stack.clientWidth,
    'full stack needs scrolling');
  check(box.top >= bounds.top && box.bottom <= bounds.bottom, 'innermost receipt clipped');
  const edge = i === 2 ? box.bottom - 2 : box.top + 2;
  check(all[i].contains(document.elementFromPoint(box.left + box.width/2, edge)),
    'innermost receipt edge obscured');
}
const popover = dialog.appendChild(document.createElement('div'));
popover.popover = 'manual';
Object.assign(popover.style, {position:'fixed', inset:0, width:'100vw', height:'100vh', margin:0});
popover.showPopover();
await frame();
check(popover.matches(':popover-open'), 'new popover closed unexpectedly');
all.forEach(clickPoint);
popover.hidePopover();
popover.remove();
dialog.close();
dialog.remove();
await frame();
unchanged();
push('D');
push('E4');
await wait(() => first.every(card => card.inert), 'oldest entries exiting');
const resume = await Promise.all(first.map(card => midpoint(card, 'oldest did not fade')));
check(ids('top') === 'A,B,C' && ids('bottom') === 'E1,E2,E3', 'exit still occupies its slot');
resume.forEach(play => play());
await wait(() => ids('top') === 'B,C,D' && ids('bottom') === 'E2,E3,E4', 'replace only oldest');
check(first.every(card => !card.isConnected), 'old notice retained');
dismissNotices('test', 'E2');
pushToast('new', 'error', 'test', 'E2');
await wait(() => ids('bottom') === 'E3,E4,new', 'new incident survives old dismissal');
check(ids('top') === 'B,C,D', 'error replaced an ordinary receipt');
for (let i = 5; i <= 12; ++i) push('E' + i);
await wait(() => ids('bottom') === 'E10,E11,E12', 'latest three after burst');
document.body.append(dialog);
dialog.showModal();
await frame();
clickPoint(cards('bottom')[1]);
close(cards('bottom')[1]).click();
await wait(() => ids('bottom') === 'E10,E12', 'individual dismissal');
check(dialog.matches(':modal') && getToasts().length === 5, 'dismissed unrelated content');
dialog.close();
dialog.remove();
pushToast('合成超长报错'.repeat(200), 'error');
await wait(() => cards('bottom').length === 3, 'long error');
const long = cards('bottom')[2];
await settled(long);
check(long.getBoundingClientRect().top > cards('top')[2].getBoundingClientRect().bottom,
  'long error covers upper stack');
clickPoint(long);
render(null);
check(!getToasts().length && !cards('top').length && !cards('bottom').length, 'queue disposed');
""",
        )
        _set_motion_preference(browser, reduced=True)
        _evaluate(
            browser,
            setup
            + """
render(h(ToastHost));
for (const id of ['E1', 'E2', 'E3']) push(id);
await wait(() => cards('bottom').length === 3, 'three reduced-motion receipts');
push('E4');
await wait(() => ids('bottom') === 'E2,E3,E4', 'reduced motion released oldest slot');
check(cards('bottom').every(card => !card.getAnimations().length), 'reduced-motion animation');
render(null);
""",
        )


def test_controlled_overlay_lifecycle(tmp_path: Path) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        _navigate(browser, "/auth")
        _evaluate(browser, _MOUNT)

        def exercise(script: str) -> None:
            _evaluate(browser, _FIXTURE + script)

        def escape() -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key="Escape",
                    code="Escape",
                    windowsVirtualKeyCode=27,
                )

        exercise("""
const samples = [[Dialog, 'ui-dialog-out', 1], [Drawer, 'ui-drawer-out', 2]];
for (const [component, name, count] of samples) {
  show(component);
  const dialog = modal();
  check(dialog.matches(':modal') && dialog.contains(document.activeElement), 'focus inside');
  await settled(dialog);
  show(component, false);
  check(focused() && !dialog.open && dialog.inert, 'immediate native close and focus');
  check(dialog.dataset.closing && dialog.getAnimations().some(a => a.animationName === name),
    'controlled exit started');
  const resume = await midpoint(dialog, 'painted intermediate frame');
  const dim = Number(getComputedStyle(dialog, '::backdrop').opacity);
  check(dim > 0 && dim < 1 && document.elementFromPoint(8, 8) !== dialog, 'inert fading backdrop');
  resume();
  await wait(() => hidden(dialog) && closeCount() === '0/' + count, 'one native close');
}

show(Drawer);
await settled(modal());
show(Drawer, false);
check(modal().dataset.closing, 'reversible exit');
show(Drawer);
await settled(modal());
check(modal().matches(':modal') && modal().contains(document.activeElement) &&
  !modal().dataset.closing && closeCount() === '0/3', 'reopened before queued close');
""")
        escape()
        escape()
        exercise("""
await wait(() => hidden(modal()) && focused(), 'Escape released drawer');
check(closeCount() === '1/4', 'Escape dismissed only once');
window.cancels = 0;
window.showConfirmation = pending => render(h(ConfirmDialog, {
  open: true, title: '确定', pending,
  onConfirm() { throw Error('busy confirm'); },
  onCancel() { window.cancels++; }
}));
window.showConfirmation(true);
check(modal().querySelectorAll('button:disabled').length === 2, 'busy disables both actions');
""")
        browser.command("Emulation.setTouchEmulationEnabled", enabled=True)
        for pending in (True, False):
            if pending:
                escape()
            else:
                exercise("window.showConfirmation(false);")
            browser.command(
                "Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": 8, "y": 8}]
            )
            browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            if pending:
                exercise("""
await frame();
check(!window.cancels && modal().matches(':modal'), 'busy blocked touch and Escape');
""")
            else:
                exercise("await wait(() => window.cancels === 1, 'touch backdrop');")

        exercise("""
render(null);
check(focused() && !modal(), 'immediate focus on unmount');
show(Dialog, true, {dismissible: false, actions: h('form', {method: 'dialog'})});
modal().querySelector('form').requestSubmit();
check(modal().matches(':modal'), 'busy blocks native form dismissal');
show(Dialog, true, {actions: h('form', {method: 'dialog'})});
modal().querySelector('form').requestSubmit();
await wait(() => hidden(modal()) && closeCount() === '2/5', 'native close syncs controlled state');

let disposed = 0;
const edit = open => render(h(FormDialog, {
  open, title: '编辑', busy: false, submitLabel: '提交', onClose() {}, onSubmit() {},
  onDispose(form) { disposed++; form.querySelector('input').value = ''; }
}, h('input', {type: 'password'})));
edit(true);
const secret = modal().querySelector('input');
secret.value = 'synthetic';
edit(false);
check(!secret.value && !secret.isConnected && disposed === 1 && focused(), 'immediate disposal');

applyMotionPresets({'dialog-enter': 'instant', notice: 'instant'});
show(Dialog);
show(Dialog, false);
check(hidden(modal()) && focused(), 'instant close');
let removed = 0;
const notice = leaving => render(h(NoticeCard, {
  leaving, message: '测试', onDismiss() { removed++; }
}));
notice(true);
check(removed === 1, 'instant notice dismissal');
applyMotionPresets({notice: 'slide-progress'});
notice(false);
const card = host.querySelector('.notice-card');
await settled(card);
notice(true);
await midpoint(card, 'notice exit frame');
check(card.inert, 'no interaction while leaving');
notice(false);
await settled(card);
check(!card.inert && removed === 1 && getComputedStyle(card).opacity === '1',
  'replacement survives');
notice(true);
applyMotionPresets({notice: 'instant'});
await wait(() => removed === 2, 'theme change during notice exit');

applyMotionPresets({});
show(Dialog);
await settled(modal());
show(Dialog, false);
check(modal().dataset.closing, 'exit before theme change');
applyMotionPresets({'dialog-enter': 'instant'});
await wait(() => hidden(modal()), 'theme change settled exit');
applyMotionPresets({});
show(Drawer);
await settled(modal());
show(Drawer, false);
const exit = modal().getAnimations().find(a => a.animationName === 'ui-drawer-out');
exit.pause();
""")
        _set_motion_preference(browser, reduced=True)
        exercise("""
await wait(() => hidden(modal()), 'reduced motion cancelled active exit');
show(Drawer);
check(!modal().getAnimations().length, 'reduced entrance');
show(Drawer, false);
check(hidden(modal()) && focused(), 'synchronous reduced close');
render(null);
""")
