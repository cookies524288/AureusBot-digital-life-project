"""Exercise the shared console and QQ settings layout with synthetic configuration."""

import base64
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
    _login_to,
    _navigate,
)
from tests.web.test_inbox_candidate_browser import activate as activate_settings
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
    select_settings_group,
    settings_value,
)
from tests.web.test_inbox_candidate_browser import (
    test_qq_settings_from_platform_gesture as existing_settings_flow,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


CHECK_HEADER = """
const toolbar = document.querySelector('.full-config-head-row');
const headingBox = toolbar.querySelector('h1').getBoundingClientRect();
const common = toolbar.querySelector('[role=group][aria-label=常用操作]');
const save = toolbar.querySelector('[role=group][aria-label=保存操作]');
const buttons = group => [...group.querySelectorAll('button')];
const rects = group => buttons(group).map(node => node.getBoundingClientRect());
const names = group => buttons(group).map(node =>
  node.getAttribute('aria-label') || node.textContent.trim());
const full = toolbar.querySelector('h1').textContent === '设置';
if (full) {
  if (names(common).join() !== '深色主题,修改密码,打开配置文件夹' ||
      names(save)[0] !== '放弃修改' || !names(save)[1].endsWith('保存') ||
      !(common.compareDocumentPosition(save) & Node.DOCUMENT_POSITION_FOLLOWING) ||
      [...buttons(common), ...buttons(save)].some(node => node.tabIndex !== 0))
    throw Error('Settings toolbar keyboard order changed');
} else {
  const actions = toolbar.querySelector('[role=group][aria-label="QQ 设置操作"]');
  const [submit, ...rest] = names(actions);
  if (!submit.endsWith('保存') || rest.join() !== '放弃修改,打开配置文件夹,返回平台桌面' ||
      buttons(actions).some(node => node.tabIndex !== 0))
    throw Error('QQ 设置操作的键盘顺序有误');
  if (rects(actions).some((box, index, row) =>
      box.left < (index ? row[index - 1].right : headingBox.right) || box.right > innerWidth ||
      box.top !== row[0].top || box.top >= headingBox.bottom || box.bottom <= headingBox.top))
    throw Error('QQ 设置操作应与标题同排且互不遮挡');
}
if (full && innerWidth === 375) {
  const top = rects(common);
  const [discard, submit] = rects(save);
  if (top.some(box => box.left < headingBox.right || box.top >= headingBox.bottom ||
      box.bottom <= headingBox.top || box.bottom >= submit.top) ||
      discard.top !== submit.top || discard.right > submit.left || submit.right > innerWidth)
    throw Error('Expected title and common actions above the discard/save pair');
}
"""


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


@pytest.mark.parametrize("width", [375, 1560])
def test_qq_zone_settings_scroll_and_alignment(tmp_path: Path, width: int) -> None:
    with (
        app_fixture(tmp_path) as (api_origin, fixture, _),
        source_console(api_origin, tmp_path / "source") as source_origin,
        _console_browser(tmp_path / "browser", source_origin, width, 820) as browser,
    ):
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => button('基础设置'), 'settings');")
        _navigate(browser, "/config?focus=qzone.max_browses_per_day", location="/config")
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/inbox' &&
  document.querySelector('.cfg-tabs [aria-current=true]')?.textContent === 'QQ 空间' &&
  document.activeElement.id === 'config-setting-qzone.max_browses_per_day' &&
  document.activeElement.closest('details')?.open, 'reveal the linked QQ Zone limit');
const header = document.querySelector('.config-head-actions');
for (const name of ['返回平台桌面', '打开配置文件夹', '放弃修改', '立即保存']) {
  const action = [...header.querySelectorAll('button')].find(node =>
    (node.getAttribute('aria-label') || node.textContent.trim()) === name);
  if (!action?.querySelector('.ui-icon')) throw Error(name);
}
const details = document.querySelector('#cf-details');
if (document.querySelector('.qq-settings-save') || details.scrollWidth > details.clientWidth ||
    document.documentElement.scrollWidth > innerWidth) throw Error('Overlapping or overflowing UI');
const field = key => document.getElementById('config-setting-qzone.' + key)
  .closest('.ui-setting-row');
const service = field('enabled'), friends = field('allowed_friend_account_ids');
// 分区入场时不同行的上浮动画会错开，等两行回到布局位置再测量。
await wait(() => !service.getAnimations().length && !friends.getAnimations().length,
  'QQ 空间设置行入场结束');
if (friends.getBoundingClientRect().top < service.getBoundingClientRect().bottom - 1)
  throw Error('Friend scope and QQ Zone switch must occupy separate rows');
const switchRight = key => field(key).querySelector('.ui-switch').getBoundingClientRect().right;
if (Math.abs(switchRight('enabled') - switchRight('browse_enabled')) > 1)
  throw Error('Misaligned switches');
if (!service.querySelector('button[aria-label^="恢复"] .ui-icon') ||
    !friends.querySelector('.ui-field-group button .ui-icon'))
  throw Error('Missing field icons');
details.scrollTo({top: 0, behavior: 'instant'});
""",
        )
        _evaluate(browser, CHECK_HEADER)
        screenshot = browser.command("Page.captureScreenshot", format="png")
        (tmp_path / f"qq-zone-{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
        _evaluate(
            browser,
            """
const details = document.querySelector('#cf-details');
const head = document.querySelector('.full-config-head-row');
const before = head.getBoundingClientRect().top;
details.scrollTo({top: details.scrollHeight, behavior: 'instant'});
await wait(() => {
  const last = document.getElementById('config-setting-qzone.bot_work_directory');
  const box = last.getBoundingClientRect(), panel = details.getBoundingClientRect();
  const bar = head.getBoundingClientRect();
  return details.scrollTop > 0 && Math.abs(bar.top - before) < 1 &&
    bar.bottom <= panel.top + 1 && box.top >= panel.top && box.bottom <= panel.bottom + 1 &&
    document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === last;
}, 'last field reachable below the fixed header');
""",
        )
        assert fixture.config_writes == []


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
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => button('聊天与回复'), '登录后设置分区');")
        _navigate(browser, "/config?focus=qq", location="/config")
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/inbox' && heading('QQ 设置') &&
  document.querySelector('.cfg-tabs [aria-current=true]')?.textContent === '连接与账号',
  '旧 QQ 深链迁移');
if (document.querySelectorAll('.full-config-settings').length !== 1 || button('基础设置'))
  throw Error('QQ 分区重复');
const section = document.getElementById('config-section-help').textContent;
const deployment = document.getElementById('config-setting-qq.enabled-help').textContent;
if (section.includes('config/aureus.toml') || !section.includes('令牌在本机密钥库维护。') ||
    !deployment.includes('config/aureus.toml 中修改，保存后重启。'))
  throw Error('只读项保留部署说明，分区只需提示令牌位置');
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
  '.ui-setting-row .ui-setting-label:has(code.ui-edit-code) .ui-field-help')];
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
// A scroll dismisses field help. Let the deep link finish scrolling and use its visible row.
await new Promise(resolve => requestAnimationFrame(resolve));
const name = document.activeElement.closest('.ui-setting-row').querySelector('.ui-field-help');
const tip = document.getElementById(name.getAttribute('aria-describedby'));
name.focus({preventScroll: true});
if (!tip.matches(':popover-open')) name.click();
await wait(() => tip.matches(':popover-open'), 'field tooltip');
const details = tip.querySelector('details');
const key = details.querySelector('code.ui-edit-code');
if (details.open || tip.innerText.includes('heartbeat.split_reply_enabled'))
  throw Error('Technical key visible before expansion');
details.querySelector('summary').click();
await wait(() => details.open && tip.innerText.includes('heartbeat.split_reply_enabled')
  && key.getClientRects().length && key.innerText === 'heartbeat.split_reply_enabled',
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
            "await wait(() => !document.querySelector('.ui-field-tip:popover-open'),"
            " 'Space dismisses the tooltip');",
        )
        columns = (
            "return ['.config-sidebar', '.cfg-detail-card'].map(selector => "
            "document.querySelector(selector).getBoundingClientRect().width);"
        )
        side, body = cast(list[float], _evaluate(browser, columns))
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
        _evaluate(browser, "await wait(() => button('连接与账号'), 'QQ settings');")
        assert _evaluate(browser, columns) == [side, body]
        assert browser.evaluate("document.querySelector('[aria-label=\"启用 QQ 通道\"]').disabled")
        assert not browser.evaluate("!!document.querySelector('[aria-label=\"正文后补发表情\"]')")
        activate_settings(browser, "打开配置文件夹")
        _evaluate(browser, "await wait(() => text('已打开配置文件夹。'), 'QQ页的全局工具');")
        assert fixture.folder_requests == 1
        select_settings_group(browser, "会话范围")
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
  .find(node => node.ariaLabel === '放弃修改'), '确认放弃草稿');
confirm.click();
""",
        )
        _evaluate(browser, "await wait(() => text('未保存 0 项'), '撤销表情草稿');")
        assert browser.evaluate("document.querySelector('[aria-label=\"正文后补发表情\"]').checked")
        activate_settings(browser, "高级设置")
        workarea = "document.querySelector('#cf-details').getBoundingClientRect().toJSON()"
        _evaluate(browser, CHECK_HEADER)
        before_verification = browser.evaluate(workarea)
        settings_value(browser, "网页增量更新", False)
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 1
        _evaluate(browser, CHECK_HEADER)
        assert browser.evaluate(workarea) == before_verification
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
        toolbar_password = "document.querySelector('.config-feedback input[type=password]')"
        assert browser.evaluate(f"{toolbar_password} === null")
        _evaluate(browser, CHECK_HEADER)
        assert browser.evaluate(workarea) == before_verification
        _evaluate(browser, "link('/inbox').click();")
        open_settings(browser, width)
        _evaluate(browser, "await wait(() => text('未保存 1 项'), '平台草稿仍在');")
        _evaluate(browser, CHECK_HEADER)
        select_settings_group(browser, "会话范围")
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
        select_settings_group(browser, "会话范围")
        assert browser.evaluate(
            "document.querySelector('[aria-label=\"平台会话 QQ 头像\"]').checked"
        )
        select_settings_group(browser, "连接与账号")
        settings_value(browser, "本人的 QQ 号", "123456")
        activate_settings(browser, "生成验证码")
        command = _evaluate(
            browser,
            "return await wait(() => document.querySelector("
            "'[aria-label$=账号关联] input[readonly]')?.value, '生成挑战');",
        )
        assert isinstance(command, str) and command.startswith("/aureus-link ")
        assert fixture.links is not None
        assert fixture.links.receive("123456", command, is_direct=True)
        activate_settings(browser, "确认授予 QQ 123456 维护员权限")
        _evaluate(browser, "await wait(() => text('QQ 123456 已获维护员权限'), '挑战确认');")
        assert _evaluate(browser, "return !!button('核对后保存')?.closest('.config-head-actions');")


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
        _login_to(browser, "/config")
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
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => heading('设置'), '配置设置');")
        activate_settings(browser, "聊天与回复")
        result = _evaluate(
            browser,
            """
const input = await wait(() => document.querySelector(
  'input[aria-label="分条回复"]'), '非QQ布尔字段');
const row = input.closest('.ui-setting-row');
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
        _evaluate(
            browser,
            """
const groups = await wait(
  () => document.getElementById('config-setting-speech_rules.groups'), '发言组编辑器');
const section = groups.closest('[role=region]');
if (/预览发言规则|按当前填写内容预览|未绑定的会话|请调整这些绑定/.test(section.textContent))
  throw Error('发言规则预览仍有残留');
if (!document.getElementById('config-setting-speech_rules.bindings') ||
    !document.querySelector('[aria-label="全局规则组"]') ||
    !document.querySelector('[aria-label="纠错方式"]'))
  throw Error('规则设置或纠错方式缺失');
const names = () => groups.querySelectorAll('input[type=text], input:not([type])').length;
const count = names();
button('添加发言组').click();
await wait(() => names() === count + 1, '添加发言组仍可编辑');
""",
        )
