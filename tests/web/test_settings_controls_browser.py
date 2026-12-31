"""Shared settings interactions against a disposable console and config service."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _login_to, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import app_fixture

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("width", [375, 1280])
def test_disabled_help_is_independent(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, width, 820) as browser,
    ):
        assert fixture.service
        with fixture.service.paths.runtime_config_file.open("a", encoding="utf-8") as file:
            file.write("planner_subagent_enabled = false\n")
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        _navigate(
            browser, "/config?focus=heartbeat.planner_subagent_async_enabled", location="/config"
        )
        point = _evaluate(
            browser,
            """
const child = await wait(() => document.getElementById(
  'config-setting-heartbeat.planner_subagent_async_enabled'), 'dependent field');
const row = child.closest('.ui-setting-row');
const help = row.querySelector('.ui-field-help');
const note = document.getElementById(help.getAttribute('aria-describedby'));
if (!child.disabled || !child.getAttribute('aria-describedby').includes('-dependency')
    || !note.querySelector('[id$="-dependency"]') || note.getClientRects().length)
  throw Error('Expected disabled explanation in closed tooltip');
await wait(() => !help.closest('[inert]'), 'route ready');
help.scrollIntoView({block: 'center', behavior: 'instant'});
await sleep(100);
const rect = help.getBoundingClientRect();
return {x:rect.x+rect.width/2, y:rect.y+rect.height/2,
        height:row.offsetHeight, checked:child.checked};
""",
        )
        assert isinstance(point, dict)
        before = point.pop("height")
        checked = point.pop("checked")
        check_tip = """
const tip = await wait(() => document.querySelector('.ui-field-tip:popover-open'), 'tip');
const hint = tip.closest('.ui-setting-row').querySelector('[id$="-hint"]');
if (tip.querySelector('details').open || hint.innerText.split('。').length !== 2 ||
    !tip.innerText.includes('重启后生效') ||
    tip.innerText.includes('heartbeat.planner_subagent_async_enabled') ||
    !tip.innerText.includes('启用条件与参数详情'))
  throw Error('Expected a single concise sentence before expanding the disabled explanation');
tip.querySelector('summary').click();
await wait(() => tip.querySelector('details').open, 'expanded settings help');
const box = tip.getBoundingClientRect();
if (!tip.innerText.includes('heartbeat.planner_subagent_async_enabled') ||
    !tip.innerText.includes('需要先开启「允许委派查询和整理任务」') || box.left < 0 ||
    box.right > innerWidth || box.bottom > innerHeight || box.top < 0 || !box.width ||
    tip.scrollWidth > tip.clientWidth + 1) throw Error('Incomplete or clipped explanation');
return tip.closest('.ui-setting-row').offsetHeight;
"""
        for theme in ("light", "dark"):
            browser.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
            if width == 375:
                browser.command("Emulation.setTouchEmulationEnabled", enabled=True)
                browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
                browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            else:
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
            assert _evaluate(browser, check_tip) == before
            if width == 375:
                browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[point])
                browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            else:
                browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=1, y=1)
            _evaluate(
                browser,
                "await wait(() => !document.querySelector(':popover-open'), 'dismiss tooltip');",
            )
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key="Shift",
                    code="ShiftLeft",
                    windowsVirtualKeyCode=16,
                )
            _evaluate(
                browser,
                """
const term = document.getElementById('config-setting-heartbeat.planner_subagent_async_enabled')
  .closest('.ui-setting-row').querySelector('.ui-field-help');
term.blur();
term.focus();
""",
            )
            assert _evaluate(browser, check_tip) == before
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key="Escape",
                    code="Escape",
                    windowsVirtualKeyCode=27,
                )
            assert (
                _evaluate(
                    browser,
                    """
await wait(() => !document.querySelector(':popover-open'), 'dismiss with Escape');
if (!document.activeElement.matches('.ui-field-help') || !text('未保存 0 项'))
  throw Error('Lost focus or created draft');
return document.getElementById('config-setting-heartbeat.planner_subagent_async_enabled').checked;
""",
                )
                == checked
            )
        _evaluate(
            browser,
            "document.activeElement.blur();"
            "document.querySelector('[popovertarget$=async_enabled-help]').focus();",
        )
        for key, number in (("Tab", 9), ("Enter", 13), ("Tab", 9)):
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=key,
                    # Chromium needs the carriage return to activate a native summary.
                    text="\r" if key == "Enter" and event == "keyDown" else "",
                    windowsVirtualKeyCode=number,
                )
            if key == "Enter":
                _evaluate(
                    browser,
                    """
await wait(() => document.activeElement.matches(
  '.ui-field-tip:popover-open details[open] > summary'),
  'keyboard expansion of prerequisites');
""",
                )
        _evaluate(
            browser,
            """
await wait(() => !document.querySelector('.ui-field-tip:popover-open') &&
  document.activeElement.matches('#cf-details summary') &&
  document.activeElement.innerText.includes('高级选项'), 'Tab 移至下一节高级选项');
if (!text('未保存 0 项')) throw Error('键盘查看启用条件后出现草稿');
""",
        )
        assert not fixture.config_writes


def test_remote_zone_dropdown(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 375, 820) as browser,
    ):
        assert fixture.service
        with fixture.service.paths.runtime_config_file.open("a", encoding="utf-8") as file:
            file.write('[time]\ntimezone = "Pacific/Chatham"\n')
        browser.command("Emulation.setTimezoneOverride", timezoneId="America/New_York")
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        path = "/config?focus=time.timezone"
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const originalFetch = window.fetch;
window.fetch = (request, options) => {
  const url = new URL(request instanceof Request ? request.url : request, location.origin);
  if (url.pathname === '/api/config/timezones' && !sessionStorage.getItem('available'))
    return Promise.resolve(Response.json({detail:'offline'}, {status:503}));
  return originalFetch(request, options);
};
""",
        )
        _navigate(browser, path, location="/config")
        controls = """
const picker = () => document.querySelector('select[aria-label="时区"]');
const saved = async expected => {
  const zone = async () => (await (await fetch('/api/config')).json()).config.time.timezone;
  for (let i=0; i<50 && await zone() !== expected; i++) await sleep(60);
  if (await zone() !== expected) throw Error('Zone not saved: ' + expected);
};
"""
        _evaluate(
            browser,
            controls
            + """
await wait(() => button('重新读取时区'), 'Unavailable list');
const select = picker();
if (!select.disabled || select.value !== 'Pacific/Chatham') throw Error('Lost previous region');
sessionStorage.setItem('available', '1');
button('重新读取时区').click();
await wait(() => !select.disabled, 'Retry list');
if (select.value !== 'Pacific/Chatham') throw Error('Implicit zone change');
const offsets = [...select.options].filter(option => !option.disabled);
const minutes = offsets.map(option => {
  const match = /^UTC([+-])([0-9]+):([0-9]{2})$/.exec(option.text);
  if (!match || option.text !== option.value) throw Error('Non-offset choice');
  return (match[1] === '-' ? -1 : 1) * (Number(match[2])*60 + Number(match[3]));
});
if (minutes.some((m, i) => i && m <= minutes[i-1]) || minutes[0] !== -720 ||
    minutes.at(-1) !== 840) throw Error('Bad zone order or bounds');
for (const value of ['UTC-8:00','UTC+0:00','UTC+5:30','UTC+5:45','UTC+8:00'])
  if (!offsets.some(option => option.value === value)) throw Error('Missing ' + value);
""",
        )
        assert not fixture.config_writes

        def press(key: str, number: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=key,
                    windowsVirtualKeyCode=number,
                )

        for key, number, expected in (("Home", 36, "UTC-12:00"), ("End", 35, "UTC+14:00")):
            _evaluate(
                browser,
                controls
                + """
await wait(() => { picker()?.focus(); return document.activeElement === picker() }, 'Focus');
""",
            )
            press("ArrowDown", 40)
            _evaluate(
                browser,
                controls
                + """
await wait(() => picker().matches(':open'), 'Open picker');
if ([...picker().options].some(option => option.disabled && option.getClientRects().length))
  throw Error('Non-choice visible in picker');
""",
            )
            press(key, number)
            press("Enter", 13)
            _evaluate(browser, controls + f"await saved('{expected}');")
            _navigate(browser, path, location="/config")
            _evaluate(
                browser,
                controls
                + f"await wait(() => picker()?.value === '{expected}' && !picker().disabled,"
                + "'Saved offset after reload');",
            )
        _evaluate(
            browser,
            controls
            + """
picker().value = 'UTC+5:45';
picker().dispatchEvent(new Event('change', {bubbles:true}));
await saved('UTC+5:45');
""",
        )
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            controls
            + """
await wait(() => picker()?.value === 'UTC+5:45' && !picker().disabled, 'Fractional zone');
document.querySelector('[aria-label="恢复时区默认值"]').click();
(await wait(() => button('确认恢复'), 'Reset confirmation')).click();
await saved(null);
await wait(() => picker().value === '', 'Host time');
const host = picker().selectedOptions[0];
if (!host.disabled || !host.hidden || !host.text.includes('运行电脑'))
  throw Error('Host time should be display only');
""",
        )
        assert len(fixture.config_writes) == 4


def test_recall_and_curation_preserve_custom_settings(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 375, 820) as browser,
    ):
        assert fixture.service
        with fixture.service.paths.runtime_config_file.open("a", encoding="utf-8") as file:
            file.write(
                "\n[memory]\nrecall_enabled = false\nheuristic_recall_enabled = true\n"
                "index_batch = 89\n[indexing]\nbatch_size = 43\n"
                "[language]\ncleanup_enabled = false\ncuration_mode = 'report'\n"
            )
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        path = "/config?focus=memory.recall_enabled"
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            """
const select = await wait(() => document.getElementById('config-setting-memory.recall_enabled'),
  'retrieval selector');
const name = select.closest('.ui-setting-row').querySelector('.ui-field-help');
await wait(() => !name.closest('[inert]'), 'settings active');
name.click();
const tip = await wait(() => document.querySelector('.ui-field-tip:popover-open'), 'memory help');
const hint = document.getElementById(select.id + '-hint');
if (tip.innerText.includes('可另附') || !tip.innerText.includes('立即生效') ||
    !hint.innerText.includes('自动召回'))
  throw Error('Expected brief recall help before expanding');
tip.querySelector('summary').click();
await wait(() => document.querySelector('.ui-field-tip:popover-open')?.innerText.includes('可另附'),
  'independent brief profile status');
name.click();
name.click();
await wait(() => tip.matches(':popover-open') && !tip.querySelector('details').open,
  'reopened field help resets to the short explanation');
name.click();
if (select.value !== 'custom') throw Error('Changed custom state');
if (document.documentElement.scrollWidth > innerWidth) throw Error('Settings overflow');
""",
        )
        assert not fixture.config_writes
        _evaluate(
            browser,
            """
const choose = async (key, mode, check) => {
  const select = await wait(() => document.getElementById('config-setting-' + key), key);
  select.value = mode;
  select.dispatchEvent(new Event('change', { bubbles: true }));
  for (let i = 0; i < 70; ++i) {
    const data = (await (await fetch('/api/config')).json()).config;
    if (check(data)) {
      if (data.indexing.batch_size !== 43 || data.memory.index_batch !== 89)
        throw Error('Changed custom sizes');
      return;
    }
    await sleep(50);
  }
  throw Error('Not saved: ' + mode);
};
await choose('memory.recall_enabled', 'explicit',
  ({memory:m}) => m.recall_enabled && !m.heuristic_recall_enabled);
await choose('memory.recall_enabled', 'natural',
  ({memory:m}) => m.recall_enabled && m.heuristic_recall_enabled);
await choose('memory.recall_enabled', 'off',
  ({memory:m}) => !m.recall_enabled && !m.heuristic_recall_enabled && m.enabled);
await choose('language.curation_mode', 'exact',
  ({language:l}) => l.cleanup_enabled && l.curation_mode === 'exact');
await choose('language.curation_mode', 'off',
  ({language:l}) => !l.cleanup_enabled && l.curation_mode === 'exact');
""",
        )
        assert len(fixture.config_writes) == 5
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            """
await wait(() => document.getElementById('config-setting-memory.recall_enabled')?.value === 'off'
  && document.getElementById('config-setting-language.curation_mode')?.value === 'off',
  'reload persisted modes');
""",
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_vision_help_spacing(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, width, 600) as browser,
    ):
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        _navigate(
            browser, "/config?focus=vision.high_detail_images_per_request", location="/config"
        )
        _evaluate(
            browser,
            """
const key = 'vision.high_detail_images_per_request';
const field = await wait(() => document.getElementById('config-setting-' + key), key);
const before = field.value;
const help = field.closest('.ui-setting-row').querySelector('.ui-field-help');
await wait(() => document.activeElement === field, '跳转定位高画质设置');
await document.fonts.ready;
// 短屏定位会把主视口滚到底，随后主视口和辅助滚动条的事件都会关闭帮助。
const route = help.closest('.console-route');
await wait(() => route.scrollTop + route.clientHeight >= route.scrollHeight, '定位滚动完成');
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
const rect = help.getBoundingClientRect();
if (!help.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)))
  throw Error('高画质帮助按钮被遮挡');
help.click();
const tip = await wait(() => document.querySelector('.ui-field-tip:popover-open'), 'vision help');
const details = tip.querySelector('details');
const summary = details.querySelector('summary');
const hint = document.getElementById(field.id + '-hint');
if (summary.innerText !== '参数详情' || details.open ||
    hint.innerText.split('。').length !== 2 || !hint.innerText.includes('高画质') ||
    !tip.innerText.includes('立即生效') ||
    tip.innerText.includes(key)) throw Error('Expected brief vision help');
summary.click();
const content = details.querySelector('.ui-disclosure-content');
await wait(() => details.open && content.offsetHeight &&
  details.offsetHeight >= summary.offsetHeight + content.offsetHeight - 1, 'expanded vision help');
const header = summary.getBoundingClientRect();
if (header.top - tip.querySelector('p').getBoundingClientRect().bottom < 6 ||
    content.querySelector('code').getBoundingClientRect().top - header.bottom < 6)
  throw Error('Missing space around the disclosure');
const code = content.querySelector('code');
if (code.innerText !== key) throw Error('Incorrect parameter name');
const notes = [...content.querySelectorAll('p')];
if (!notes[0]?.innerText.includes('取值范围') || !notes.at(-1)?.innerText.includes('每次最多附图'))
  throw Error('缺少高画质取值范围或实际附图上限');
const boxes = [code, ...notes].map(node => node.getBoundingClientRect());
const gaps = boxes.slice(1).map((box, i) => box.top - boxes[i].bottom);
if (gaps.some(gap => gap < 8) || boxes.some(box => !box.height))
  throw Error('参数名与说明文字间距不足 ' + gaps);
if (tip.scrollWidth > tip.clientWidth || document.documentElement.scrollWidth > innerWidth)
  throw Error('Horizontal overflow in vision help');
tip.scrollTo({top: tip.scrollHeight, behavior: 'instant'});
await new Promise(requestAnimationFrame);
if (!tip.matches(':popover-open') ||
    notes.at(-1).getBoundingClientRect().bottom > tip.getBoundingClientRect().bottom + 1)
  throw Error('Cannot reach final help text');
if (field.value !== before || !text('未保存 0 项')) throw Error('Help changed the draft');
""",
        )
        assert not fixture.config_writes
