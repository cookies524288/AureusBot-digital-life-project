"""3.153 页面行为、输入反馈与长文本的合成浏览器回归。"""

import json
from pathlib import Path

import pytest

from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_models_candidate import models_service
from tests.web.test_console_organs_candidate import _service as organ_service
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
    select_settings_group,
    settings_value,
)
from tests.web.test_timeline_api import GOOD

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
            assert not browser.evaluate("!!document.querySelector('.models-page [role=alert]')")


def test_settings_field_error_links_to_input_and_clears(tmp_path: Path) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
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


@pytest.mark.parametrize("title", ["x" * 300, "极长会话名称" * 600])
def test_long_conversation_title_keeps_back_action_and_message_space(
    tmp_path: Path, title: str
) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 375, 812) as browser,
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
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        result = _evaluate(
            browser,
            """
(await wait(() => document.querySelector('[aria-label="进入 QQ 会话"]'), '平台')).click();
await wait(() => document.querySelector('.inbox-thread-heading h2'), '会话标题');
const threadTitle = document.querySelector('.inbox-thread-heading h2');
const affinity = document.querySelector('.inbox-thread-affinity');
const header = threadTitle.parentElement;
const back = document.querySelector('button[aria-label="返回会话列表"]');
const scroll = document.querySelector('.inbox-message-scroll');
const bounds = back.getBoundingClientRect();
return {full:threadTitle.title === threadTitle.textContent && threadTitle.title.length >= 300,
 affinity:affinity.textContent === '会话亲和度 100' && header.scrollWidth <= header.clientWidth
   && affinity.getBoundingClientRect().left >= threadTitle.getBoundingClientRect().right
   && threadTitle.clientWidth > 0 && threadTitle.scrollWidth > threadTitle.clientWidth,
 titleHeight:threadTitle.getBoundingClientRect().height,
 back:bounds.width > 0 && bounds.height > 0 && bounds.top >= 0 && bounds.bottom < innerHeight
   && bounds.left >= 0 && bounds.right <= innerWidth && !back.disabled,
 messageHeight:scroll.getBoundingClientRect().height,
 overflow:document.documentElement.scrollWidth > innerWidth};
""",
        )
        assert isinstance(result, dict)
        assert result["full"] and result["back"] and not result["overflow"], result
        assert result["affinity"], result
        assert result["titleHeight"] < 100 and result["messageHeight"] >= 80, result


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
        _navigate(browser, "/organs")
        _form(browser, GOOD)
        result = _evaluate(
            browser,
            """
(await wait(() => document.querySelector('button[data-organ=replyer]'), '回复器')).click();
const trigger = await wait(() => button('添加模型'), 'Binding picker');
if (!trigger.querySelector('.ui-icon[aria-hidden=true]')) throw Error('Missing shared icon');
trigger.click();
const input = await wait(() => document.querySelector('.organ-picker input'), '搜索框');
const panel = input.closest('.ui-picker-panel');
const list = panel.querySelector('[role=listbox]');
if (list.scrollHeight <= list.clientHeight || getComputedStyle(list).overflowY !== 'auto')
  throw Error('Model groups should scroll inside the panel');
const options = () => [...document.querySelectorAll('.organ-picker [role=option]')];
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
await wait(() => [...document.querySelectorAll('.organ-model-name')]
 .some(node=>node.textContent==='entry-0990'), '绑定回读');
return true;
""",
        )
        assert result is True
