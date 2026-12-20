"""R46. Exercise confirmation and draft isolation in the synthetic browser console."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_inbox_candidate_browser import activate, app_fixture, settings_value
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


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
        _navigate(browser, "/config")
        _form(browser, GOOD)
        activate(browser, "安全")
        reset = "恢复每分钟调用上限默认值"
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
        for tab, label in (("安全", reset), ("网页", "恢复登录有效期（天）默认值")):
            if tab != "安全":
                activate(browser, tab)
            activate(browser, label)
            assert browser.evaluate("document.querySelector('dialog[open] input').value === ''")
            settings_value(browser, "当前网页密码", GOOD)
            activate(browser, "确认恢复")
            _evaluate(
                browser,
                "await wait(() => text('已恢复默认，与当前运行值一致。') && "
                "!document.querySelector('input[type=password]'), 'reset applied');",
            )
        assert len(fixture.config_writes) == 3
        assert fixture.service.read_runtime()[1].safety.max_calls_per_minute is None
        assert (
            fixture.service.read_runtime()[1].web.session_days
            == fixture.service.runtime.web.session_days
        )

        activate(browser, "时间")
        settings_value(browser, "时区", "")
        activate(browser, "心跳与回复")
        activate(browser, "恢复自主翻阅条数上限默认值")
        assert not browser.evaluate("!!document.querySelector('dialog[open] input')")
        activate(browser, "确认恢复")
        _evaluate(
            browser, "await wait(() => text('已恢复默认') && text('改了 1 项'), 'draft retained');"
        )
        assert fixture.config_writes[-1][1] == {"field": "heartbeat.inbox_read_limit"}
        activate(browser, "保存")
        _evaluate(browser, "await wait(() => text('配置已保存（改了 1 项）'), 'unset timezone');")
        assert fixture.config_writes[-1][1] == {"changes": {"time": {"timezone": None}}}
        assert not fixture.service.restart_required
