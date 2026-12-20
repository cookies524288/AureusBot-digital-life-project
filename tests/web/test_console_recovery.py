"""J12. Authenticated recovery, maintenance and partial delivery from synthetic records."""

from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.core.cognitive_layer import CognitiveState
from aureus.core.crash_report import write_crash_summary
from aureus.timeline import ActorType
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser


def test_j12_recovery_ack_and_maintenance_pause(tmp_path: Path, built_console: None) -> None:
    report = tmp_path / "synthetic-crash.json"
    write_crash_summary(
        report,
        clock=ManualClock(NOW),
        exception=RuntimeError("private exception message"),
        task_name="synthetic-worker",
        log_file=tmp_path / "private-directory" / "runtime.log",
    )
    with (
        _console_service(tmp_path, ready_password=True, crash_summary_path=report) as service,
        _console_browser(tmp_path / "browser", service.origin, 390, 844) as browser,
    ):
        service.heartbeat.cognitive_state = CognitiveState(current_task="synthetic-work")
        service.heartbeat.is_thinking = True
        incoming = service.timeline.append("message", "question", ActorType.USER)
        for part in (1, 2, 3):
            service.timeline.append(
                "reply_delivery_failed" if part == 3 else "reply_delivered",
                "failed" if part == 3 else "confirmed",
                ActorType.ME,
                metadata={
                    "round_id": incoming.id,
                    "reply_id": 100,
                    "segment": part,
                    "segment_total": 3,
                },
            )
        _navigate(browser, "/overview")
        _wait_head(browser, "登录 Aureus")
        assert not browser.evaluate("document.body.innerText.includes('synthetic-worker')")
        _form(browser, GOOD)
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
await wait(() => text('部分送达（已送达 2/3，失败 1）') && text('synthetic-work'), 'flow');
await wait(() => text('上次运行异常退出') && text('RuntimeError') && text('runtime.log'), 'notice');
if (text('private-directory') || text('private exception message')) throw Error('raw data');
const original = window.fetch;
window.fetch = async (url, options) => {
  if (String(url).includes('/api/crash/ack')) {
    window.fetch = original;
    return Response.json({detail:'synthetic failure'}, {status:503});
  }
  return original(url, options);
};
button('我知道了').click();
await wait(() => text('确认失败') && button('我知道了'), 'retain on failure');
""",
        )
        assert report.exists()
        _evaluate(
            browser,
            """
button('我知道了').click();
await wait(() => !text('上次运行异常退出'), 'dismiss');
const response = await fetch('/api/power/stop', {method:'POST'});
if (!response.ok) throw Error('pause missing');
""",
        )
        assert not report.exists() and not service.shutdown_requested.is_set()
        for path, title in (("/monitor", "观察"), ("/overview", "总览")):
            _navigate(browser, path)
            _wait_head(browser, title)
            _evaluate(
                browser,
                """
await wait(() => text('维护暂停中'), 'paused');
if (text('上次运行异常退出') || text('synthetic-work') || text('已关机'))
  throw Error('stale session or task');
""",
            )
