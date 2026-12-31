"""首屏扫描晚于历史翻页时，已读消息不能再被当作入场目标。"""

from pathlib import Path

import pytest

from aureus.channels import WEB_USER_ID
from aureus.heartbeat import MessageKind, OutgoingMessage
from aureus.timeline import ActorType, VisibilityScope
from tests.web.test_console_browser import _console_browser, _evaluate, _set_motion_preference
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
        _set_motion_preference(browser, reduced=False)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const frames = new Map();
const requestFrame = window.requestAnimationFrame.bind(window);
const cancelFrame = window.cancelAnimationFrame.bind(window);
// Hold the startup transition as well as the history layout frames.
sessionStorage.setItem('aureus-startup-pending', '1');
const pendingRouteStyle = document.createElement('style');
pendingRouteStyle.textContent =
  '.startup-upper { animation-delay: 30s !important; }';
document.addEventListener('DOMContentLoaded', () => document.head.append(pendingRouteStyle),
  {once: true});
window.requestAnimationFrame = callback => {
  const id = requestFrame(time => {
    if (window.holdFirstFrame) return;
    frames.delete(id); callback(time);
  });
  frames.set(id, callback); return id;
};
window.cancelAnimationFrame = id => { frames.delete(id); cancelFrame(id); };
window.holdFirstFrame = true;
window.advanceFrame = () => {
  const time = performance.now();
  for (const id of Array.from(frames.keys())) {
    const callback = frames.get(id);
    if (!callback) continue;
    frames.delete(id); cancelFrame(id); callback(time);
  }
};
window.releaseFrames = () => {
  pendingRouteStyle.remove();
  window.holdFirstFrame = false;
  window.advanceFrame();
};
""",
        )
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
const log = document.querySelector('.ui-toolbar-body[aria-label=私聊消息]');
const route = log.closest('.console-route');
const waiting = () => route.inert && route.hasAttribute('data-route-waiting');
if (!waiting() || text('合成历史 00')) throw Error('首屏状态不符');
log.scrollTop = 0; log.dispatchEvent(new Event('scroll'));
advanceFrame();
const older = await wait(() => button('更早的消息'), '翻顶出现更早消息入口');
if (!waiting()) throw Error('翻页前入场提前开始');
const row = chatRows()[0];
const position = () => row.getBoundingClientRect().top - log.getBoundingClientRect().top;
const before = position();
older.click();
await wait(() => text('合成历史 00'), '早期消息');
if (!waiting()) throw Error('翻页完成前入场提前开始');
releaseFrames();
await wait(() => !route.inert && !route.hasAttribute('data-route-waiting'), '聊天入场完成');
if (!log.contains(row) || !row.getClientRects().length) throw Error('阅读锚点已失效');
if (Math.abs(position() - before) > 1) throw Error(`阅读锚点漂移 ${position() - before}px`);
window.reading = {row, log, position, before, reads:chatControl.requests.length};
""",
        )
        reply = "合成翻页时收到的回复"
        service.timeline.append(
            "reply_delivered",
            reply,
            ActorType.ME,
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "reply_id": 666, "segment": 0},
        )
        service.channel.show(
            OutgoingMessage(
                channel="web",
                recipient_id=WEB_USER_ID,
                content=reply,
                kind=MessageKind.REPLY,
                sender_name="合成称呼",
                timeline_id=666,
                reply_segment=0,
                visibility=VisibilityScope.USER_ONLY,
            )
        )
        _evaluate(
            browser,
            """
const {row, log, position, before, reads} = reading;
const reply = '合成翻页时收到的回复';
await wait(() => chatControl.processed.some(frame => frame.content === reply), 'live reply');
await new Promise(requestAnimationFrame);
if (chatRows(reply).length || reads !== chatControl.requests.length ||
    !log.contains(row) || Math.abs(position() - before) > 1 ||
    log.getAnimations({subtree:true}).length)
  throw Error('late reply animated or displaced scrolled history');
button('返回最新消息').click();
await wait(() => !button('返回最新消息') && chatRows(reply).length === 1,
  'exactly one copy after explicit return');
await new Promise(requestAnimationFrame);
// 工具行收起时阅读区会平移并展开。首帧和整个过渡期间，消息本身都不能重播。
await wait(() => {
  const feed = log.querySelector('.ui-message-feed');
  if (!feed) throw Error('返回最新后缺少消息列表');
  if (feed.getAnimations({subtree: true}).length) throw Error('返回最新后消息入场动画重播');
  if (document.activeElement !== log) throw Error('返回最新后阅读区失去焦点');
  const bottom = log.scrollHeight - log.scrollTop - log.clientHeight;
  if (Math.abs(bottom) > 1) throw Error(`返回最新后距底部 ${bottom}px`);
  const copies = chatRows(reply).length;
  if (copies !== 1) throw Error(`返回最新后迟到回复显示了 ${copies} 次`);
  return !log.getAnimations().length;
}, '返回最新后阅读区布局动画未结束');
if (log.getAnimations({subtree: true}).length) throw Error('返回最新后阅读区仍有残留动画');
""",
        )
