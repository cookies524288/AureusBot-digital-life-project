"""Exercise the packaged ZIP page with an authenticated, synthetic data root."""

import json
from pathlib import Path
from time import monotonic, sleep
from zipfile import ZipFile

import pytest

from aureus.core.data_management import has_pending_import
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_plugin_snapshot_browser import _contributions, _write_package
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

WATCH = """
const upstream = window.fetch;
window.reads = 0;
window.writes = [];
window.legacy = [];
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/data-management/exports' && options?.method === 'GET') reads++;
  if (path === '/api/data-management/exports' && options?.method === 'POST')
    writes.push(JSON.parse(options.body));
  if (/^[/]api[/]resources[/](memory|language|emoji)[/]/.test(path)) legacy.push(path);
  return upstream(input, options);
};
"""

CANCEL_EXPORT = """
await wait(() => heading('数据管理') && text('还没有导出记录'), 'package history');
if (!link('/data-management') || link('/memory/transfer') || text('文字记忆包') || legacy.length)
  throw Error('Unexpected navigation or unrelated resource reads');
const options = label => [...document.querySelectorAll('[aria-label="' + label + '"] input')];
const pack = options('打包内容');
const restore = options('导入内容');
if (pack.length !== 3 || !pack[0].checked || !pack[0].disabled ||
    pack[1].checked || pack[2].checked || !text('已选 1 项')) throw Error('Mandatory selection');
if (restore.length !== 4 || restore.some(input => !input.disabled) ||
    !restore[0].checked || !restore[1].checked || button('开始导入'))
  throw Error('Initial selection');
for (const group of [pack, restore]) {
  const tops = new Set(group.map(input => input.closest('label').offsetTop));
  if (tops.size !== (innerWidth > 820 ? 2 : group.length)) throw Error('Choice grid');
}
const before = reads;
button('刷新').click();
await wait(() => reads > before && button('刷新'), 'history refresh');
button('开始导出').click();
const dialog = await wait(() => document.querySelector('dialog[open]'), 'mandatory preview');
if (!dialog.innerText.includes('配置与数据') || dialog.innerText.includes('插件列表') ||
    dialog.innerText.includes('日志') || dialog.querySelector('input') || writes.length)
  throw Error('Wrong default confirmation');
button('取消').click();
await wait(() => !document.querySelector('dialog[open]'), 'cancel export');
if (writes.length || !text('还没有导出记录')) throw Error('Cancel created an export');
pack[1].click(); pack[2].click();
await wait(() => text('已选 3 项'), 'optional groups');
button('开始导出').click();
await wait(() => button('确认导出'), 'optional preview');
"""

ROUND_TRIP = """
await wait(() => !document.querySelector('dialog[open]'), 'Escape dismisses export');
if (writes.length || !text('还没有导出记录') || !text('已选 3 项'))
  throw Error('Escape created an export or lost the selection');
const restore = [...document.querySelectorAll('[aria-label="导入内容"] input')];
button('开始导出').click();
const confirm = await wait(() => button('确认导出'), 'confirm export');
const preview = confirm.closest('dialog').innerText;
if (!preview.includes('配置与数据、插件列表、日志') || !preview.includes('不包含插件文件'))
  throw Error('Missing scope in confirmation');
confirm.click();
confirm.click();
const linkToZip = await wait(() => document.querySelector('main a[download]'), 'export result');
if (writes.length !== 1 || !writes[0].plugins || !writes[0].logs)
  throw Error('Expected a single export of the chosen groups');
const zip = await (await fetch(linkToZip.href)).blob();
const picker = document.querySelector('input[type=file]');
const choose = (contents, name, drop) => {
  const files = new DataTransfer();
  files.items.add(new File([contents], name, {type: 'application/zip'}));
  if (drop)
    picker.dispatchEvent(new DragEvent('drop', {bubbles:true,cancelable:true,dataTransfer:files}));
  else {
    picker.files = files.files;
    picker.dispatchEvent(new Event('change', {bubbles:true}));
  }
};
choose(zip, '选择.zip', false);
await wait(() => button('开始导入'), 'chooser inspection');
if (restore[2].checked || !restore[2].disabled || restore[3].disabled || restore[3].checked)
  throw Error('Wrong optional groups');
choose('not a zip', '错误.zip', false);
await wait(() => document.querySelector('main [role=alert]') && !button('开始导入'), 'invalid ZIP');
choose(zip, '拖入.zip', true);
await wait(() => button('开始导入') && text('拖入.zip'), 'drop inspection');
restore[0].click(); restore[1].click();
if (button('开始导入')) throw Error('Empty selection accepted');
restore[1].click();
button('开始导入').click();
await wait(() => text('需要重新登录') && button('取消'), 'database warning');
button('取消').click();
await wait(() => !document.querySelector('dialog[open]'), 'cancel confirmation');
restore[1].click(); restore[3].click();
button('开始导入').click();
const password = await wait(() => document.querySelector('dialog[open] input[type=password]'),
  'password confirmation');
if (text('需要重新登录')) throw Error('Unexpected database warning');
password.value = syntheticPassword;
button('确认导入').click();
await wait(() => text('已安排导入') && picker.disabled && !button('开始导入'), 'pending restore');
if (document.documentElement.scrollWidth > innerWidth + 1 || legacy.length)
  throw Error('Page overflow or unrelated resource reads');
"""


@pytest.mark.parametrize("width", [375, 1400])
def test_console_data_management(tmp_path: Path, built_console: None, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, sessions),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        assert fixture.service is not None
        paths = fixture.service.paths
        (paths.diary_dir / "sample.md").write_text("Synthetic text", encoding="utf-8")
        (paths.log_dir / "sample.log").write_text("Synthetic log", encoding="utf-8")
        _write_package(paths.plugins_dir, "example", _contributions("example"))
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        browser.command(
            "Browser.setDownloadBehavior", behavior="allow", downloadPath=str(downloads)
        )
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=sessions.create()
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WATCH)
        _set_motion_preference(browser, reduced=width == 375)
        _navigate(browser, "/data-management")
        _evaluate(browser, CANCEL_EXPORT)
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        _evaluate(browser, "const syntheticPassword = " + json.dumps(GOOD) + ";" + ROUND_TRIP)
        assert has_pending_import(paths)
        deadline = monotonic() + 5
        while not any(downloads.glob("*.zip")):
            assert monotonic() < deadline, list(downloads.iterdir())
            sleep(0.02)
        (download,) = downloads.glob("*.zip")
        with ZipFile(download) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["installed_plugins"] == ["example"]
            assert set(archive.namelist()) == {
                "manifest.json",
                "config/aureus.toml",
                "data/diary/sample.md",
                "data/logs/sample.log",
            }
        _navigate(browser, "/data-management")
        _evaluate(browser, "await wait(() => text('已安排导入'), 'pending after reload');")
