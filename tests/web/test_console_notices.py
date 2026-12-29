"""Verify fixed notification corners, interaction and dismissal against a synthetic shell."""

from pathlib import Path
from typing import cast

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_live_recovery import candidate as candidate
from tests.web.test_console_models_candidate import CONTROLS, models_service
from tests.web.test_console_models_candidate import models_bundle as models_bundle
from tests.web.test_console_models_candidate import production_console as production_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

_HARNESS = """
const check = (value, label) => { if (!value) throw Error(label); };
const host = () => document.querySelector('.toast-host');
const cards = () => [...host().querySelectorAll('.notice-card')];
const nav = name => document.querySelector('nav button[aria-label="' + name + '"]');
const emit = section => window.socket.dispatchEvent(new MessageEvent('message', {
  data: JSON.stringify({type:'event', topic:'console', data:{section}})
}));
const compose = () => document.querySelector('[data-motion-composer]');
const draft = () => compose().querySelector('textarea');
const close = node => node.querySelector('button[aria-label="关闭提示"]');
const center = node => {
  const box = node.getBoundingClientRect();
  return {x:box.left + box.width/2, y:box.top + box.height/2};
};
const reachable = node => {
  const {x,y} = center(node);
  check(node.contains(document.elementFromPoint(x, y)), '关闭提示被遮挡 ' + node.textContent);
};
const verify = () => {
  const boxes = cards().map(card => card.getBoundingClientRect());
  check(Math.abs(innerHeight - boxes[0].bottom) < 40, '报错未固定在底部');
  for (const [i, box] of boxes.entries()) {
    check(box.left >= 0 && box.right <= innerWidth && innerWidth - box.right < 40, '报错未靠右');
    check(box.top >= innerHeight / 2 && box.bottom <= innerHeight, '超出下半屏');
    if (i) check(box.bottom <= boxes[i - 1].top, '报错重叠或顺序不符');
    reachable(close(cards()[i]));
  }
  check(cards().length <= 3, '同时显示过多通知');
  check(!host().closest('[aria-live]') && !host().querySelector('[aria-live]'), '重复宣告');
  check(cards().every(node => node.role === 'alert'), '错误未宣告');
  check(!document.querySelector('dialog:modal'), '主动弹窗');
};
"""

_DESKTOP = """
window.__AUREUS_DESKTOP__ = true;
window.chrome.webview = {postMessage(){}, addEventListener(){}, removeEventListener(){}};
"""


@pytest.mark.parametrize("width", [375, 1280])
def test_shell_queue_focus_dismissal_and_session_reset(tmp_path: Path, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, _fixture, _sessions),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        if width > 500:
            browser.command("Page.addScriptToEvaluateOnNewDocument", source=_DESKTOP)
        else:
            browser.command("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=1)

        def exercise(script: str) -> object:
            return _evaluate(browser, _HARNESS + script)

        _navigate(browser, "/chat")
        exercise("""
await wait(() => document.querySelector('form input[name=password]'), '登录');
window.WebSocket = class extends WebSocket {
  constructor(url) { super(url); window.socket = this; }
};
const original = window.fetch.bind(window);
const fail = detail => Response.json({detail}, {status:500});
window.fetch = async (path, options) => {
  if (path === '/api/terminal/open') return fail('合成终端失败');
  if (path === '/api/restart') return fail('合成重启失败');
  if (path === '/api/shutdown') return fail('合成关机失败');
  if (path === '/api/logout' && !window.allowLogout) return fail('合成退出失败');
  if (path === '/api/theme-packs/active' && window.late) {
    await new Promise(resolve => window.completeRead = resolve);
    return fail('过期合成回执');
  }
  if (path === '/api/theme-packs/active' && window.failed) return fail('合成材质失败');
  if (path === '/api/status' && window.failed) return fail('合成称呼失败');
  const response = await original(path, options);
  if (path !== '/api/status' || !response.ok) return response;
  return Response.json({...await response.json(),
    can_open_terminal:true, restart_instance:'fixture'});
};
""")
        _form(browser, GOOD)
        exercise("""
await wait(() => compose() && !compose().closest('[inert]') && window.socket?.readyState === 1,
  '发送区');
if (innerWidth > 500) check(document.querySelector('.desktop-titlebar'), '缺少桌面标题栏');
for (const [name, label, detail] of [
  ['重启','确定重启','合成重启失败'], ['关闭程序','确定关机','合成关机失败']
]) {
  nav(name).click();
  const dialog = await wait(() => document.querySelector('dialog:modal'), '主动确认');
  button(label).click();
  await wait(() => dialog.querySelector('[role=alert]')?.textContent.includes(detail),
    '失败保留在确认框');
  check(dialog.open && button(label) && !cards().length, '失败后仍可复核与重试');
  button('取消').click();
  await wait(() => !document.querySelector('dialog:modal'), '取消');
}
nav('打开终端').click();
await wait(() => text('合成终端失败'), '第一条');
const first = close(cards()[0]);
const point = center(first);
first.focus();
nav('退出登录').click();
await wait(() => text('合成退出失败'), '第二条');
check(document.activeElement === first &&
  first.contains(document.elementFromPoint(point.x, point.y)),
  '第二条通知移动了第一条的关闭按钮');
draft().focus();
""")
        browser.command("Input.insertText", text="第一行\n第二行\n第三行\n第四行\n第五行")
        exercise("""
draft().setSelectionRange(1, 4);
await new Promise(requestAnimationFrame);
const anchor = () => [compose().getBoundingClientRect().top,
  document.querySelector('.ui-toolbar-body[aria-label=私聊消息]').getBoundingClientRect().top,
  document.querySelector('.ui-toolbar-body[aria-label=私聊消息]').scrollTop];
const before = anchor();
window.failed = true;
emit('persona');
await wait(() => cards().length === 3, '第三条');
const incident = cards()[2];
const original = incident.querySelector('.notice-copy > span');
emit('persona');
await wait(() => incident.querySelector('.notice-count')?.textContent === '×2', '合并同源事件');
check(incident.querySelector('.notice-copy > span') === original, '重复事件重新宣告');
emit('theme-packs');
await wait(() => text('合成材质失败') && !text('合成终端失败'), '第四条替换最老的报错');
check(cards().length === 3 && cards()[1] === incident && text('合成退出失败'), '替换顺序错误');
await Promise.allSettled(cards().flatMap(card => card.getAnimations().map(a => a.finished)));
verify();
check(before.every((v,i) => Math.abs(v-anchor()[i]) <= 1), '阅读区域移动');
check(document.activeElement === draft() && draft().selectionStart === 1 &&
  draft().selectionEnd === 4, '抢占草稿焦点或选区');
// Changing the underlying controls cannot move the notice targets.
const points = cards().map(card => center(close(card)));
const stationary = () => cards().forEach((card, i) => {
  const point = center(close(card));
  check(Math.hypot(point.x - points[i].x, point.y - points[i].y) <= 0.5, '关闭提示移动');
  reachable(close(card));
});
const actions = ['ui-pager', 'ui-asset-actions', 'ui-asset-pick'].map((name, i) => {
  const pick = name === 'ui-asset-pick';
  const action = document.createElement(pick ? 'label' : 'button');
  if (pick) action.append(Object.assign(document.createElement('input'), {type:'checkbox'}));
  else action.textContent = name;
  action.className = name;
  Object.assign(action.style, {position:'fixed', top:points[i].y - 22 + 'px',
    right:'32px', width:'120px', height:'44px', zIndex:1});
  document.querySelector('main').append(action);
  return action;
});
await new Promise(requestAnimationFrame);
stationary();
const modal = document.createElement('dialog');
const primary = document.createElement('button');
primary.className = 'ui-btn-primary';
Object.assign(primary.style, {position:'fixed', top:points[0].y - 22 + 'px',
  right:'32px', width:'120px', height:'44px'});
modal.append(primary);
document.querySelector('main').append(modal);
modal.showModal();
await new Promise(requestAnimationFrame);
stationary();
check(document.activeElement === primary, '提示抢占模态焦点');
close(incident).focus();
check(document.activeElement === close(incident), '模态中报错不能操作');
modal.close();
modal.remove();
await new Promise(requestAnimationFrame);
stationary();
for (const card of cards()) {
  close(card).focus({preventScroll:false});
  await wait(() => {
    const {x,y} = center(close(card));
    return close(card).contains(document.elementFromPoint(x,y));
  }, '键盘可到达全部关闭按钮');
}
actions.forEach(action => action.remove());
draft().focus();
await new Promise(requestAnimationFrame);
verify();
""")
        if width < 500:
            point = cast(
                dict[str, float],
                exercise("""
const rect = close(cards()[2]).getBoundingClientRect();
check(rect.width >= 44 && rect.height >= 44, '触摸关闭目标');
return {x:rect.left + rect.width/2, y:rect.top + rect.height/2};
"""),
            )
            browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
            browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        else:
            exercise("""
close(cards()[2]).focus();
check(document.activeElement === close(cards()[2]), '键盘聚焦');
""")
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=" ",
                    code="Space",
                    windowsVirtualKeyCode=32,
                )
        exercise("""
await wait(() => cards().length === 2 && !text('合成材质失败'), '关闭第四条后不复现最老报错');
check(!text('合成终端失败') && text('合成退出失败') && text('暂时无法更新称呼'), '错误的关闭目标');
verify();
window.failed = false;
emit('persona');
emit('theme-packs');
await wait(() => cards().length === 1 && text('合成退出失败'), '仅撤销已恢复的故障');
window.late = true;
emit('theme-packs');
await wait(() => window.completeRead, '上一会话有待读请求');
window.allowLogout = true;
nav('退出登录').click();
await wait(() => document.querySelector('form input[name=password]'), '退出');
check(!text('合成退出失败'), '注销没有清理通知');
""")
        _form(browser, GOOD)
        exercise("""
await wait(() => host() && nav('打开终端'), '新会话');
window.completeRead();
await sleep(150);
check(!cards().length && !text('过期合成回执') && !text('合成退出失败'), '跨会话通知泄露');
window.failed = true;
window.fetch = async () => Response.json({detail:'拒绝重连'}, {status:403});
window.socket.close();
await wait(() => text('实时连接不可用'), '永久断连');
close(cards()[0]).click();
await wait(() => button('实时连接不可用，查看原因'), '关闭后仍可查找连接状态');
button('实时连接不可用，查看原因').click();
await wait(() => text('刷新页面重试'), '重新找到处理办法');
""")


def test_hover_and_focus_pause_the_same_receipt(
    tmp_path: Path, models_bundle: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, models_bundle, monkeypatch) as (origin, _rig, _trace),
        _console_browser(tmp_path / "chrome", origin, 1280, 844) as browser,
    ):
        _navigate(browser, "/models-candidate")
        _form(browser, GOOD)
        point = cast(
            dict[str, float],
            _evaluate(
                browser,
                CONTROLS
                + """
await press('添加厂商'); await wait(dialog, '厂商');
change(field('厂商名称'), '合成厂商'); change(field('请求地址'), 'https://fixture.invalid/v1');
await press('保存厂商'); await wait(() => !dialog(), '厂商读回');
await selectProvider('合成厂商');
await pressAria('测试地址');
const card = window.receipt = await wait(() =>
  document.querySelector('.toast-host .notice-card.ok'), '测试回执');
await sleep(600);
const rect = card.getBoundingClientRect();
return {x:rect.left + rect.width/2, y:rect.top + rect.height/2};
""",
            ),
        )
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
        _evaluate(
            browser,
            """
window.paused = () => getComputedStyle(window.receipt.querySelector('.notice-progress'))
  .animationPlayState === 'paused';
await wait(window.paused, '悬停');
const card = window.receipt;
const bar = card.querySelector('.notice-progress');
const [countdown] = bar.getAnimations();
const savedTime = countdown.currentTime;
const savedClass = card.className;
// Measure the same paused receipt with each border treatment.
for (const kind of ['ok', 'error', '']) {
  card.className = ('notice-card ' + kind).trim();
  const style = getComputedStyle(card);
  const rect = card.getBoundingClientRect();
  const left = rect.left + parseFloat(style.borderBottomLeftRadius);
  const right = rect.right - parseFloat(style.borderBottomRightRadius);
  const bottom = rect.bottom - parseFloat(style.borderBottomWidth);
  for (const elapsed of [0, 0.5]) {
    countdown.currentTime = elapsed * countdown.effect.getTiming().duration;
    const line = bar.getBoundingClientRect();
    const end = right - elapsed * (right - left);
    if (!line.height || Math.abs(line.left - left) > 0.5 || Math.abs(line.right - end) > 0.5 ||
      Math.abs(line.bottom - bottom) > 0.5)
      throw Error(`倒计时条偏离底部直边 ${kind} ${elapsed} ` +
        `${line.left}–${line.right} @ ${line.bottom}, 预期 ${left}–${end} @ ${bottom}`);
  }
}
card.className = savedClass;
countdown.currentTime = savedTime;
await sleep(4300);
window.receipt.querySelector('button').focus();
""",
        )
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=0, y=0)
        _evaluate(
            browser,
            """
await sleep(4100);
if (!window.receipt.isConnected || !window.paused() || window.receipt.matches(':hover'))
  throw Error('键盘焦点未延续暂停');
document.activeElement.blur();
await wait(() => !window.paused(), '恢复计时');
""",
        )
