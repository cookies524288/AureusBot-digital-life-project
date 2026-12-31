"""Exercise reviewed memo settings against the published console and a disposable store."""

import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from aureus.agenda.memos import MemoStore
from aureus.common import AureusPaths, ManualClock
from aureus.common.sqlite import write_transaction
from aureus.core.migrations import prepare_database
from tests.web.test_console_browser import _console_browser, _evaluate, _login_to, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import activate, app_fixture, settings_value
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser

PAGE = "/config?focus=heartbeat.memos_max_items"
FIELD = "备忘录条数上限"
READY = """
await wait(() => document.activeElement?.getAttribute('aria-label') === '备忘录条数上限',
  'focused memo limit');
"""


def _store(tmp_path: Path, *, count: int, limit: int) -> MemoStore:
    paths = AureusPaths(tmp_path / "memo-home")
    clock = ManualClock(NOW)
    prepare_database(paths, clock)
    initial = MemoStore(paths.database_file, clock, max_items=count)
    for index in range(count):
        initial.add_memo(f"合成备忘录第{index + 1}条")
    return MemoStore(paths.database_file, clock, max_items=limit)


def test_review_before_reducing_memo_limit(tmp_path: Path, built_console: None) -> None:
    memos = _store(tmp_path, count=3, limit=3)
    with (
        app_fixture(tmp_path, memos=memos) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 390, 844) as browser,
    ):
        assert fixture.service
        path = fixture.service.paths.runtime_config_file
        with path.open("a", encoding="utf-8") as settings:
            settings.write("memos_max_items = 3\n")
        original = path.read_bytes()
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => heading('设置'), 'settings');")
        _navigate(browser, PAGE, location="/config")
        _evaluate(browser, READY)
        _evaluate(
            browser,
            """
const field = document.activeElement;
const hint = document.getElementById(field.getAttribute('aria-describedby'));
const help = field.closest('.ui-setting-row').querySelector('.ui-field-help');
const tip = help.popoverTargetElement;
if (!help.closest('.ui-setting-label').contains(hint) || !hint.getClientRects().length
    || !hint.innerText.includes('最久未更新') || !hint.innerText.includes('永久删除'))
  throw Error('备忘录上限的行内提示缺少替换或删除规则');
help.click();
await wait(() => tip.matches(':popover-open'), '备忘录上限提示');
if (!tip.innerText.includes('立即生效')) throw Error('备忘录上限缺少生效时间');
tip.querySelector('summary').click();
await wait(() => tip.querySelector('details').open, '备忘录上限参数详情');
if (!tip.matches(':popover-open') || tip.innerText.split('所有会话共用此上限').length !== 2)
  throw Error('missing or duplicate capacity warning');
help.click();
""",
        )
        settings_value(browser, FIELD, "2")
        activate(browser, "核对后保存")
        _evaluate(
            browser,
            """
const review = await wait(() => document.querySelector('dialog[open]'), 'review');
const counts = Object.fromEntries([...review.querySelectorAll('dl dt')].map(term =>
  [term.textContent, term.nextElementSibling.textContent]));
if (!review.innerText.includes('合成备忘录第1条') || review.innerText.includes('合成备忘录第2条') ||
    counts.现有 !== '3 条' || counts.保留 !== '2 条' || counts.永久删除 !== '1 条' ||
    !review.querySelector('time[datetime]'))
  throw Error('incomplete deletion preview');
""",
        )
        activate(browser, "取消")
        _evaluate(browser, "await wait(() => !document.querySelector('dialog[open]'), 'cancel');")
        assert not fixture.config_writes
        assert path.read_bytes() == original and memos.max_items == 3
        assert len(memos.list_memos()) == 3
        activate(browser, "核对后保存")
        _evaluate(browser, "await wait(() => text('合成备忘录第1条'), 'first revision');")
        memos.update_memo(1, "改过的备忘录", revision=1)
        activate(browser, "确认变更并保存")
        _evaluate(browser, "await wait(() => text('重新预览'), 'stale review');")
        assert path.read_bytes() == original and memos.max_items == 3
        assert len(memos.list_memos()) == 3
        activate(browser, "核对后保存")
        _evaluate(browser, "await wait(() => text('改过的备忘录'), 'new revision');")
        path.write_bytes(original.replace(b"memos_max_items = 3", b"memos_max_items = 4"))
        activate(browser, "确认变更并保存")
        _evaluate(
            browser,
            "await wait(() => text('重新预览') && button('核对后保存'), 'stale limit');",
        )
        assert memos.max_items == 3 and len(memos.list_memos()) == 3
        activate(browser, "核对后保存")
        _evaluate(browser, "await wait(() => text('文件已保存 4 条'), 'new limit');")
        activate(browser, "确认变更并保存")
        _evaluate(browser, "await wait(() => text('已删除 1 条备忘录'), 'save');")
        assert len(fixture.config_writes) == 3
        snapshots = {request["memo_capacity_snapshot"] for _, request in fixture.config_writes}
        assert all(snapshots) and len(snapshots) == 3
        assert fixture.config_writes[-1][1]["expected"] == {"heartbeat.memos_max_items": 4}
        assert memos.max_items == 2 and [memo.id for memo in memos.list_memos()] == [3, 2]


def test_incomplete_cleanup_requires_another_review(tmp_path: Path, built_console: None) -> None:
    memos = _store(tmp_path, count=3, limit=3)
    database = AureusPaths(tmp_path / "memo-home").database_file
    with write_transaction(database, operation="test.interrupt_cleanup") as connection:
        connection.execute(
            "CREATE TRIGGER interrupt_cleanup BEFORE DELETE ON memos "
            "BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
        )
    with (
        app_fixture(tmp_path, memos=memos) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        assert fixture.service
        with fixture.service.paths.runtime_config_file.open("a", encoding="utf-8") as settings:
            settings.write("memos_max_items = 3\n")
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => heading('设置'), 'settings');")
        _navigate(browser, PAGE, location="/config")
        _evaluate(browser, READY)
        settings_value(browser, FIELD, "2")
        activate(browser, "核对后保存")
        activate(browser, "确认变更并保存")
        _evaluate(
            browser,
            """
await wait(() => text('上限已保存为 2 条，当前生效 2 条') && text('保留全部条目')
  && button('预览超额备忘录'), 'incomplete cleanup');
if (text('未保存，草稿已保留') || text('已删除 1 条备忘录'))
  throw Error('incorrect commit receipt');
""",
        )
        assert memos.max_items == 2 and len(memos.list_memos()) == 3
        assert len(fixture.config_writes) == 1
        with write_transaction(database, operation="test.resume_cleanup") as connection:
            connection.execute("DROP TRIGGER interrupt_cleanup")
        activate(browser, "预览超额备忘录")
        with patch.object(MemoStore, "apply_capacity", side_effect=sqlite3.OperationalError()):
            activate(browser, "确认删除清单中的备忘录")
            _evaluate(
                browser,
                "await wait(() => text('暂时无法读取备忘录') && "
                "!document.querySelector('dialog[open]'), 'visible cleanup error');",
            )
        assert len(memos.list_memos()) == 3
        activate(browser, "预览超额备忘录")
        activate(browser, "确认删除清单中的备忘录")
        _evaluate(
            browser,
            "await wait(() => text('已删除 1 条备忘录') && !text('清理失败'), 'cleaned');",
        )
        assert len(memos.list_memos()) == 2 and len(fixture.config_writes) == 3


@pytest.mark.parametrize("scope", ["field", "protected", "cleanup", "revoked"])
def test_review_memo_defaults_and_current_overflow(
    tmp_path: Path, built_console: None, scope: str
) -> None:
    limit = 20 if scope == "cleanup" else 25
    memos = _store(tmp_path, count=21, limit=limit)
    with (
        app_fixture(tmp_path, memos=memos) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        assert fixture.service
        with fixture.service.paths.runtime_config_file.open("a", encoding="utf-8") as settings:
            settings.write(f"memos_max_items = {limit}\n")
        _login_to(browser, "/config")
        _evaluate(browser, "await wait(() => heading('设置'), 'settings');")
        _navigate(browser, PAGE, location="/config")
        _evaluate(browser, READY)
        if scope == "protected":
            activate(browser, "高级设置")
            activate(browser, "恢复受保护设置")
            confirm = "确认恢复这些设置"
        elif scope in {"field", "revoked"}:
            activate(browser, "恢复备忘录条数上限默认值")
            confirm = "确认恢复"
        else:
            activate(browser, "预览超额备忘录")
            confirm = "确认删除清单中的备忘录"
        _evaluate(browser, "await wait(() => text('合成备忘录第1条'), 'reviewed memo');")
        assert not fixture.config_writes and len(memos.list_memos()) == 21
        if scope != "cleanup":
            _evaluate(
                browser,
                "const field = document.querySelector('dialog[open] input[type=password]');"
                f"field.value = {json.dumps(GOOD)};",
            )
        if scope == "revoked":
            with fixture.expire_on_restore("heartbeat.memos_max_items"):
                activate(browser, confirm)
                _evaluate(
                    browser,
                    "await wait(() => location.pathname === '/auth' && !text('合成备忘录第1条'),"
                    "'revoke memo review access');",
                )
            assert memos.max_items == 25 and len(memos.list_memos()) == 21
            return
        activate(browser, confirm)
        _evaluate(browser, "await wait(() => text('已删除 1 条备忘录'), 'confirmed');")
        assert len(fixture.config_writes) == 1
        endpoint, body = fixture.config_writes[0]
        assert body["memo_capacity_snapshot"]
        if scope == "cleanup":
            assert endpoint == "/api/config"
            assert body["changes"] == {"heartbeat": {"memos_max_items": 20}}
            assert browser.evaluate("document.body.innerText.includes('设置没有变化')")
        elif scope == "field":
            assert endpoint == "/api/config/restore-default"
            assert body["expected"] == {"heartbeat.memos_max_items": 25}
        else:
            assert endpoint == "/api/config/restore-defaults"
            assert body["protected"] and body["snapshot"]
        assert memos.max_items == 20
        assert [memo.id for memo in memos.list_memos()] == list(range(21, 1, -1))
