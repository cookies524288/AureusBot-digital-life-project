"""Shared settings interactions against a disposable console and config service."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD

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
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        _navigate(
            browser, "/config?focus=heartbeat.planner_subagent_async_enabled", location="/config"
        )
        point = _evaluate(
            browser,
            """
const child = await wait(() => document.getElementById(
  'config-setting-heartbeat.planner_subagent_async_enabled'), 'dependent field');
const row = child.closest('.qq-setting-row');
const help = row.querySelector('.qq-setting-term');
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
const tip = await wait(() => document.querySelector('.setting-help:popover-open'), 'tip');
const box = tip.getBoundingClientRect();
if (!tip.innerText.includes('heartbeat.planner_subagent_async_enabled') || box.left < 0 ||
    box.right > innerWidth || box.bottom > innerHeight || box.top < 0 || !box.width ||
    tip.scrollWidth > tip.clientWidth + 1) throw Error('Incomplete or clipped explanation');
return tip.closest('.qq-setting-row').offsetHeight;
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
  .closest('.qq-setting-row').querySelector('.qq-setting-term');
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
if (!document.activeElement.matches('.qq-setting-term') || text('放弃本项修改'))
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
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent", type=event, key="Tab", code="Tab", windowsVirtualKeyCode=9
            )
        _evaluate(
            browser,
            """
await wait(() => document.activeElement.matches('.setting-help button'), 'prerequisite link');
document.activeElement.click();
await wait(() => document.activeElement.id === 'config-setting-heartbeat.planner_subagent_enabled',
  'prerequisite field');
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
        _navigate(browser, "/config")
        _form(browser, GOOD)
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
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        path = "/config?focus=memory.recall_enabled"
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            """
const select = await wait(() => document.getElementById('config-setting-memory.recall_enabled'),
  'retrieval selector');
const name = select.closest('.qq-setting-row').querySelector('.qq-setting-term');
await wait(() => !name.closest('[inert]'), 'settings active');
name.click();
await wait(() => document.querySelector('.setting-help:popover-open')?.innerText.includes('可另附'),
  'independent brief profile status');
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
