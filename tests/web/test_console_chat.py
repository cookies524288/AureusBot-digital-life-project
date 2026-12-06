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
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from aureus.web.server import SESSION_COOKIE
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
        app = create_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            sessions=sessions,
            channel=channel,
            timeline=timeline,
            heartbeat=heartbeat,
            clock=clock,
            live_events=LiveEventHub(),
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
  sockets: [], sends: [], frames: [], held: [], hold: false, disconnect: false,
  requests: [], forbid: false, fail: false,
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
        control.held.push(() => handler.call(this, event));
        if (control.disconnect) this.close();
      } else handler.call(this, event);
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
  }
  return nativeFetch(input, init);
};
window.chatDraft = text => {
  const field = document.getElementById('console-chat-text');
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(field, text);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
window.chatRows = text => [...document.querySelectorAll('[data-chat-entry]')]
  .filter(row => text === undefined || row.innerText.includes(text));
window.draftValue = () => document.getElementById('console-chat-text').value;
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
const log = document.querySelector('.console-chat-log');
log.scrollTop = 0; log.dispatchEvent(new Event('scroll'));
const row = chatRows()[0];
const key = row.dataset.chatEntry;
const offset = row.getBoundingClientRect().top - log.getBoundingClientRect().top;
await wait(() => button('更早的消息'), '翻顶出现更早消息入口');
button('更早的消息').click();
await wait(() => text('合成历史 00'), '历史前页');
const restored = chatRows().find(row => row.dataset.chatEntry === key);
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
chatDraft('合成等待确认'); await sleep(16); button('发送').click();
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
const compose = document.querySelector('.console-chat-compose').getBoundingClientRect();
if (compose.right > innerWidth + 1 || compose.bottom > innerHeight + 1) {
  throw Error(`输入框超屏 ${JSON.stringify(compose)}`);
}
if (chatControl.sockets.length !== 1) throw Error('切页打开了第二条WS');
""",
        )
        assert len(service.heartbeat.received) == 1
        browser.command("Page.captureScreenshot", format="png")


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
chatDraft('合成回执遗失'); await sleep(16); button('发送').click();
await wait(() => button('查看最新记录'), '断线未提示核对');
if (draftValue() !== '合成回执遗失') throw Error('未确认草稿丢失');
if (!document.querySelector('button[type=submit]').disabled) throw Error('断线仍可发送');
chatControl.fail = true; button('查看最新记录').click();
await wait(() => text('合成暂不可读'), '最新页失败未显示');
chatControl.fail = false; button('查看最新记录').click();
await wait(() => chatRows('合成回执遗失').length, '完整最新页缺用户消息');
if (chatControl.requests.at(-1) !== '?limit=50') throw Error('未查完整最新页');
await wait(() => button('查看最新记录'), '补读后仍应提供查看最新记录操作');
if (draftValue() !== '合成回执遗失') throw Error('补读伪称回执');
chatControl.release(); chatControl.hold = false; chatControl.disconnect = false;
await wait(() => document.querySelector('[data-connected=true]'), '未重连');
if (chatControl.sends.length !== 1) throw Error('自动重发');
chatDraft('合成拒绝'); await sleep(16); button('发送').click();
await wait(() => text('正在关闭或维护'), '真实拒绝未显示');
if (draftValue() !== '合成拒绝') throw Error('失败清空草稿');
await sleep(500);
if (chatControl.sends.length !== 2) throw Error('失败后自动重发');
""",
        )
        assert [item.content for item in service.heartbeat.received] == ["合成回执遗失", "合成拒绝"]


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
        _evaluate(browser, "await wait(() => text('正在输入'), 'typing未读取真实API');")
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
            "const log = document.querySelector('.console-chat-log'); "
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
            "const log = document.querySelector('.console-chat-log'); "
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
if (chatControl.requests.at(-1) !== '?limit=50') throw Error('恢复授权沿用撤权前游标');
if (chatRows('撤权期间晚到的消息').length || draftValue()) throw Error('恢复了撤权期间的正文');
""",
        )
