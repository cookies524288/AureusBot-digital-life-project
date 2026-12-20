"""人设页源码构建的保存、锁定与读回合同。"""

import json
from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console as source_console
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_persona_candidate import (
    FIELDS,
    _authenticate,
    _persona_service,
)
from tests.web.test_settings_api import GOOD

pytestmark = pytest.mark.browser


def test_persona_source_saves_locks_and_confirmed_settings(tmp_path: Path) -> None:
    with (
        _persona_service(tmp_path) as (api_origin, rig, faults),
        source_console(api_origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 390, 844) as browser,
        httpx.Client(base_url=api_origin, trust_env=False) as client,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=_authenticate(client)
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        _navigate(browser, "/persona")
        _evaluate(
            browser,
            FIELDS
            + """
const input = await wait(() => {
  const node = field('锁定可变人格');
  return node && !node.closest('[inert]') && node;
}, '锁定控件可交互');
input.focus();
const track = input.nextElementSibling;
if (document.activeElement !== input || getComputedStyle(track).outlineStyle !== 'solid' ||
    getComputedStyle(track, '::after').transitionDuration !== '0s') {
  throw Error('开关键盘焦点或减少动效');
}
""",
        )
        for event_type in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event_type,
                key=" ",
                code="Space",
                windowsVirtualKeyCode=32,
            )
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => text('锁定已保存') && field('锁定可变人格').checked &&
  !field('锁定可变人格').matches(':disabled'), '空格切换并回读');
if (document.querySelector('dialog[open]') || button('保存锁定')) throw Error('锁定未自动保存');
""",
        )
        assert faults.write_count == 1
        read_count = faults.read_count
        _evaluate(
            browser,
            FIELDS
            + """
for (const label of ['锁定行为风格', '锁定表达风格']) {
  field(label).labels[0].click();
  await wait(() => button('撤销锁定修改')?.closest('.persona-lock-row').contains(field(label)) &&
    !field(label).matches(':disabled'), '锁定保存回读');
}
if (!['锁定可变人格', '锁定行为风格', '锁定表达风格'].every(label => field(label).checked)) {
  throw Error('三项锁定状态没有从服务端读回');
}
""",
        )
        assert faults.write_count == 3 and faults.read_count == read_count + 2
        layers = {
            "锁定可变人格": "mutable",
            "锁定行为风格": "behavior_style",
            "锁定表达风格": "expression_style",
        }
        expected_locks = dict.fromkeys(layers.values(), True)
        assert rig.heartbeat.identity.persona.locks.model_dump() == expected_locks
        for write_count, (lock_label, layer) in enumerate(layers.items(), start=4):
            read_count = faults.read_count
            _evaluate(
                browser,
                FIELDS
                + f"""
document.querySelector('[aria-label={json.dumps(lock_label + "：恢复默认")}]').click();
await wait(() => text('已恢复默认') && !field({json.dumps(lock_label)}).matches(':disabled') &&
  !field({json.dumps(lock_label)}).checked, '恢复默认回读');
""",
            )
            assert faults.write_count == write_count and faults.read_count == read_count + 1
            expected_locks[layer] = False
            assert rig.heartbeat.identity.persona.locks.model_dump() == expected_locks

        password = json.dumps(GOOD)
        _evaluate(
            browser,
            FIELDS
            + """
change('名字', '合成回读名字');
await press('保存设定');
if (!text('需要输入当前密码') || document.querySelector('dialog[open]')) {
  throw Error('设定绕过密码确认');
}
const password = document.querySelector('input[aria-label="当前密码"]');
if (!password) throw Error('缺少当前密码框');
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(password, """
            + password
            + """);
password.dispatchEvent(new Event('input', {bubbles:true}));
await prepare('保存设定'); await press('取消');
await wait(() => !document.querySelector('dialog[open]'), '取消设定确认');
if (text('设定已保存') || field('名字').matches(':disabled')) throw Error('取消确认仍写入');
""",
        )
        assert faults.write_count == 6
        read_count = faults.read_count
        _evaluate(
            browser,
            FIELDS
            + """
await prepare('保存设定'); await press('确认');
await wait(() => text('设定已保存') && !field('名字').matches(':disabled') &&
  field('名字').value === '合成回读名字', '设定确认保存并回读');
if (document.querySelector('input[aria-label="当前密码"]').value) throw Error('确认后密码未清空');
""",
        )
        assert faults.write_count == 7 and faults.read_count == read_count + 1
        assert rig.heartbeat.identity.facts.name == "合成回读名字"
