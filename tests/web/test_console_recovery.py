"""J12. Authenticated recovery, maintenance and partial delivery from synthetic records."""

from pathlib import Path

import pytest

from aureus.common import ManualClock
from aureus.core.cognitive_layer import CognitiveState
from aureus.core.crash_report import write_crash_summary
from aureus.timeline import ActorType
from tests.web.settings_console_target import settings_bundle as settings_bundle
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


@pytest.mark.parametrize("width", [375, 1440])
def test_j12_recovery_ack_and_maintenance_pause(
    tmp_path: Path, built_console: None, width: int
) -> None:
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
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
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
await wait(() => document.querySelector('.ui-outcome-title')?.innerText === '部分送达' &&
  text('synthetic-work'), 'partial delivery summary');
const calls = document.querySelector('[aria-label="调用阶段"]');
if (calls.querySelector('.ui-stage-row') || calls.textContent.includes('2/3') ||
    /confirmed|failed|question/.test(calls.textContent))
  throw Error('delivery-only rounds should show the outcome without individual receipts');
await wait(() => text('上次运行异常退出') && text('RuntimeError') && text('runtime.log'), 'notice');
if (text('private-directory') || text('private exception message')) throw Error('raw data');
const original = window.fetch;
window.acknowledgements = 0;
const current = await wait(() =>
  document.querySelector('article[aria-label="运行状态"] dl'), 'task');
const action = await wait(() => {
  const target = button('我知道了');
  return target && !target.closest('[inert]') && target;
}, 'interactive acknowledgement');
// Measure after route entry and font loading so only acknowledgement can move the task.
await document.fonts.ready;
const top = current.getBoundingClientRect().top;
action.focus({preventScroll:true});
if (document.activeElement !== action) throw Error('cannot focus acknowledgement');
window.fetch = async (url, options) => {
  if (String(url).includes('/api/crash/ack')) {
    if (++acknowledgements === 1) {
      await new Promise(resolve => window.releaseAck = resolve);
      return Response.json({detail:'synthetic failure'}, {status:503});
    }
    if (acknowledgements === 2) {
      await new Promise(resolve => window.releaseMissing = resolve);
      return Response.json({ok:false});
    }
  }
  return original(url, options);
};
action.click();
await wait(() => window.releaseAck && action.getAttribute('aria-busy') === 'true', 'pending');
action.click();
if (acknowledgements !== 1) throw Error('duplicate ack');
if (document.activeElement !== action) throw Error('lost focus during acknowledgement');
releaseAck();
await wait(() => text('确认失败') && button('我知道了'), 'retain on failure');
if (Math.abs(current.getBoundingClientRect().top - top) > 1 || document.activeElement !== action ||
    !text('runtime.log') || document.querySelector('dialog[open]'))
  throw Error('failure shifted, replaced or obscured content');
action.click();
await wait(() => window.releaseMissing && action.getAttribute('aria-busy') === 'true',
  'wait for the second request before inspecting its result');
releaseMissing();
await wait(() => acknowledgements === 2 && text('确认失败') &&
  action.getAttribute('aria-busy') === 'false', 'retain after missing confirmation');
""",
        )
        assert report.exists()
        _evaluate(
            browser,
            """
button('我知道了').click();
await wait(() => !text('上次运行异常退出'), 'dismiss');
if (acknowledgements !== 3) throw Error('unexpected acknowledgement count');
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
