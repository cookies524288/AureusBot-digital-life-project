"""旧人设页与 Vite 源码人设页的外观和保存读回对照。"""

import base64
import json
import os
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


def _styles(browser, selectors: dict[str, str]) -> dict:
    fields = (
        "immutable",
        "accounts",
        "password",
        "save",
        "lock_label",
        *(
            f"layer_{index}_{part}"
            for index in range(1, 4)
            for part in ("textarea", "history_heading")
        ),
    )
    return _evaluate(
        browser,
        """
const canvas = document.createElement('canvas');
const context = canvas.getContext('2d');
const rgba = color => {
  context.clearRect(0,0,1,1); context.fillStyle = color; context.fillRect(0,0,1,1);
  return Array.from(context.getImageData(0,0,1,1).data);
};
"""
        + f"const selectors = {json.dumps({key: selectors[key] for key in fields})};"
        + """
const results = Object.fromEntries(Object.entries(selectors).map(([key, selector]) => {
  const style = getComputedStyle(document.querySelector(selector));
  return [key, {font:style.fontFamily,size:style.fontSize,weight:style.fontWeight,
    lineHeight:style.lineHeight,radius:style.borderRadius,color:rgba(style.color),
    surface:rgba(style.backgroundColor),border:rgba(style.borderTopColor)}];
}));
return {...results, pixelFontLoaded: [...document.fonts].some(face =>
  face.family.replaceAll('"','').replaceAll("'",'') === 'Ark Pixel' && face.status === 'loaded')};
""",
    )


def _rectangles(browser, selectors: dict[str, str]) -> dict[str, dict[str, float]]:
    return _evaluate(
        browser,
        f"""
const selectors = {json.dumps(selectors)};
return Object.fromEntries(Object.entries(selectors).map(([name, selector]) => {{
  const node = document.querySelector(selector);
  if (!node) throw Error('missing ' + name + ': ' + selector);
  const box = node.getBoundingClientRect();
  return [name, {{x:box.x,y:box.y,width:box.width,height:box.height}}];
}}));
""",
    )


def _selectors(*, legacy: bool) -> dict[str, str]:
    if legacy:
        root = "#page-persona "
        lock_card = root + ".card:has(#ps-locks)"
        baseline_card = root + ".card:has(#ps-name)"
        layer = root + "#ps-free .layer-card:nth-child({index})"
        lock_row = root + "#ps-locks > .lock-row:nth-child({index})"
        facts = baseline_card + " .form-grid"
        return {
            "lock_card": lock_card,
            "lock_heading": lock_card + " .card-head",
            "lock_label": lock_row.format(index=1) + " > span",
            "lock_switch": lock_row.format(index=1) + " .switch",
            "lock_track": lock_row.format(index=1) + " .track",
            "lock_restore": lock_row.format(index=1) + " button[data-restore]",
            "lock_actions": lock_card + " > .row",
            "baseline_card": baseline_card,
            "baseline_heading": baseline_card + " .card-head",
            "facts": facts,
            **{f"fact_{index}": facts + f" > .field:nth-child({index})" for index in range(1, 6)},
            "accounts_label": baseline_card + " .field-label",
            "accounts": "#ps-accounts",
            "hint": "#ps-accounts-hint",
            "immutable_label": baseline_card + " .field:has(#ps-immutable) > label",
            "immutable": "#ps-immutable",
            "baseline_actions": baseline_card + " .row:has(#ps-password)",
            "password": "#ps-password",
            "save": "#ps-save-baseline",
            **{
                f"layer_{index}_{part}": selector
                for index in range(1, 4)
                for part, selector in {
                    "card": layer.format(index=index),
                    "heading": layer.format(index=index) + " .card-head",
                    "textarea": layer.format(index=index) + " textarea",
                    "actions": layer.format(index=index) + " .row",
                    "history_heading": layer.format(index=index) + " .field-label",
                    "history_first": layer.format(index=index) + " .version-row",
                }.items()
            },
        }

    lock_card = ".persona-lock-card"
    baseline_card = ".persona-baseline-card"
    layer = ".persona-layer:nth-child({index})"
    lock_row = ".persona-lock-row:nth-of-type({index})"
    facts = ".persona-facts"
    return {
        "lock_card": lock_card,
        "lock_heading": lock_card + " > h2",
        "lock_label": lock_row.format(index=1) + " .persona-lock-label",
        "lock_switch": lock_row.format(index=1) + " .switch",
        "lock_track": lock_row.format(index=1) + " .track",
        "lock_restore": lock_row.format(index=1) + " button[aria-label*='恢复默认']",
        "lock_actions": lock_card + " > .persona-actions",
        "baseline_card": baseline_card,
        "baseline_heading": baseline_card + " .console-page-card-heading",
        "facts": facts,
        **{f"fact_{index}": facts + f" > label:nth-child({index})" for index in range(1, 6)},
        "accounts_label": ".persona-field-label",
        "accounts": "#persona-accounts",
        "hint": "#persona-accounts-hint",
        "immutable_label": ".persona-immutable-field > label",
        "immutable": "#persona-immutable",
        "baseline_actions": ".persona-baseline .persona-actions",
        "password": "input[aria-label='当前密码']",
        "save": ".persona-baseline .persona-save",
        **{
            f"layer_{index}_{part}": selector
            for index in range(1, 4)
            for part, selector in {
                "card": layer.format(index=index),
                "heading": layer.format(index=index) + " .persona-layer-heading",
                "textarea": layer.format(index=index) + " textarea",
                "actions": layer.format(index=index) + " .persona-actions",
                "history_heading": layer.format(index=index) + " .persona-history-heading",
                "history_first": layer.format(index=index) + " .persona-version",
            }.items()
        },
    }


@pytest.mark.parametrize(
    ("width", "height", "dark"),
    [(1280, 800, False), (1280, 800, True), (390, 844, False), (390, 844, True)],
)
def test_persona_legacy_and_source_visual_parity(
    tmp_path: Path, width: int, height: int, dark: bool
) -> None:
    with (
        _persona_service(tmp_path) as (api_origin, _, _),
        source_console(api_origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, width, height) as browser,
        httpx.Client(base_url=api_origin, trust_env=False) as client,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=_authenticate(client)
        )
        theme = "dark" if dark else "light"
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="localStorage.setItem('aureus-page-prefetch','off');"
            f"localStorage.setItem('aureus-theme',{json.dumps(theme)});",
        )
        _navigate(browser, "/legacy", location="/legacy")
        _evaluate(
            browser,
            f"""
await wait(() => state.loggedIn, 'legacy login');
await showPage('persona');
await wait(() => document.querySelector('#ps-immutable')?.value === '温和。', 'legacy persona');
document.documentElement.dataset.theme = {json.dumps(theme)};
await document.fonts.ready;
const legacyMotion = document.querySelector('#page-persona').getAnimations({{subtree:true}})
  .filter(animation => animation.effect.getTiming().iterations !== Infinity);
await Promise.all(legacyMotion.map(animation => animation.finished));
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
""",
        )
        legacy = _rectangles(browser, _selectors(legacy=True))
        legacy_styles = _styles(browser, _selectors(legacy=True))
        legacy_image = browser.command("Page.captureScreenshot")["data"]
        _navigate(browser, "/persona")
        _evaluate(
            browser,
            f"""
await wait(() => document.querySelector('#persona-immutable')?.value === '温和。',
  'source persona');
document.documentElement.dataset.theme = {json.dumps(theme)};
await document.fonts.ready;
const sourceMotion = document.querySelector('.persona-page').getAnimations({{subtree:true}})
  .filter(animation => animation.effect.getTiming().iterations !== Infinity);
await Promise.all(sourceMotion.map(animation => animation.finished));
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
""",
        )
        source = _rectangles(browser, _selectors(legacy=False))
        source_styles = _styles(browser, _selectors(legacy=False))
        source_image = browser.command("Page.captureScreenshot")["data"]
        assert source.keys() == legacy.keys()
        evidence = Path(os.environ.get("AUREUS_PERSONA_EVIDENCE", tmp_path / "evidence"))
        evidence.mkdir(parents=True, exist_ok=True)
        prefix = f"{width}-{height}-{'dark' if dark else 'light'}"
        (evidence / f"{prefix}-geometry.json").write_text(
            json.dumps({"legacy": legacy, "source": source}, indent=2), encoding="utf-8"
        )
        (evidence / f"{prefix}-legacy.png").write_bytes(base64.b64decode(legacy_image))
        (evidence / f"{prefix}-source.png").write_bytes(base64.b64decode(source_image))
        (evidence / f"{prefix}-styles.json").write_text(
            json.dumps({"legacy": legacy_styles, "candidate": source_styles}, indent=2),
            encoding="utf-8",
        )
        assert legacy_styles["pixelFontLoaded"]
        assert source_styles == legacy_styles
        for name in legacy:
            for dimension in ("x", "y", "width", "height"):
                tolerance = 2
                if dimension == "y" and (
                    name.endswith("history_heading") or name == "immutable_label"
                ):
                    tolerance = 5.5
                assert source[name][dimension] == pytest.approx(
                    legacy[name][dimension], abs=tolerance
                ), (
                    width,
                    dark,
                    name,
                    dimension,
                    legacy[name],
                    source[name],
                )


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
const input = await wait(() => field('锁定可变人格'), '锁定控件');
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
await wait(() => field('锁定可变人格').checked, '空格切换');
for (const label of ['锁定行为风格', '锁定表达风格']) field(label).labels[0].click();
await prepare('保存锁定'); await press('取消');
await wait(() => !document.querySelector('dialog[open]'), '取消锁定确认');
""",
        )
        assert faults.write_count == 0
        read_count = faults.read_count
        _evaluate(
            browser,
            FIELDS
            + """
await prepare('保存锁定'); await press('确认');
await wait(() => text('锁定已保存') && !field('锁定可变人格').matches(':disabled'), '锁定保存回读');
if (!['锁定可变人格', '锁定行为风格', '锁定表达风格'].every(label => field(label).checked)) {
  throw Error('三项锁定状态没有从服务端读回');
}
""",
        )
        assert faults.write_count == 1 and faults.read_count == read_count + 1
        layers = {
            "锁定可变人格": "mutable",
            "锁定行为风格": "behavior_style",
            "锁定表达风格": "expression_style",
        }
        expected_locks = dict.fromkeys(layers.values(), True)
        assert rig.heartbeat.identity.persona.locks.model_dump() == expected_locks
        for write_count, (lock_label, layer) in enumerate(layers.items(), start=2):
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
        assert faults.write_count == 4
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
        assert faults.write_count == 5 and faults.read_count == read_count + 1
        assert rig.heartbeat.identity.facts.name == "合成回读名字"
