"""同一合成配置下比较原版 QQ 设置与新平台手势入口。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

import pytest

from tests.web import test_inbox_candidate_browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console as source_console
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_inbox_candidate_browser import activate as activate_settings
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
    settings_value,
)
from tests.web.test_inbox_candidate_browser import (
    test_qq_settings_from_platform_gesture as existing_settings_flow,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_qq_real_write_receipts_preserved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    existing_app_fixture = test_inbox_candidate_browser.app_fixture

    @contextmanager
    def source_app_fixture(fixture_path: Path, **kwargs: Any) -> Iterator[tuple[str, Any, Any]]:
        with (
            existing_app_fixture(fixture_path, **kwargs) as (api_origin, fixture, sessions),
            source_console(api_origin, fixture_path / "source") as source_origin,
        ):
            monkeypatch.setattr(
                test_inbox_candidate_browser,
                "_console_browser",
                lambda profile, _origin, viewport_width, viewport_height: _console_browser(
                    profile, source_origin, viewport_width, viewport_height
                ),
            )
            yield api_origin, fixture, sessions

    monkeypatch.setattr(test_inbox_candidate_browser, "app_fixture", source_app_fixture)
    existing_settings_flow(tmp_path, None, width)


@pytest.mark.parametrize("width,height", [(375, 820), (1280, 800)])
def test_full_config_qq_workflow_preserves_save_and_challenge(
    tmp_path: Path,
    width: int,
    height: int,
) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, fixture, _),
        source_console(api_origin, tmp_path / "source") as source_origin,
        _console_browser(tmp_path / "browser", source_origin, width, height) as browser,
    ):
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => button('聊天与回复'), '登录后设置分区');")
        _navigate(browser, "/config?focus=qq", location="/config")
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/inbox' && heading('QQ 设置'), '旧 QQ 深链迁移');
if (document.querySelector('.full-config-settings')) throw Error('QQ 分区重复');
""",
        )
        _navigate(browser, "/config?focus=heartbeat.split_reply_enabled", location="/config")
        _evaluate(
            browser,
            """
await wait(() => button('聊天与回复')?.getAttribute('aria-current') === 'true'
  && document.activeElement?.getAttribute('aria-label') === '分条回复', '深链选中并定位字段');
""",
        )
        search_contract = _evaluate(
            browser,
            """
const input = document.querySelector('#cf-search');
const names = [...document.querySelectorAll(
  '.cfg-field .qq-setting-name:has(.cfg-tech) .qq-setting-term')];
return {type:input.type,name:input.name,autocomplete:input.autocomplete,
  form:input.form?.getAttribute('role'),
  mountedPasswords:document.querySelectorAll('input[type=password]').length,
  labels:names.map(name=> {
    const tooltip = document.getElementById(name.getAttribute('aria-describedby'));
    return [name.textContent.trim(),tooltip.role,tooltip.querySelector('code').textContent,
            tooltip.getClientRects().length];
  })};
""",
        )
        assert isinstance(search_contract, dict)
        assert search_contract["type"] == "search"
        assert search_contract["name"] == "settings-search"
        assert search_contract["autocomplete"] == "off"
        assert search_contract["form"] == "search"
        assert search_contract["mountedPasswords"] == 0
        assert search_contract["labels"] and all(
            name and role == "tooltip" and key and visible == 0
            for name, role, key, visible in search_contract["labels"]
        )
        _evaluate(
            browser,
            """
const name = await wait(() => {
  const node = document.querySelector('.cfg-field .qq-setting-name .qq-setting-term');
  return node && !node.closest('[inert]') && node;
}, 'setting name');
name.focus();
if (!document.querySelector('.setting-help:popover-open')) name.click();
await wait(() => document.querySelector('.setting-help:popover-open .cfg-tech code')?.innerText,
 'technical key inside tooltip');
""",
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key=" ",
            code="Space",
            text=" ",
            windowsVirtualKeyCode=32,
        )
        browser.command(
            "Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32
        )
        _evaluate(
            browser,
            "await wait(() => !document.querySelector('.setting-help:popover-open'),"
            " 'Space dismisses the tooltip');",
        )
        side, body = cast(
            list[float],
            _evaluate(
                browser,
                "return ['.config-sidebar', '.qq-settings-detail-column'].map(selector => "
                "document.querySelector(selector).getBoundingClientRect().width);",
            ),
        )
        assert side == (body if width < 821 else 220)
        assert fixture.config_writes == []
        settings_value(browser, "分条回复", False)
        activate_settings(browser, "图片与表情")
        settings_value(browser, "正文后补发表情", True)
        assert browser.evaluate("document.querySelector('[aria-label=\"正文后补发表情\"]').checked")
        _evaluate(
            browser, "await wait(() => text('配置已保存') && text('未保存 0 项'), '跨分区保存');"
        )
        assert fixture.service is not None
        current = fixture.service.view_runtime()["config"]
        assert current["heartbeat"]["split_reply_enabled"] is False
        assert [body["changes"] for _, body in fixture.config_writes] == [
            {"heartbeat": {"split_reply_enabled": False}},
            {"heartbeat": {"qq_emoji_followup_enabled": True}},
        ]
        assert current["qq"]["enabled"] is True
        assert current["heartbeat"]["qq_emoji_followup_enabled"] is True
        _evaluate(browser, "link('/inbox').click();")
        open_settings(browser, width)
        coverage = cast(
            dict[str, Any],
            _evaluate(
                browser,
                """
const footer = await wait(() => document.querySelector('.qq-settings-save'), 'QQ 底栏');
const route = footer.closest('.console-route');
route.scrollTo({top:route.scrollHeight, behavior:'instant'});
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rows = document.querySelectorAll('.qq-settings-fields .qq-setting-row');
const rect = node => {const {top,bottom}=node.getBoundingClientRect();return {top,bottom}};
return {last:rect(rows[rows.length-1]),footer:rect(footer),viewport:rect(route),
  clientHeight:route.clientHeight,scrollHeight:route.scrollHeight};
""",
            ),
        )
        assert coverage["last"]["bottom"] <= coverage["footer"]["top"] + 1, coverage
        assert coverage["last"]["bottom"] > coverage["viewport"]["top"], coverage
        assert coverage["footer"]["bottom"] <= coverage["viewport"]["bottom"] + 1, coverage
        assert coverage["scrollHeight"] > coverage["clientHeight"], coverage
        assert browser.evaluate("document.querySelector('[aria-label=\"启用 QQ 通道\"]').disabled")
        assert not browser.evaluate("!!document.querySelector('[aria-label=\"正文后补发表情\"]')")
        activate_settings(browser, "打开配置文件夹")
        _evaluate(browser, "await wait(() => text('已打开配置文件夹。'), 'QQ页的全局工具');")
        assert fixture.folder_requests == 1
        settings_value(browser, "平台会话 QQ 头像", False)
        _evaluate(browser, "link('/config').click();")
        activate_settings(browser, "图片与表情")
        assert browser.evaluate("!document.querySelector('.qq-settings-save')")
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 0
        settings_value(browser, "补图匹配阈值", "1.8")
        activate_settings(browser, "放弃修改")
        _evaluate(
            browser,
            """
const confirm = await wait(() => [...document.querySelectorAll('dialog[open] button')]
  .find(node => node.textContent === '放弃修改'), '确认放弃草稿');
confirm.click();
""",
        )
        _evaluate(browser, "await wait(() => text('未保存 0 项'), '撤销表情草稿');")
        assert browser.evaluate("document.querySelector('[aria-label=\"正文后补发表情\"]').checked")
        activate_settings(browser, "高级设置")
        settings_value(browser, "网页增量更新", False)
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 1
        assert browser.evaluate(
            "document.querySelector('#cf-search').form.getAttribute('role') === 'search' && "
            "!document.querySelector('#cf-search').form.querySelector('input[type=password]')"
        )
        settings_value(browser, "当前网页密码", GOOD)
        activate_settings(browser, "核对后保存")
        activate_settings(browser, "确认变更并保存")
        _evaluate(
            browser, "await wait(() => text('配置已保存') && text('未保存 0 项'), '受保护草稿');"
        )
        assert fixture.config_writes[-1][1]["changes"] == {
            "web": {"incremental_updates_enabled": False}
        }
        current = fixture.service.view_runtime()["config"]
        assert current["web"]["incremental_updates_enabled"] is False
        assert current["web"]["qq_avatars_enabled"] is True
        assert current["heartbeat"]["qq_emoji_followup_enabled"] is True
        toolbar_password = "document.querySelector('.config-toolbar input[type=password]')"
        assert browser.evaluate(f"{toolbar_password} === null")
        _evaluate(browser, "link('/inbox').click();")
        open_settings(browser, width)
        _evaluate(browser, "await wait(() => text('未保存 1 项'), '平台草稿仍在');")
        assert not browser.evaluate(
            "document.querySelector('[aria-label=\"平台会话 QQ 头像\"]').checked"
        )
        settings_value(browser, "当前网页密码", GOOD)
        activate_settings(browser, "核对后保存")
        activate_settings(browser, "确认变更并保存")
        # Saving clears the draft before the config readback unlocks the fieldset.
        _evaluate(
            browser,
            """
await wait(() => text('配置已保存（改了 1 项）') && text('未保存 0 项') &&
  document.querySelector('input[aria-label="平台会话 QQ 头像"]:enabled:not(:checked)'),
  '平台头像已保存并回读');
""",
        )
        assert fixture.config_writes[-1][1]["changes"] == {"web": {"qq_avatars_enabled": False}}
        assert fixture.service.view_runtime()["config"]["web"]["qq_avatars_enabled"] is False
        settings_value(browser, "平台会话 QQ 头像", True)
        _evaluate(
            browser,
            """
await wait(() => text('未保存 1 项') &&
  document.querySelector('input[aria-label="平台会话 QQ 头像"]:checked'), '建立第二次平台草稿');
""",
        )
        _evaluate(browser, "link('/config').click();")
        activate_settings(browser, "图片与表情")
        writes_before = len(fixture.config_writes)
        settings_value(browser, "正文后补发表情", False)
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 0
        assert browser.evaluate(f"{toolbar_password} === null")
        _evaluate(
            browser,
            "await wait(() => text('配置已保存') && text('未保存 0 项'), '仅保存表情草稿');",
        )
        assert len(fixture.config_writes) == writes_before + 1
        assert fixture.config_writes[-1][1]["changes"] == {
            "heartbeat": {"qq_emoji_followup_enabled": False},
        }
        readback = _evaluate(
            browser,
            """
const response = await fetch('/api/config', {cache: 'no-store'});
if (!response.ok) throw Error(`配置读回失败: ${response.status}`);
const {config,readonly,password_sections} = await response.json();
return {avatar:config.web.qq_avatars_enabled,followup:config.heartbeat.qq_emoji_followup_enabled,
  qqEnabled:config.qq.enabled,qqReadonly:readonly.includes('qq.enabled'),password_sections};
""",
        )
        assert readback == {
            "avatar": False,
            "followup": False,
            "qqEnabled": True,
            "qqReadonly": True,
            "password_sections": ["safety", "web"],
        }
        assert browser.evaluate(f"{toolbar_password} === null")
        _evaluate(browser, "link('/inbox').click();")
        open_settings(browser, width)
        _evaluate(browser, "await wait(() => text('未保存 1 项'), '保留第二次平台草稿');")
        assert browser.evaluate(
            "document.querySelector('[aria-label=\"平台会话 QQ 头像\"]').checked"
        )
        settings_value(browser, "本人的 QQ 号", "123456")
        activate_settings(browser, "生成验证码")
        command = _evaluate(
            browser,
            "return await wait(() => document.querySelector("
            "'.qq-settings-link input[readonly]')?.value, '生成挑战');",
        )
        assert isinstance(command, str) and command.startswith("/aureus-link ")
        assert fixture.links is not None
        assert fixture.links.receive("123456", command, is_direct=True)
        activate_settings(browser, "确认授予 QQ 123456 主人权限")
        _evaluate(browser, "await wait(() => text('已授予主人权限 · QQ 123456'), '挑战确认');")
        assert browser.evaluate("!document.querySelector('.qq-settings-save').hidden")


def test_config_read_error_remains_visible_without_data(
    tmp_path: Path,
) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        source_console(api_origin, tmp_path / "source") as source_origin,
        _console_browser(tmp_path / "browser", source_origin, 1280, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch=window.fetch.bind(window);
window.fetch=(input,init)=>{
  const url=typeof input==='string'?input:input.url;
  if(new URL(url,location.href).pathname==='/api/config')
    return Promise.resolve(new Response(JSON.stringify({detail:'合成配置读取失败。'}),
      {status:500,headers:{'content-type':'application/json'}}));
  return nativeFetch(input,init);
};
""",
        )
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('设置'), '配置设置');")
        _evaluate(
            browser,
            "await wait(() => [...document.querySelectorAll('[role=alert]')].some(node => "
            "node.innerText.includes('合成配置读取失败。')), '读取错误可见');",
        )
        assert browser.evaluate("document.querySelector('.config-feedback') !== null")
        assert browser.evaluate("document.querySelector('.full-config-head-row') !== null")


def test_non_qq_fields_keep_switch_and_tip(tmp_path: Path) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        source_console(api_origin, tmp_path / "source") as source_origin,
        _console_browser(tmp_path / "browser", source_origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('设置'), '配置设置');")
        activate_settings(browser, "聊天与回复")
        result = _evaluate(
            browser,
            """
const input = await wait(() => document.querySelector(
  'input[aria-label="分条回复"]'), '非QQ布尔字段');
const row = input.closest('.qq-setting-row');
return { parent:input.parentElement.tagName, parentClass:input.parentElement.className,
  nameTag:row.firstElementChild.firstElementChild.tagName,
  hint:row.querySelector('[id$="-hint"]')?.id, tooltip:row.querySelector('[role="tooltip"]')?.id,
  tag:row.querySelector('.qq-setting-tag'), qqTrack:row.querySelector('.qq-config-track') };
""",
        )
        assert result == {
            "parent": "LABEL",
            "parentClass": "ui-switch",
            "nameTag": "BUTTON",
            "hint": "config-setting-heartbeat.split_reply_enabled-hint",
            "tooltip": "config-setting-heartbeat.split_reply_enabled-help",
            "tag": None,
            "qqTrack": None,
        }
