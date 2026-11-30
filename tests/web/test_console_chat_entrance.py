"""首屏扫描晚于历史翻页时，已读消息不能再被当作入场目标。"""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_chat import _chat_service, _open_chat

pytestmark = pytest.mark.browser


def test_chat_paging_before_first_frame_preserves_reading_position(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const frames = new Map();
const requestFrame = window.requestAnimationFrame.bind(window);
const cancelFrame = window.cancelAnimationFrame.bind(window);
window.requestAnimationFrame = callback => {
  const id = requestFrame(time => {
    if (window.holdFirstFrame) return;
    frames.delete(id); callback(time);
  });
  frames.set(id, callback); return id;
};
window.cancelAnimationFrame = id => { frames.delete(id); cancelFrame(id); };
window.holdFirstFrame = true;
window.releaseFrames = () => {
  window.holdFirstFrame = false;
  for (const [id, callback] of Array.from(frames)) {
    frames.delete(id); cancelFrame(id); callback(performance.now());
  }
};
""",
        )
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
const log = document.querySelector('.console-chat-log');
log.scrollTop = 0; log.dispatchEvent(new Event('scroll'));
const row = chatRows()[0];
const position = () => row.getBoundingClientRect().top - log.getBoundingClientRect().top;
const before = position();
button('更早的消息').click();
await wait(() => text('合成历史 00'), '早期消息');
releaseFrames();
if (Math.abs(position() - before) > 1) throw Error(`阅读锚点漂移 ${position() - before}px`);
""",
        )
