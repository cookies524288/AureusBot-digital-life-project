"""独立合成 HTTP/WS 与真实新壳的私聊合同。"""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest
import uvicorn

from aureus.channels import WEB_USER_ID, WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat import MessageKind, OutgoingMessage, Perception
from aureus.heartbeat.live import LiveEventHub
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import Browser, start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser


class ChatHeartbeat(FakeHeartbeat):
    def __init__(self, timeline: TimelineDatabase) -> None:
        super().__init__()
        self.timeline = timeline
        self.received: list[Perception] = []

    def submit(self, perception: Perception) -> bool:
        self.received.append(perception)
        if perception.content == "合成拒绝":
            return False
        self.timeline.append(
            "message",
            perception.content,
            ActorType.USER,
            visibility=VisibilityScope.USER_ONLY,
            metadata={"channel": "web", "source_message_id": perception.source_message_id},
        )
        return True


@dataclass
class ChatService:
    origin: str
    sessions: SessionStore
    timeline: TimelineDatabase
    heartbeat: ChatHeartbeat
    channel: WebChannel


@contextmanager
def _chat_service(tmp_path: Path, *, incremental_updates: bool = False) -> Iterator[ChatService]:
    config = WebConfig(incremental_updates_enabled=incremental_updates)
    clock = ManualClock(NOW)
    database = tmp_path / "synthetic-chat.db"
    passwords = PasswordStore(tmp_path / "synthetic-chat.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    sessions.open()
    timeline.open()
    heartbeat = ChatHeartbeat(timeline)
    channel = WebChannel(heartbeat)
    try:
        for index in range(65):
            timeline.append(
                "message",
                f"合成历史 {index:02}",
                ActorType.USER,
                visibility=VisibilityScope.USER_ONLY,
                metadata={"channel": "web"},
            )
        app = build_web_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            channel=channel,
            heartbeat=heartbeat,
            clock=clock,
            live_hub=LiveEventHub(),
            stores=WebStoreDeps(
                session_store=sessions,
                timeline_db=timeline,
            ),
        )
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield ChatService(origin, sessions, timeline, heartbeat, channel)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        sessions.close()
        timeline.close()


CONTROL = """
const NativeSocket = window.WebSocket;
const control = window.chatControl = {
  sockets: [], sends: [], frames: [], processed: [], held: [], hold: false, disconnect: false,
  requests: [], historyHeld: [], holdHistory: false, forbid: false, fail: false,
  release() { for (const callback of this.held.splice(0)) callback(); }
};
window.WebSocket = class extends NativeSocket {
  constructor(...args) { super(...args); control.sockets.push(this); }
  send(raw) { control.sends.push(JSON.parse(raw)); super.send(raw); }
  set onmessage(handler) {
    super.onmessage = event => {
      const frame = JSON.parse(event.data);
      control.frames.push(frame);
      if (control.hold && ['accepted', 'error'].includes(frame.type)) {
        control.held.push(() => { handler.call(this, event); control.processed.push(frame); });
        if (control.disconnect) this.close();
      } else { handler.call(this, event); control.processed.push(frame); }
    };
  }
};
const nativeFetch = window.fetch;
window.fetch = async (input, init) => {
  const url = new URL(input, location.href);
  if (url.pathname === '/api/history') {
    control.requests.push(url.search);
    if (control.forbid) return Response.json({detail:'合成撤权'}, {status:403});
    if (control.fail) return Response.json({detail:'合成暂不可读'}, {status:503});
    const response = await nativeFetch(input, init);
    if (!control.holdHistory || !response.ok) return response;
    const body = await response.json();
    const rows = Array.isArray(body) ? body : body.entries ?? [];
    init.signal?.throwIfAborted();
    return new Promise((resolve, reject) => {
      const held = {
        rows: rows.map(row => ({key: row.delivery_key ?? row.message_key ?? `record:${row.id}`,
          who: row.who, contentLength: row.content?.length ?? 0})),
        deliver: () => resolve(Response.json(body, {status: response.status}))
      };
      control.historyHeld.push(held);
      init.signal?.addEventListener('abort', () => {
        control.historyHeld = control.historyHeld.filter(item => item !== held);
        reject(init.signal.reason);
      }, {once:true});
    });
  }
  return nativeFetch(input, init);
};
window.chatHistoryRows = key => chatControl.historyHeld
  .flatMap(item => item.rows).filter(row => row.key === key);
window.releaseHistory = key => {
  const held = chatControl.historyHeld.find(item => item.rows.some(row => row.key === key));
  if (!held?.deliver) throw Error('缺少目标消息历史屏障');
  held.deliver();
};
window.chatDraft = text => {
  const field = document.getElementById('console-chat-text');
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(field, text);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
window.chatRows = text => [...document.querySelectorAll('[data-message-key]')]
  .filter(row => text === undefined || row.innerText.includes(text));
window.draftValue = () => document.getElementById('console-chat-text').value;
window.sendButton = () =>
  document.querySelector('.ui-composer button[type=submit][aria-label=发送]');
window.latestMixedRequest = () => {
  const params = new URLSearchParams(chatControl.requests.at(-1));
  return params.get('limit') === '50' && params.get('include_inbox') === 'true' &&
    !['before_id', 'since_id', 'before_inbox_id'].some(key => params.has(key));
};
"""


def _open_chat(browser: Browser, origin: str) -> None:
    with httpx.Client(base_url=origin, trust_env=False) as client:
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
    browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
    _navigate(browser, "/#chat", location="/chat")
    _evaluate(
        browser,
        "await wait(() => heading('私聊') && text('合成历史 64') && "
        "document.querySelector('[data-connected=true]'), '私聊初读');",
    )


@pytest.mark.parametrize(("width", "height"), [(1560, 955), (390, 844)])
def test_console_chat_composer_actions(
    tmp_path: Path, built_console: None, width: int, height: int
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
await document.fonts.ready;
const field = document.getElementById('console-chat-text');
const form = field.form;
const add = form.querySelector('button[type=button][aria-label=添加]:enabled');
const send = sendButton();
if (!add || !send?.disabled || !add.querySelector('svg') || !send.querySelector('svg') ||
    send.innerText.trim()) throw Error('Expected plus and icon-only send controls');
const sample = document.createElement('span');
sample.hidden = true;
sample.style.cssText = 'background: var(--surface); box-shadow: var(--shadow-card);' +
  'color: var(--chat-send-bg); border: 1px solid var(--bg)';
form.append(sample);
const {backgroundColor, boxShadow, color, borderColor} = getComputedStyle(sample);
sample.remove();
const check = () => {
  const frame = form.getBoundingClientRect();
  const draft = field.getBoundingClientRect();
  const left = add.getBoundingClientRect();
  const right = send.getBoundingClientRect();
  const css = getComputedStyle(form);
  const radius = parseFloat(css.borderBottomRightRadius);
  const centerY = right.top + right.height / 2;
  // 两个圆钮各向内收 2px，扩展命中区仍贴合外框。
  const inset = 2;
  if (left.top < draft.bottom || left.top + left.height / 2 !== centerY ||
      left.left !== draft.left + inset || right.right !== draft.right - inset ||
      frame.bottom > innerHeight)
    throw Error('Actions are not on opposite ends below the draft');
  if (right.height !== 36 || right.width !== 36 || left.height !== 36 || left.width !== 36 ||
      send.querySelector('svg').clientWidth !== 20 || add.querySelector('svg').clientWidth !== 24 ||
      parseFloat(getComputedStyle(send).borderRadius) < right.width / 2 ||
      frame.right - right.right !== 12 + inset || frame.bottom - right.bottom !== 12 ||
      left.left - frame.left !== 12 + inset || frame.bottom - left.bottom !== 12 ||
      frame.right - right.left - right.width / 2 !== radius + inset ||
      frame.bottom - centerY !== radius)
    throw Error('圆钮与输入框圆角间距不符');
  if (getComputedStyle(send.querySelector('[data-button-face]')).backgroundColor !== color ||
      getComputedStyle(send.querySelector('svg')).color !== borderColor)
    throw Error('发送按钮应使用中性底色和纸面色图标');
  const input = getComputedStyle(field);
  if (!backgroundColor.startsWith('rgb(') || css.backgroundColor !== backgroundColor ||
      css.backgroundImage !== 'none' || boxShadow === 'none' || css.boxShadow !== boxShadow ||
      css.outlineStyle !== 'none' || input.backgroundColor !== 'rgba(0, 0, 0, 0)' ||
      input.backgroundImage !== 'none' || input.boxShadow !== 'none' ||
      input.outlineStyle !== 'none')
    throw Error('Unexpected composer surface, shadow or outline');
  if (!send.disabled) {
    const size = innerWidth <= 820 ? 44 : 36;
    const offsets = Array.from({length: size + 8}, (_, index) => index + 0.5);
    for (const [target, edge, direction] of [[add, frame.left, 1], [send, frame.right, -1]]) {
      const x = edge + direction * radius;
      const hit = (x, y) => target.contains(document.elementFromPoint(x, y));
      if (offsets.filter(d => hit(edge + direction * d, centerY)).length < size ||
          offsets.filter(d => hit(x, frame.bottom - d)).length < size)
        throw Error('Composer hit target shrank with the visible button');
      if (target.contains(document.elementFromPoint(x, draft.bottom - 1)))
        throw Error('Composer action overlaps the draft');
    }
  }
};
check();
const empty = field.clientHeight;
field.focus();
chatDraft('测试一行'.repeat(300));
await wait(() => !send.disabled && field.clientHeight > empty &&
  field.scrollHeight > field.clientHeight, 'Growing draft');
await wait(() => !document.getElementById('startup-shell') && !form.closest('[inert]'), 'Ready');
check();
add.click();
await sleep(50);
if (chatControl.sends.length || draftValue() !== '测试一行'.repeat(300) ||
    document.querySelector('dialog[open], [role=menu]')) throw Error('Plus changed the draft');
chatDraft('');
await wait(() => send.disabled && field.clientHeight === empty, 'Cleared draft');
check();
""",
        )


@pytest.mark.parametrize("native", [True, False], ids=["native", "measured"])
def test_console_chat_draft_reflows_on_resize(
    tmp_path: Path, built_console: None, native: bool
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        if not native:
            browser.command(
                "Page.addScriptToEvaluateOnNewDocument",
                source="""
const supports = CSS.supports.bind(CSS);
CSS.supports = (...args) => args[0] !== 'field-sizing' && supports(...args);
""",
            )
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
await document.fonts.ready;
const field = document.getElementById('console-chat-text');
if (!CSS.supports('field-sizing', 'content')) field.style.fieldSizing = 'fixed';
window.emptyDraftHeight = field.clientHeight;
chatDraft('中文测试'.repeat(13));
await wait(() => draftValue().length === 52, 'Enter a fixed draft');
""",
        )
        assert (
            browser.evaluate("!document.querySelector('.ui-composer textarea').style.height")
            is native
        )
        for width in (390, 1280):
            browser.command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=800,
                deviceScaleFactor=1,
                mobile=False,
            )
            _evaluate(
                browser,
                """
const field = document.getElementById('console-chat-text');
await wait(() => (innerWidth === 390 ? field.clientHeight > emptyDraftHeight
  : field.clientHeight === emptyDraftHeight) && field.scrollHeight <= field.clientHeight + 1,
  'Reflow the draft without typing');
if (draftValue() !== '中文测试'.repeat(13) || chatControl.sends.length)
  throw Error('Resizing edited or sent the draft');
""",
            )


@pytest.mark.parametrize(("width", "height", "dark"), [(1280, 800, False), (390, 844, True)])
def test_console_chat_history_drafts_receipts_and_layout(
    tmp_path: Path,
    built_console: None,
    width: int,
    height: int,
    dark: bool,
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, height) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser, f"document.documentElement.dataset.theme = {'dark' if dark else 'light'!r};"
        )
        _evaluate(
            browser,
            """
if (text('合成历史 00')) throw Error('首屏超过50条');
const log = document.querySelector('.ui-toolbar-body[aria-label=私聊消息]');
const input = document.getElementById('console-chat-text');
const frame = input.form;
const last = chatRows().at(-1);
await wait(() => !document.getElementById('startup-shell') && !frame.closest('[inert]'), 'Ready');
const atEnd = () => {
  const gap = frame.getBoundingClientRect().top - last.getBoundingClientRect().bottom;
  return gap >= 10 && gap <= 14 && log.scrollTop + log.clientHeight >= log.scrollHeight - 1;
};
await wait(atEnd, 'Last row clears the floating draft without idle feedback space');
const edge = log.parentElement;
const box = frame.getBoundingClientRect();
const viewport = log.getBoundingClientRect();
// 正文隐藏原生滚动条时，由同级轨道接收拖动。阴影可以外扩，页面不能横向滚动。
const separate = getComputedStyle(log).scrollbarWidth === 'none';
const owner = separate ? edge.querySelector(':scope > [data-edge-rail]') : log;
if (!owner || owner.hidden || log.hasAttribute('data-edge-owner') !== separate)
  throw Error('私聊滚动条归属错误');
const range = node => node.scrollHeight - node.clientHeight;
const aligned = () => Math.abs(range(owner) - range(log)) <= 1 &&
  Math.abs(owner.scrollTop - log.scrollTop) <= 1;
await wait(aligned, '私聊滚动条与正文初始范围或位置不同步');
const track = owner.getBoundingClientRect();
const gutter = track.width - owner.clientWidth;
if (gutter <= 0 || track.right - gutter < box.right - 1 ||
    document.elementFromPoint(track.right - gutter / 2, box.bottom - 12) !== owner)
  throw Error('私聊输入框遮挡滚动条或轨道无法命中');
const route = log.closest('.console-route');
if (track.right > innerWidth || track.left < 0 || track.top < 0 || track.bottom > innerHeight ||
    log.scrollWidth > log.clientWidth || route.scrollWidth > route.clientWidth ||
    document.documentElement.scrollWidth > innerWidth)
  throw Error('私聊轨道超出页面或出现横向溢出');
if (viewport.bottom < box.bottom - 1 ||
    getComputedStyle(frame.parentElement).backgroundColor !== 'rgba(0, 0, 0, 0)')
  throw Error('Message viewport ends before composer or footer has a backing');
log.scrollTop -= box.height / 2;
await wait(() => log.hasAttribute('data-scroll-below') && log.hasAttribute('data-scrolled') &&
  aligned(), '翻阅历史时滚动条与正文未同步');
const checkCorners = () => {
  const {left, right, top, bottom} = frame.getBoundingClientRect();
  for (const x of [left + 3, right - 3]) {
    if (!document.elementsFromPoint(x, top + 3).includes(log) ||
        document.elementsFromPoint(x, bottom - 3).includes(log))
      throw Error(`History must reach only the upper composer corners at x=${x}`);
  }
};
checkCorners();
const row = last.getBoundingClientRect();
const under = document.elementFromPoint(row.left + row.width / 2, row.top + row.height / 2);
if (row.bottom <= box.top || !frame.contains(under) ||
    getComputedStyle(edge, '::before').content === 'none' ||
    getComputedStyle(edge, '::after').display !== 'none')
  throw Error('History must scroll behind composer with only the upper fade');
log.scrollTop = log.scrollHeight;
await new Promise(requestAnimationFrame);
await new Promise(requestAnimationFrame);
await wait(() => atEnd() && aligned(), '返回底部时滚动条与正文未同步');
if (input.scrollHeight > input.clientHeight + 1 ||
    !document.getElementById(input.getAttribute('aria-describedby')).textContent.includes('Shift+Enter'))
  throw Error('composer prompt wraps or keyboard hint missing');
const emptyHeight = input.clientHeight;
chatDraft('输入长消息'.repeat(200)); await sleep(100);
for (const flags of [{isComposing:true}, {shiftKey:true}]) {
  input.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', bubbles:true, ...flags}));
}
if (chatControl.sends.length || input.scrollHeight <= input.clientHeight || !atEnd())
  throw Error('long composing draft obscured the conversation or sent early');
checkCorners();
chatDraft(''); await sleep(100);
if (input.clientHeight !== emptyHeight || !atEnd())
  throw Error('The cleared draft did not shrink or track the last message');
log.scrollTop = 0; log.dispatchEvent(new Event('scroll'));
const first = chatRows()[0];
const key = first.dataset.messageKey;
const offset = first.getBoundingClientRect().top - log.getBoundingClientRect().top;
await wait(() => button('更早的消息'), '翻顶出现更早消息入口');
button('更早的消息').click();
await wait(() => text('合成历史 00'), '历史前页');
const restored = chatRows().find(row => row.dataset.messageKey === key);
const newOffset = restored.getBoundingClientRect().top - log.getBoundingClientRect().top;
if (Math.abs(newOffset - offset) > 3) throw Error('翻页锚点跳动');
if (!document.querySelector('button[type=submit]').disabled) throw Error('历史阅读仍可发送');
button('返回最新消息').click();
await wait(() => !text('合成历史 00'), '返回完整最新页');
chatDraft('离页草稿'); await sleep(16);
link('/overview').click(); await wait(() => heading('总览'), '离开私聊');
link('/chat').click(); await wait(() => heading('私聊'), '返回私聊');
if (draftValue() !== '离页草稿') throw Error('离页草稿丢失');
chatControl.hold = true;
chatDraft('合成等待确认'); await sleep(16); sendButton().click();
await wait(() => chatControl.held.length === 1, '真实accepted未到');
if (chatRows('合成等待确认').length) throw Error('收到回执前伪造气泡');
chatDraft('下一条草稿'); await sleep(16);
link('/overview').click(); await wait(() => heading('总览'), '等待确认时离页');
chatControl.release(); chatControl.hold = false;
link('/chat').click();
await wait(() => heading('私聊') && chatRows('合成等待确认').length, '离页回执丢失');
if (draftValue() !== '下一条草稿') throw Error('回执清除了新草稿');
await sleep(350);
if (chatRows('合成等待确认').length !== 1) throw Error('历史/回执重复');
const bubble = chatRows('合成等待确认')[0].querySelector('.ui-message-bubble');
const paint = getComputedStyle(bubble);
const paper = getComputedStyle(document.querySelector('.ui-composer'));
const ink = document.createElement('span');
ink.hidden = true;
ink.style.color = 'var(--text)';
bubble.append(ink);
const expectedInk = getComputedStyle(ink).color;
ink.remove();
const corners = ['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'];
if (paint.backgroundColor !== paper.backgroundColor || paint.color !== expectedInk ||
    paint.borderColor !== paper.borderColor || paint.boxShadow !== paper.boxShadow ||
    corners.some(side => parseFloat(paint['border' + side + 'Radius']) < bubble.offsetHeight / 2))
  throw Error('Outgoing text must use a rounded paper capsule');
const compose = document.querySelector('.ui-composer').getBoundingClientRect();
if (compose.right > innerWidth + 1 || compose.bottom > innerHeight + 1) {
  throw Error(`输入框超屏 ${JSON.stringify(compose)}`);
}
if (chatControl.sockets.length !== 1) throw Error('切页打开了第二条WS');
""",
        )
        assert len(service.heartbeat.received) == 1
        browser.command("Page.captureScreenshot", format="png")


def test_console_chat_history_response_can_precede_held_acceptance(
    tmp_path: Path,
    built_console: None,
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
// A live event can already refresh the current view before navigation unmounts it.
chatControl.hold = true; chatControl.holdHistory = true;
chatDraft('合成屏障消息'); await sleep(16); sendButton().click();
await wait(() => chatControl.held.length === 1, 'accepted未抵达屏障');
const accepted = chatControl.frames.find(frame => frame.type === 'accepted');
if (!accepted?.message_key) throw Error('accepted缺少消息key');
if (chatRows('合成屏障消息').length) throw Error('屏障前已显示气泡');
link('/overview').click(); await wait(() => heading('总览'), '等待期间未离页');
link('/chat').click(); await wait(() => heading('私聊'), '未返回私聊');
await wait(() => chatHistoryRows(accepted.message_key).length === 1, '屏障未截获目标历史');
const historyRow = chatHistoryRows(accepted.message_key)[0];
if (historyRow.who !== 'user' || historyRow.contentLength !== '合成屏障消息'.length) {
  throw Error('目标历史行身份不符');
}
if (chatRows('合成屏障消息').length) throw Error('未释放历史响应已显示气泡');
if (!sendButton().disabled || !sendButton().form.innerText.includes('等待入队确认')) {
  throw Error('历史屏障期间 pending 状态丢失');
}
releaseHistory(accepted.message_key);
await wait(() => chatRows('合成屏障消息').length === 1, '释放历史后真实记录未显示');
if (chatRows('合成屏障消息')[0].dataset.messageKey !== accepted.message_key) {
  throw Error('历史气泡key与accepted不一致');
}
if (!sendButton().disabled || !sendButton().form.innerText.includes('等待入队确认')) {
  throw Error('历史响应伪造了accepted状态');
}
chatControl.release(); chatControl.hold = false;
await wait(() => chatControl.processed.some(frame => frame.type === 'accepted' &&
  frame.request_id === accepted.request_id) && chatRows('合成屏障消息').length === 1,
  '释放accepted后未收敛到唯一记录');
if (chatRows('合成屏障消息').length !== 1) throw Error('历史/accepted出现重复');
""",
        )
        assert len(service.heartbeat.received) == 1


def test_console_chat_uncertain_send_latest_history_and_failure_never_resend(
    tmp_path: Path,
    built_console: None,
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
chatControl.hold = true; chatControl.disconnect = true;
chatDraft('合成回执遗失'); await sleep(16); sendButton().click();
await wait(() => button('查看最新记录'), '断线未提示核对');
const details = document.querySelector('button[aria-label="私聊状态详情"]');
const activity = details.closest('.ui-region-feedback');
await wait(() => activity.getBoundingClientRect().top >=
  chatRows().at(-1).getBoundingClientRect().bottom, 'Last message clears active feedback');
if (activity.getBoundingClientRect().bottom >= sendButton().form.getBoundingClientRect().top)
  throw Error('Active feedback covers the draft');
details.click();
await wait(() => text('入队待确认，查看记录不会重发。'), '未确认时明确说明查看记录的效果');
details.click();
if (draftValue() !== '合成回执遗失') throw Error('未确认草稿丢失');
if (!document.querySelector('button[type=submit]').disabled) throw Error('断线仍可发送');
chatControl.fail = true; button('查看最新记录').click();
await wait(() => text('合成暂不可读'), '最新页失败未显示');
chatControl.fail = false; button('查看最新记录').click();
await wait(() => chatRows('合成回执遗失').length, '完整最新页缺用户消息');
if (!latestMixedRequest()) throw Error('未查完整最新页');
await wait(() => button('查看最新记录'), '补读后仍应提供查看最新记录操作');
if (draftValue() !== '合成回执遗失') throw Error('补读伪称回执');
chatControl.release(); chatControl.hold = false; chatControl.disconnect = false;
await wait(() => document.querySelector('[data-connected=true]'), '未重连');
if (chatControl.sends.length !== 1) throw Error('自动重发');
chatDraft('合成拒绝'); await sleep(16); sendButton().click();
await wait(() => text('正在关闭或维护'), '真实拒绝未显示');
document.querySelector('button[aria-label="私聊状态详情"]').click();
await wait(() => text('合成拒绝'), '保留被拒绝的内容');
if (text('入队待确认') || button('查看最新记录')) throw Error('明确拒绝误报待确认');
if (draftValue() !== '合成拒绝') throw Error('失败清空草稿');
await sleep(500);
if (chatControl.sends.length !== 2) throw Error('失败后自动重发');
""",
        )
        assert [item.content for item in service.heartbeat.received] == ["合成回执遗失", "合成拒绝"]


def test_console_chat_waits_for_retry_or_new_event_after_incremental_error(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _chat_service(tmp_path, incremental_updates=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
await sleep(500);
chatControl.fail = true;
const notify = () => chatControl.sockets.at(-1).dispatchEvent(new MessageEvent('message', {
  data: JSON.stringify({type: 'event', topic: 'chat', data: {id: 1000}}),
}));
notify();
await wait(() => text('合成暂不可读'), '补拉错误不可见');
const failed = chatControl.requests.length;
await sleep(850);
if (chatControl.requests.length !== failed) throw Error('同一版本错误后反复补拉');
button('重新读取').click();
await wait(() => chatControl.requests.length === failed + 1, '手动重试未触发');
chatControl.fail = false;
notify();
await wait(() => chatControl.requests.length === failed + 2 && !text('合成暂不可读'),
  '新版本未恢复补拉');
if (!text('合成历史 64')) throw Error('补拉失败清空了原历史');
""",
        )


def test_console_chat_realtime_typing_stream_does_not_starve_history(
    tmp_path: Path,
    built_console: None,
) -> None:
    with (
        _chat_service(tmp_path, incremental_updates=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        _open_chat(browser, service.origin)
        service.heartbeat.replying_web = True
        _evaluate(
            browser,
            """
await wait(() => text('正在输入'), 'typing未读取真实API');
const typing = document.querySelector('.ui-typing[role=status]');
const visible = typing.querySelector('.ui-anim-shimmer-text');
if (visible.innerText !== '输入中' || visible.getBoundingClientRect().width < 10 ||
    getComputedStyle(visible).clipPath !== 'none' ||
    typing.querySelectorAll('span:not([aria-hidden])').length !== 1)
  throw Error('Typing text hidden or announced twice');
""",
        )
        _evaluate(browser, "window.beforeChatReads = chatControl.requests.length;")
        for index in range(16):
            reply = f"合成持续回复 {index}"
            service.timeline.append(
                "reply_delivered",
                reply,
                ActorType.ME,
                visibility=VisibilityScope.USER_ONLY,
                metadata={"channel": "web", "reply_id": 1000 + index, "segment": 0},
            )
            service.channel.show(
                OutgoingMessage(
                    channel="web",
                    recipient_id=WEB_USER_ID,
                    content=reply,
                    kind=MessageKind.REPLY,
                    sender_name="合成称呼",
                    timeline_id=1000 + index,
                    reply_segment=0,
                    visibility=VisibilityScope.USER_ONLY,
                )
            )
            sleep(0.1)
        _evaluate(
            browser,
            """
await wait(() => text('合成持续回复 15'), '没有实时回复');
if (chatControl.requests.length <= beforeChatReads + 1) throw Error('持续事件饿死历史补拉');
if (!document.getElementById('console-wait-status').hidden) throw Error('后台更新出现主动等待');
""",
        )


def test_chat_scroll_before_same_frame_resize_keeps_reader_at_top(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            """
const log = await wait(() => document.querySelector(
  '.console-route:not([inert]) .ui-toolbar-body[aria-label=私聊消息]'), 'Chat interactive');
await wait(() => log.scrollTop > 0 && log.scrollHeight - log.clientHeight - log.scrollTop <= 1,
  'Following latest');
// Deliver a scroll after this frame's callbacks have been collected but before resize delivery.
await new Promise(resolve => requestAnimationFrame(() => {
  log.scrollTop = 0;
  log.dispatchEvent(new Event('scroll'));
  log.style.paddingTop = '20px';
  requestAnimationFrame(resolve);
}));
if (log.scrollTop !== 0) throw Error('Resize returned the reader to the latest message');
await wait(() => button('更早的消息'), 'Older history reachable');
log.style.removeProperty('padding-top');
await new Promise(requestAnimationFrame);
if (log.scrollTop !== 0 || !button('更早的消息')) throw Error('Lost reading position');
""",
        )


def test_console_chat_auth_loss_drops_private_state_and_returns_to_chat(
    tmp_path: Path,
    built_console: None,
) -> None:
    with (
        _chat_service(tmp_path) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(
            browser,
            "const log = await wait(() => document.querySelector("
            "'.console-route:not([inert]) .ui-toolbar-body[aria-label=私聊消息]'), '私聊可交互'); "
            "log.scrollTop = 0; log.dispatchEvent(new Event('scroll')); "
            "await wait(() => button('更早的消息')?.closest('.console-route')?.inert === false, "
            "'翻顶后历史翻页按钮可交互'); "
            "chatDraft('合成会话隐私草稿'); await sleep(16);",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/auth' || button('更早的消息'), "
            "'会话已回登录或可以请求更早历史'); "
            "if (location.pathname !== '/auth') { "
            "const log = document.querySelector('.ui-toolbar-body[aria-label=私聊消息]'); "
            "log.scrollTop = 0; log.dispatchEvent(new Event('scroll')); "
            "await wait(() => button('更早的消息'), '翻顶显示更早历史入口'); "
            "button('更早的消息').click(); } "
            "await wait(() => heading('登录 Aureus'), '401未回登录');",
        )
        assert browser.evaluate("new URL(location.href).searchParams.get('next')") == "/chat"
        _form(browser, GOOD)
        _wait_head(browser, "私聊")
        _evaluate(
            browser,
            """
await wait(() => text('合成历史 64'), '新会话未读历史');
if (draftValue()) throw Error('旧会话草稿泄漏');
if (text('合成会话隐私草稿')) throw Error('旧会话正文泄漏');
""",
        )


def test_console_chat_permission_retry_uses_fresh_history_not_revoked_cache(
    tmp_path: Path,
    built_console: None,
) -> None:
    with (
        _chat_service(tmp_path, incremental_updates=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        _open_chat(browser, service.origin)
        _evaluate(browser, "chatDraft('撤权前合成草稿'); chatControl.forbid = true;")
        service.timeline.append(
            "reply_delivered",
            "触发撤权读取",
            ActorType.ME,
            visibility=VisibilityScope.USER_ONLY,
        )
        _evaluate(
            browser,
            """
await wait(() => text('合成撤权'), '后台历史读取未返回403');
if (chatRows().length || draftValue()) throw Error('撤权保留了旧正文或草稿');
""",
        )
        service.channel.show(
            OutgoingMessage(
                channel="web",
                recipient_id=WEB_USER_ID,
                content="撤权期间晚到的消息",
                kind=MessageKind.REPLY,
                sender_name="合成称呼",
                visibility=VisibilityScope.USER_ONLY,
            )
        )
        _evaluate(
            browser,
            """
await wait(() => chatControl.frames.some(frame => frame.content === '撤权期间晚到的消息'),
  '测试未收到晚到实时包');
chatControl.forbid = false;
button('重新读取').click();
await wait(() => chatRows('触发撤权读取').length, '恢复授权后没有读新快照');
if (!latestMixedRequest()) throw Error('恢复授权沿用撤权前游标');
if (chatRows('撤权期间晚到的消息').length || draftValue()) throw Error('恢复了撤权期间的正文');
""",
        )
