"""3.153 页面行为、输入反馈与长文本的合成浏览器回归。"""

import json
from pathlib import Path

import pytest

from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _evaluate, _login_to, _navigate
from tests.web.test_console_models_candidate import models_service
from tests.web.test_console_organs_candidate import _service as organ_service
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
    select_settings_group,
    settings_value,
)

pytestmark = pytest.mark.browser


def test_models_first_read_failure_has_manual_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with models_service(tmp_path, None, monkeypatch) as (api_origin, rig, trace):
        rig.log_in()
        trace.read_status = 500
        with (
            settings_console(api_origin, tmp_path / "source") as origin,
            _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
        ):
            browser.command(
                "Network.setCookie",
                name="aureus_session",
                value=rig.client.cookies["aureus_session"],
                url=origin,
            )
            _navigate(browser, "/models")
            _evaluate(browser, "await wait(() => button('重新读取模型配置'), '失败后重读入口');")
            assert trace.reads == 1
            trace.read_status = 200
            _evaluate(
                browser,
                "button('重新读取模型配置').click(); "
                "await wait(() => button('添加厂商'), '模型列表恢复');",
            )
            assert trace.reads == 2
            assert not browser.evaluate(
                "!!document.querySelector('[aria-labelledby=models-title] [role=alert]')"
            )


def test_settings_field_error_links_to_input_and_clears(tmp_path: Path) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _login_to(browser, "/inbox")
        open_settings(browser, 1280)
        select_settings_group(browser, "QQ 原生动作")
        settings_value(browser, "随机贴表情白名单", "01")
        error_id = _evaluate(
            browser,
            """
const field = await wait(() => document.querySelector(
  'input[aria-label="随机贴表情白名单"][aria-invalid=true]'), '校验的输入框');
const errorId = field.getAttribute('aria-describedby').split(' ').find(id => id.endsWith('-error'));
if (!document.getElementById(errorId)?.textContent.trim()) throw Error('关联错误说明缺失');
return errorId;
""",
        )
        select_settings_group(browser, "会话范围")
        _evaluate(
            browser,
            """
const issue = await wait(() => document.querySelector('.config-feedback [role=alert] button'),
  'validation in a different section');
if (issue.textContent !== '随机贴表情白名单') throw Error('Wrong validation target');
issue.click();
await wait(() => document.activeElement.matches('input[aria-invalid=true]') &&
  document.activeElement.value === '01', 'original invalid draft and focus');
""",
        )
        settings_value(browser, "随机贴表情白名单", "76, 66")
        result = _evaluate(
            browser,
            """
const field = document.querySelector('input[aria-label="随机贴表情白名单"]');
await wait(() => !field.hasAttribute('aria-invalid'), '修正后清理');
return !document.getElementById(ERROR_ID)
 && !field.getAttribute('aria-describedby').includes(ERROR_ID);
""".replace("ERROR_ID", json.dumps(error_id)),
        )
        assert result is True


@pytest.mark.parametrize(
    ("title", "height", "zoom"),
    [
        ("x" * 300, 812, 1),
        ("极长会话名称" * 600, 812, 1),
        ("极长会话名称" * 600, 540, 1),
        ("x" * 300, 844, 2),
    ],
)
def test_long_conversation_title_keeps_back_action_and_message_space(
    tmp_path: Path, title: str, height: int, zoom: int
) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 375, height) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const realFetch = window.fetch;
window.fetch = async (...args) => {
 const response = await realFetch(...args);
 if (String(args[0]).includes('/api/inbox/conversations') && response.ok) {
  const data = await response.json();
  for (const item of data.conversations) {
    item.name = TITLE;
    item.conversation_affinity = 100;
  }
  return new Response(JSON.stringify(data),{status:200,
   headers:{'Content-Type':'application/json'}});
 }
 return response;
};
""".replace("TITLE", json.dumps(title)),
        )
        _login_to(browser, "/inbox")
        browser.evaluate(f"document.body.style.zoom = {zoom}")
        result = _evaluate(
            browser,
            """
(await wait(() => document.querySelector('[aria-label="进入 QQ 会话"]'), '平台')).click();
await wait(() => document.querySelector('.ui-thread-heading h2'), '会话标题');
const threadTitle = document.querySelector('.ui-thread-heading h2');
const affinity = document.querySelector('.ui-thread-score');
const header = threadTitle.parentElement;
const back = document.querySelector('button[aria-label="返回会话列表"]');
const scroll = document.querySelector('.ui-thread-pane .ui-toolbar-body');
await wait(() => scroll.querySelector('.ui-message'), '会话消息');
const activity = await wait(() => document.querySelector('.ui-thread-activity'), '调用详情');
await wait(() => !scroll.closest('[inert]'), '会话可交互');
const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
await document.fonts.ready;
await frame();
await frame();
const hit = async node => {
  node.scrollIntoView({behavior:'instant', block:'center'});
  await frame();
  const rect = node.getBoundingClientRect();
  const x = (rect.left + rect.right) / 2, y = (rect.top + rect.bottom) / 2;
  return node.contains(document.elementFromPoint(x, y));
};
const reachable = [await hit(back), await hit(scroll),
  await hit(activity.querySelector('button[aria-label="刷新活动"]'))];
const bounds = back.getBoundingClientRect();
const scoreBounds = affinity.getBoundingClientRect();
const titleBounds = threadTitle.getBoundingClientRect();
const overflow = [header, scroll, activity, activity.querySelector('header'),
  scroll.closest('.ui-thread-pane'), scroll.closest('.console-route')].map(
  node => node.scrollWidth - node.clientWidth);
return {full:threadTitle.dataset.tooltip === threadTitle.textContent &&
  threadTitle.textContent.length >= 300,
 affinity:affinity.textContent === '会话亲和度 100' && header.scrollWidth <= header.clientWidth
   && (scoreBounds.left >= titleBounds.right || scoreBounds.top >= titleBounds.bottom)
   && threadTitle.clientWidth > 0 && threadTitle.scrollWidth > threadTitle.clientWidth,
 titleHeight:titleBounds.height,
 back:bounds.width > 0 && bounds.height > 0 && bounds.left >= 0 &&
   bounds.right <= innerWidth && !back.disabled,
 messageHeight:scroll.getBoundingClientRect().height, reachable, overflow,
 activitySpace:activity.clientHeight - activity.querySelector('header').offsetHeight,
 pageOverflow:document.documentElement.scrollWidth > innerWidth};
""",
        )
        assert isinstance(result, dict)
        assert result["full"] and result["back"] and not result["pageOverflow"], result
        assert result["affinity"] and all(result["reachable"]), str(result)
        assert max(result["overflow"]) <= 1, str(result)
        assert result["activitySpace"] >= 32, str(result)
        assert result["titleHeight"] < 100 and result["messageHeight"] >= 80, result
        if zoom == 2:
            browser.evaluate("document.querySelector('button[aria-label=返回会话列表]').focus()")
            for _ in range(12):
                for event in ("keyDown", "keyUp"):
                    browser.command(
                        "Input.dispatchKeyEvent",
                        type=event,
                        key="Tab",
                        code="Tab",
                        windowsVirtualKeyCode=9,
                    )
                if browser.evaluate("document.activeElement.matches('[aria-label=刷新活动]')"):
                    break
            _evaluate(
                browser,
                """
await wait(() => {
  const focused = document.activeElement;
  if (!focused.matches('[aria-label=刷新活动]')) return false;
  const rect = focused.getBoundingClientRect();
  return focused.contains(document.elementFromPoint(
    (rect.left + rect.right) / 2, (rect.top + rect.bottom) / 2));
}, 'zoomed thread reaches the activity refresh action with Tab');
""",
            )


def test_organ_model_picker_keeps_keyboard_order_at_scale(tmp_path: Path) -> None:
    with (
        organ_service(tmp_path, None) as (api_origin, rig, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        config = ['[[providers]]\nname="synthetic"\nprotocol="openai"']
        for index in range(1000):
            config.append(
                f'[[models]]\nname="entry-{index:04}"\nidentifier="test"\nprovider="synthetic"'
            )
        rig.paths.models_config_file.write_text("\n".join(config), encoding="utf-8")
        _login_to(browser, "/organs")
        result = _evaluate(
            browser,
            """
(await wait(() => document.querySelector('button[data-node=replyer]'), '回复器')).click();
const trigger = await wait(() => button('添加模型'), 'Binding picker');
if (!trigger.querySelector('.ui-icon[aria-hidden=true]')) throw Error('Missing shared icon');
trigger.click();
const input = await wait(() => document.querySelector('.ui-picker input'), '搜索框');
const panel = input.closest('.ui-picker-panel');
const list = panel.querySelector('[role=listbox]');
if (list.scrollHeight <= list.clientHeight || getComputedStyle(list).overflowY !== 'auto')
  throw Error('Model groups should scroll inside the panel');
const options = () => [...document.querySelectorAll('.ui-picker [role=option]')];
const selected = () => document
 .getElementById(input.getAttribute('aria-activedescendant'))?.textContent;
const key = value => input.dispatchEvent(new KeyboardEvent('keydown', {key:value,bubbles:true}));
if (options().length !== 1000 || options()[0].textContent !== 'entry-0000')
 throw Error('初始列表顺序');
key('ArrowUp'); await wait(() => selected() === 'entry-0999', '末尾键盘选择');
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,'entry-099');
input.dispatchEvent(new Event('input',{bubbles:true}));
await wait(() => options().length === 10, '筛选后选项');
key('ArrowDown'); await wait(() => selected() === 'entry-0990', '开头键盘选择');
key('Enter');
await wait(() => [...document.querySelectorAll('[aria-label="绑定顺序"] li > span[data-label]')]
 .some(node=>node.textContent==='entry-0990'), '绑定回读');
return true;
""",
        )
        assert result is True
