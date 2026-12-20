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
        _evaluate(
            browser,
            """
const child = await wait(() => document.getElementById(
  'config-setting-heartbeat.planner_subagent_async_enabled'), 'dependent field');
const row = child.closest('.qq-setting-row');
const help = row.querySelector('button[aria-controls]');
const note = document.getElementById(help.getAttribute('aria-controls'));
if (!child.disabled || !child.getAttribute('aria-describedby').includes('-dependency'))
  throw Error('Missing disabled explanation');
const initial = child.checked;
for (const theme of ['light', 'dark']) {
  document.documentElement.dataset.theme = theme;
  await wait(() => {
    help.focus();
    return document.activeElement === help;
  }, 'route is no longer inert and keyboard can reach help');
  help.click();
  await wait(() => !note.hidden && note.innerText && note.offsetWidth > 0, 'open help');
  if (row.scrollWidth > row.clientWidth + 1) throw Error('Help overflows');
  note.querySelector('button').focus();
  note.querySelector('button').dispatchEvent(new KeyboardEvent(
    'keydown', { bubbles: true, key: 'Escape' }));
  await wait(() => note.hidden && document.activeElement === help, 'close and return focus');
}
if (child.checked !== initial || row.innerText.includes('放弃本项修改'))
  throw Error('Draft created');
""",
        )
        assert not fixture.config_writes


def test_remote_zone_dropdown(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 375, 820) as browser,
    ):
        browser.command("Emulation.setTimezoneOverride", timezoneId="America/New_York")
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => document.querySelector('#cf-search'), 'settings');")
        path = "/config?focus=time.timezone"
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            """
const select = await wait(() => document.querySelector('select[aria-label="时区"]:enabled'),
  'host time zones');
if (select.value || !select.selectedOptions[0].text.includes('运行 Aureus 的电脑'))
  throw Error('Default must be host time');
if (select.options[1].text !== '中国 · 上海') throw Error('Missing city name');
await wait(() => {select.focus(); return document.activeElement === select}, 'keyboard focus');
""",
        )
        for key, code, number in (
            # The first down arrow opens the picker on the selected host row.
            ("ArrowDown", "ArrowDown", 40),
            ("ArrowDown", "ArrowDown", 40),
            ("Enter", "Enter", 13),
        ):
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=code,
                    windowsVirtualKeyCode=number,
                )
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('select[aria-label="时区"]').value === 'Asia/Shanghai',
  'keyboard selection');
const zone = async () => (await (await fetch('/api/config')).json()).config.time.timezone;
for (let i=0; i<50 && await zone() !== 'Asia/Shanghai'; i++) await sleep(60);
if (await zone() !== 'Asia/Shanghai') throw Error('Not saved');
""",
        )
        _navigate(browser, path, location="/config")
        _evaluate(
            browser,
            """
const select = await wait(() => document.querySelector('select[aria-label="时区"]:enabled'),
  'reloaded list');
if (select.value !== 'Asia/Shanghai') throw Error('Saved zone lost');
select.value = '';
select.dispatchEvent(new Event('change', { bubbles:true }));
const zone = async () => (await (await fetch('/api/config')).json()).config.time.timezone;
for (let i=0; i<50 && await zone() !== null; i++) await sleep(60);
if (await zone() !== null) throw Error('Host choice was not cleared');
""",
        )
        assert len(fixture.config_writes) == 2
