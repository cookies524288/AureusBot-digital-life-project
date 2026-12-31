"""R46. Exercise confirmation and draft isolation in the synthetic browser console."""

from pathlib import Path

import pytest

from aureus.web.config_files import _RUNTIME_FIELDS, HIDDEN_CONFIG, READONLY_CONFIG
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _login_to,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_gallery_browser import _exercise, _find, _open_gallery
from tests.web.test_inbox_candidate_browser import activate, app_fixture, settings_value
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


def test_settings_header_does_not_cover_navigation_on_outer_scroll(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=1280,
            height=800,
            deviceScaleFactor=1.25,
            mobile=False,
        )
        _login_to(browser, "/config")
        _evaluate(
            browser,
            """
const entry = await wait(() => button('部件与动效预览')?.closest('.console-route:not([inert])')
  && button('部件与动效预览'), '基础设置末尾');
await document.fonts.ready;
entry.scrollIntoView({block:'center', behavior:'instant'});
const first = document.querySelector('.cfg-tabs button');
const header = document.querySelector('.full-config-head-row');
const details = document.querySelector('.cfg-details');
const box = first.getBoundingClientRect();
if (!details.scrollTop || header.closest('.console-route').scrollTop)
  throw Error('查看基础设置末尾时应只滚动设置详情区');
if (box.top < header.getBoundingClientRect().bottom ||
    !first.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)))
  throw Error('设置标题遮挡了第一个分区按钮');
""",
        )
        _open_gallery(browser)
        _find(browser, "ConversationPage")
        _exercise(
            browser,
            "(await wait(() => preview.querySelector('.ui-composer textarea'), 'draft')).focus();",
        )
        browser.command("Input.insertText", text="合成草稿保留在本地。" * 24)
        _exercise(
            browser,
            """
[...preview.querySelectorAll('label')].find(l => l.innerText.includes('模拟断线')).click();
await wait(() => preview.querySelector('.ui-composer button[type=submit]').disabled, 'offline');
const draft = preview.querySelector('.ui-composer textarea');
draft.scrollIntoView({block:'center', behavior:'instant'});
await frame();
const view = gallery.closest('.console-route').getBoundingClientRect();
const box = draft.getBoundingClientRect();
if (draft.value !== '合成草稿保留在本地。'.repeat(24) || box.top < view.top - 1 ||
    box.bottom > view.bottom + 1 ||
    !draft.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)))
  throw Error('预览页滚动后断线草稿丢失或被遮挡');
""",
        )


@pytest.mark.parametrize("width,height", [(1560, 955), (375, 844)])
def test_settings_destination_alignment(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        _login_to(browser, "/config")
        activate(browser, "模型与用量")
        _evaluate(
            browser,
            """
await wait(() => button('密钥管理') && document.querySelector('.console-route:not([inert])'),
  'Model destinations');
await document.fonts.ready;
const titleBox = document.querySelector('.cfg-section-head h3').getBoundingClientRect();
const group = document.querySelector('.cfg-section-body h4').getBoundingClientRect();
const buttons = ['服务商与模型','模型分工与顺序','密钥管理'].map(label =>
  button(label).getBoundingClientRect());
for (const [index, box] of buttons.entries()) {
  const next = buttons[index + 1];
  if ((!next || next.top > box.top) && Math.abs(group.right - box.right) > 1)
    throw Error('Destination row ends at ' + box.right + ' instead of ' + group.right);
  if (box.bottom >= group.top || box.left < group.left ||
      (box.top < titleBox.bottom && box.left <= titleBox.right))
    throw Error('Destinations crowded the heading or settings');
  if (innerWidth > 1000 && Math.abs((box.top + box.bottom - titleBox.top - titleBox.bottom)/2) > 1)
    throw Error('Destinations should share the heading row');
}
if (innerWidth < 400 && buttons.at(-1).top <= buttons[0].top)
  throw Error('Expected wrapped destinations');
""",
        )


def test_single_reset_owns_confirmation_and_preserves_other_drafts(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        assert fixture.service is not None
        path = fixture.service.paths.runtime_config_file
        path.write_text(
            "[safety]\nmax_calls_per_minute = 18\n[web]\nsession_days = 12\n"
            '[time]\ntimezone = "UTC"\n[heartbeat]\ninbox_read_limit = 40\n',
            encoding="utf-8",
        )
        _login_to(browser, "/config")
        activate(browser, "模型与用量")
        _evaluate(
            browser,
            """
for (const [id, hint] of [['guard-help','每个器官单独限频'], ['test-help','测试共用独立']]) {
  const trigger = await wait(() => document.querySelector('[popovertarget="'+id+'"]'), 'guard');
  trigger.click();
  await wait(() => text(hint), 'guard help');
  const tip = await wait(() => document.querySelector('#'+id+':popover-open'), 'open help');
  if (tip.innerText.split('。').length !== 2) throw Error('Expected a single sentence');
  if (id === 'test-help') {
    if (!tip.innerText.includes('可能产生费用')) throw Error('Missing charge warning');
    tip.querySelector('summary').click();
    await wait(() => tip.innerText.includes('不占器官额度'), 'test quota details');
  }
  trigger.click();
}
""",
        )
        reset = "恢复每个器官每分钟调用上限默认值"
        activate(browser, reset)
        activate(browser, "确认恢复")
        assert browser.evaluate("!!document.querySelector('dialog[open] input:invalid')")
        settings_value(browser, "当前网页密码", "synthetic-cancel")
        activate(browser, "取消")
        assert fixture.config_writes == []
        activate(browser, reset)
        assert browser.evaluate("document.querySelector('dialog[open] input').value === ''")
        settings_value(browser, "当前网页密码", "synthetic-wrong")
        activate(browser, "确认恢复")
        _evaluate(browser, "await wait(() => text('密码不对。'), 'rejected password');")
        assert len(fixture.config_writes) == 1
        assert not browser.evaluate("!!document.querySelector('input[type=password]')")
        for tab, label in (("模型与用量", reset), ("平台与权限", "恢复登录有效期（天）默认值")):
            if tab != "模型与用量":
                activate(browser, tab)
                _evaluate(
                    browser,
                    """
const name = await wait(() => document.querySelector('[popovertarget=login-help]'), 'login');
name.click();
await wait(() => text('来源 IP 在 300 秒内登录失败 7 次后锁定 30 秒。'), 'login rule');
name.click();
""",
                )
            activate(browser, label)
            assert browser.evaluate("document.querySelector('dialog[open] input').value === ''")
            settings_value(browser, "当前网页密码", GOOD)
            activate(browser, "确认恢复")
            _evaluate(
                browser,
                "await wait(() => text('已恢复默认，已生效。') && "
                "!document.querySelector('input[type=password]'), 'reset applied');",
            )
        assert len(fixture.config_writes) == 3
        assert fixture.service.read_runtime()[1].safety.max_calls_per_minute is None
        assert (
            fixture.service.read_runtime()[1].web.session_days
            == fixture.service.runtime.web.session_days
        )

        activate(browser, "基础设置")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=时区]:enabled'), 'zones');",
        )
        settings_value(browser, "时区", "UTC+8:00")
        _evaluate(
            browser,
            "await wait(() => text('配置已保存（改了 1 项）') && text('未保存 0 项'), 'zones');",
        )
        settings_value(browser, "样本保留期（天）", "900")
        activate(browser, "放弃修改")
        _evaluate(browser, "await wait(() => text('放弃未保存修改'), 'review'); await sleep(620);")
        activate(browser, "继续编辑")
        assert fixture.config_writes[-1][1] == {
            "changes": {"time": {"timezone": "UTC+8:00"}},
            "expected": {"time.timezone": "UTC"},
            "confirm_retention": False,
        }
        # 恢复宿主时区，后续应只留下草稿，不残留重启提示。
        activate(browser, "恢复时区默认值")
        activate(browser, "确认恢复")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=时区]').value === '' && "
            "text('未保存 1 项'), 'host clock restored without losing the draft');",
        )
        assert fixture.config_writes[-1][1] == {
            "field": "time.timezone",
            "expected": {"time.timezone": "UTC+8:00"},
        }
        settings_value(browser, "样本保留期（天）", "0")
        assert not browser.evaluate("!!document.querySelector('button[aria-label=放弃本项修改]')")
        activate(browser, "聊天与回复")
        activate(browser, "恢复每次进入会话处理的最新未读条数默认值")
        assert not browser.evaluate("!!document.querySelector('dialog[open] input')")
        activate(browser, "确认恢复")
        _evaluate(
            browser,
            "await wait(() => text('已恢复默认') && text('未保存 1 项'), 'draft retained');",
        )
        assert fixture.config_writes[-1][1] == {
            "field": "heartbeat.inbox_read_limit",
            "expected": {"heartbeat.inbox_read_limit": 40},
        }
        assert not fixture.service.restart_required
        _evaluate(
            browser,
            """
const undo = await wait(
  () => [...document.querySelectorAll('button')].find(b => b.ariaLabel === '撤销上次修改'),
  '撤销按钮',
);
const fb = undo.closest('.config-feedback');
const r = undo.getBoundingClientRect(), fbr = fb.getBoundingClientRect();
if (r.top - fbr.top < 3 || fbr.bottom - r.bottom < 4 || fb.scrollHeight > fb.clientHeight + 1) {
  throw Error(`反馈栏裁切撤销按钮：top=${r.top - fbr.top}, `
    + `bottom=${fbr.bottom - r.bottom}, scroll=${fb.scrollHeight}/${fb.clientHeight}`);
}
""",
        )
        activate(browser, "撤销上次修改")
        _evaluate(
            browser,
            "await wait(() => text('未保存 1 项') && !text('项设置将在重启后生效。') && "
            "document.querySelector('[aria-label=每次进入会话处理的最新未读条数]').value === '40', "
            "'撤销后保存');",
        )
        assert fixture.service.read_runtime()[1].heartbeat.inbox_read_limit == 40
        assert fixture.service.runtime.heartbeat.inbox_read_limit == 40
        _evaluate(browser, "document.querySelector('.cfg-tabs button').click();")
        assert (
            browser.evaluate("document.querySelector('[aria-label=\"样本保留期（天）\"]').value")
            == "0"
        )


def test_runtime_inventory_search_and_legacy_links(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        _login_to(browser, "/config")
        scan = """
const rows = () => [...document.querySelectorAll('.ui-setting-row')].flatMap(row => {
  const path = row.querySelector('code.ui-edit-code')?.textContent;
  if (!path || path === 'aureus-font') return [];
  const id = 'config-setting-' + path;
  if (!row.contains(document.getElementById(id))) throw Error('missing target ' + path);
  const tip = document.getElementById(id + '-help');
  const hint = document.getElementById(id + '-hint');
  const sentence = hint?.textContent.trim();
  if (!row.querySelector('.ui-setting-label')?.contains(hint) || tip?.contains(hint) ||
      !['只读', '立即生效', '重启后生效'].includes(tip?.querySelector('p')?.textContent) ||
      !sentence || sentence.length > 32 ||
      /[。！？!?].|[；;]|不代表|不说明|不等于|不意味着/s.test(sentence))
    throw Error('Expected one short setting hint for ' + path);
  const readonly = !row.querySelector(
    'input:enabled, select:enabled, textarea:enabled, button[aria-label^=恢复]');
  return [{path,readonly,advanced:!!row.closest('details.ui-disclosure')}];
});
const scanSections = async expected => {
  await wait(() => document.querySelector(
    '.console-route:not([inert]) .cfg-tabs button:enabled'), 'destinations');
  const buttons = [...document.querySelectorAll('.cfg-tabs button')];
  if (buttons.length !== expected) throw Error('navigation');
  const all = [];
  for (const target of buttons) {
    target.click();
    await wait(() => target.getAttribute('aria-current') === 'true', 'selected');
    if (location.pathname === '/inbox' &&
        /恢复全站|恢复受保护设置|全站维护/.test(document.querySelector('#cf-details').textContent))
      throw Error('Global maintenance controls in platform settings');
    all.push(...rows());
  }
  return all;
};
"""
        fields = _evaluate(browser, scan + "return scanSections(9);")
        _navigate(browser, "/config?focus=qq.account_id", location="/config")
        platform = _evaluate(
            browser,
            scan
            + """
await wait(() => location.pathname === '/inbox' &&
  document.activeElement.id === 'config-setting-qq.account_id', 'account target');
return scanSections(5);
""",
        )
        assert isinstance(fields, list) and isinstance(platform, list)
        fields.extend(platform)
        assert sorted(item["path"] for item in fields) == sorted(
            _RUNTIME_FIELDS.keys() - HIDDEN_CONFIG
        )
        readonly = set(READONLY_CONFIG) - HIDDEN_CONFIG
        assert {
            item["path"] for item in fields if item["readonly"] and item["advanced"]
        } >= readonly
        _navigate(
            browser, "/config?focus=style_guard.block_upstream_policy_errors", location="/config"
        )
        _evaluate(
            browser,
            """
await wait(() => document.activeElement.id === 'config-setting-style_guard.intercept_model_errors',
  'retired setting link');
const search = document.querySelector('#cf-search');
for (const [words, key] of [
  ['发说说','qzone.post_enabled'], ['戳一戳','qq.poke_response_enabled'],
  ['好友申请','qq.friend_request_mode'], ['入群邀请','qq.group_invitation_mode'],
  ['贴表情','heartbeat.qq_reaction_enabled'], ['维护员账号','owner-accounts'],
  ['时区','time.timezone'], ['表情包频率','heartbeat.qq_emoji_followup_cooldown_seconds'],
  ['回复速度','heartbeat.typing_speed_multiplier'], ['主动联系','initiative.enabled'],
  ['heartbeat.inbox_debounce_max_restarts','heartbeat.planner_steering_max_interrupts'],
]) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(search, words);
  search.dispatchEvent(new Event('input', {bubbles:true}));
  await wait(() => document.querySelector('[data-result] .cfg-path')?.textContent.endsWith(key),
    words);
}
document.querySelector('[data-result]').click();
await wait(() => document.getElementById('config-setting-heartbeat.planner_steering_max_interrupts')
  ?.closest('details')?.open, 'advanced editor');
""",
        )
        _navigate(browser, "/config?focus=unknown", location="/config")
        _evaluate(browser, "await wait(() => text('未找到此设置'), 'unknown link');")
        assert fixture.config_writes == []
