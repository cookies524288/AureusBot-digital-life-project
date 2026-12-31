"""用真实控制台登录及合成平台会话 API 验证候选入口。"""

import asyncio
import base64
import json
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from typing import TypedDict, cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response

from aureus.agenda.memos import MemoStore
from aureus.channels import WebChannel
from aureus.common import AureusPaths, ManualClock, WebConfig
from aureus.common.config import load_runtime_config
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.people import AccountLink, PeopleDirectory
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.config_files import ConfigService
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import Browser, start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser

RESTORE_FIELD = "/api/config/restore-default"
GROUP = {
    "platform": "qq",
    "account_id": "synthetic",
    "kind": "group",
    "recipient_id": "g",
    "temporary_group_id": None,
}
PRIVATE = {
    "platform": "qq",
    "account_id": "synthetic",
    "kind": "private",
    "recipient_id": "p",
    "temporary_group_id": None,
}
PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aP1sAAAAASUVORK5CYII="
)


class Fixture:
    def __init__(self) -> None:
        self.catalog_error = False
        self.pagination_head = 0
        self.group_allowed = True
        self.group_affinity = 45
        self.cleaned = False
        self.posts: list[dict] = []
        self.media: list[dict] = []
        self.paths: list[tuple[str, dict]] = []
        self.live = LiveEventHub()
        self.config_writes: list[tuple[str, dict]] = []
        self.expire_restore_field: str | None = None
        self.expired_restore_result: tuple[int, int] | None = None
        self.folder_requests = 0
        self.screenshot_layout = False
        self.links: AccountLink | None = None
        self.service: ConfigService | None = None

    @contextmanager
    def expire_on_restore(self, field: str) -> Iterator[None]:
        """Keep background reads authenticated until the browser submits this field."""
        assert self.service is not None
        settings = self.service.paths.runtime_config_file
        before = settings.read_bytes()
        start = len(self.config_writes)
        self.expired_restore_result = None
        self.expire_restore_field = field
        yield
        assert len(self.config_writes) == start + 1
        endpoint, body = self.config_writes[start]
        assert endpoint == RESTORE_FIELD and body["field"] == field and field in body["expected"]
        assert self.expire_restore_field is None
        assert self.expired_restore_result == (1, 401)
        assert settings.read_bytes() == before

    def attach(self, app: FastAPI) -> None:
        def install(path: str, methods: list[str], endpoint) -> None:
            app.add_api_route(path, endpoint, methods=methods)
            app.router.routes.insert(0, app.router.routes.pop())

        def message(identifier: int, key: dict, content: str, image: bool = False) -> dict:
            return {
                "source": "inbox",
                "id": identifier,
                "platform": "qq",
                "conversation": key,
                "timestamp": NOW.isoformat(),
                "sender_id": None,
                "sender_name": "合成发件者",
                "direction": "incoming",
                "platform_message_id": None,
                "visibility": "user_only",
                "content": content,
                "components": [
                    {"kind": "text", "text": content},
                    {"kind": "image", "attachment_index": 0},
                ]
                if image
                else [],
                "attachments": [{"kind": "image"}] if image else [],
            }

        async def catalog(request: Request):
            self.paths.append((request.url.path, dict(request.query_params)))
            if self.catalog_error:
                raise HTTPException(503, "合成目录同步超时")
            conversations = []
            for scope, title in ((GROUP, "合成群聊"), (PRIVATE, "合成私聊")):
                if scope is GROUP and not self.group_allowed:
                    continue
                conversations.append(
                    {
                        "key": scope,
                        "name": title,
                        "conversation_affinity": self.group_affinity if scope is GROUP else 0,
                        "unread_count": 1,
                        "last_message_id": 100,
                        "last_timestamp": NOW.isoformat(),
                        "last_message_preview": "合成目录摘要" if self.screenshot_layout else None,
                    }
                )
            if self.screenshot_layout:
                # Keep one eligible avatar well beyond the browser's lazy-loading margin.
                private = conversations[-1]
                conversations.extend(
                    {
                        **private,
                        "key": {**PRIVATE, "recipient_id": f"peer-{index}"},
                        "name": f"合成联系人 {index}",
                    }
                    for index in range(100)
                )
                conversations[-1]["avatar_message_id"] = 100
            return {"enabled": True, "conversations": conversations}

        async def messages(request: Request):
            params = dict(request.query_params)
            self.paths.append((request.url.path, params))
            if params["recipient_id"] == "g" and not self.group_allowed:
                raise HTTPException(403, "合成会话撤权。")
            if self.pagination_head and params["recipient_id"] == "g":
                limit = int(params["limit"])
                newest = self.pagination_head - (limit if params.get("page") == "2" else 0)
                if "before_id" in params:
                    newest = int(params["before_id"]) - 1
                return {
                    "messages": [
                        message(i, GROUP, f"合成段落 {i}")
                        for i in range(newest, newest - limit, -1)
                    ],
                    "next_before_id": newest - limit + 1,
                }
            if params.get("page") == "2":
                return {"messages": [], "next_before_id": None}
            if params["recipient_id"] == "g":
                rows = [
                    message(
                        100,
                        GROUP,
                        "已确认清理后的原件" if self.cleaned else "群聊合成正文",
                        not self.cleaned,
                    )
                ]
                if self.screenshot_layout:
                    rows[0].update(
                        sender_name="合成群名片",
                        sender_group_title="算盘",
                        sender_group_level="2",
                    )
                    reply = message(101, GROUP, "合成机器人回复")
                    reply.update(direction="outgoing", sender_name="合成 Bot")
                    notice = message(102, GROUP, "合成 Bot 戳了戳合成群名片的肩膀")
                    notice.update(
                        direction="outgoing",
                        event_type="poke_notice",
                        components=[
                            {"kind": "poke", "action": "戳了戳", "target_name": "合成群名片"}
                        ],
                    )
                    rows[:0] = [notice, reply]
            else:
                rows = [message(101, PRIVATE, "私聊合成正文")]
            return {"messages": rows, "next_before_id": None}

        async def image(identifier: int, position: int, request: Request):
            params = dict(request.query_params)
            self.media.append(params)
            if (
                not self.group_allowed
                or identifier != 100
                or position != 0
                or params.get("recipient_id") != "g"
            ):
                raise HTTPException(404, "合成图无权读取。")
            if params.get("view") == "description":
                return {"description": "合成说明", "source": "vlm", "reason": None}
            return Response(PIXEL, media_type="image/png")

        async def group_avatar(request: Request):
            params = dict(request.query_params)
            self.paths.append((request.url.path, params))
            if not self.group_allowed:
                raise HTTPException(404, "合成群头像不可读。")
            return Response(PIXEL, media_type="image/png")

        async def retention(request: Request):
            if request.method == "POST":
                data = await request.json()
                self.posts.append(data)
                if data != {"proposal_id": "a" * 32, "password": GOOD}:
                    raise HTTPException(403, "密码不对。")
                self.cleaned = True
                return {"completed": True}
            scoped_group = request.query_params.get("recipient_id") == "g"
            return {
                "preview": {
                    "id": "a" * 32,
                    "conversation": GROUP,
                    "cutoff": NOW.isoformat(),
                    "expires_at": NOW.isoformat(),
                    "originals": 2,
                    "timeline_only": 1,
                    "image_vectors": 1,
                    "read_water": 12,
                    "inbox_water": 10,
                    "timeline_water": 11,
                }
                if scoped_group and not self.cleaned
                else None
            }

        async def folder():
            self.folder_requests += 1
            return {"ok": True}

        install("/api/inbox/conversations", ["GET"], catalog)
        install("/api/inbox/conversations/avatar", ["GET"], group_avatar)
        install("/api/inbox/messages", ["GET"], messages)
        install("/api/inbox/messages/{identifier}/images/{position}", ["GET"], image)
        install("/api/inbox/history-cleanup", ["GET", "POST"], retention)
        install("/api/open-config-folder", ["POST"], folder)


@contextmanager
def app_fixture(
    tmp_path: Path, *, heartbeat: FakeHeartbeat | None = None, memos: MemoStore | None = None
) -> Iterator[tuple[str, Fixture, SessionStore]]:
    fixture = Fixture()
    config = WebConfig(incremental_updates_enabled=False)
    clock = ManualClock(NOW)
    passwords = PasswordStore(tmp_path / "synthetic.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions = SessionStore(tmp_path / "synthetic.db", clock, config.session_days)
    timeline = TimelineDatabase(tmp_path / "synthetic.db", clock)
    paths = AureusPaths(tmp_path / "settings")
    paths.ensure_directories()
    paths.runtime_config_file.write_text(
        'log_level = "DEBUG"\n[qq]\nenabled = true\naccount_id = "9000"\n'
        'endpoint = "wss://synthetic.invalid"\nallowed_group_id = "1000"\n'
        "[heartbeat]\nqq_emoji_followup_enabled = false\nchat_assets_enabled = false\n",
        encoding="utf-8",
    )
    fixture.service = ConfigService(paths)
    people = PeopleDirectory(tmp_path / "synthetic.db", clock)
    people.open()
    people.ensure_user("合成人物", [("web", "local")])
    fixture.links = AccountLink(people, clock, ("web", "local"), "qq", "9000")
    sessions.open()
    timeline.open()
    heartbeat = heartbeat if heartbeat is not None else FakeHeartbeat()
    app = build_web_app(
        config=config,
        auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
        channel=WebChannel(heartbeat),
        heartbeat=heartbeat,
        clock=clock,
        live_hub=fixture.live,
        stores=WebStoreDeps(
            session_store=sessions,
            timeline_db=timeline,
            memos=memos,
        ),
        services=WebServiceDeps(
            allows_inbox_conversation=lambda key: key.recipient_id == "p" or fixture.group_allowed,
            config_service=fixture.service,
            qq_link=fixture.links,
        ),
    )
    fixture.attach(app)

    @app.middleware("http")
    async def synthetic_session(request: Request, call_next):
        if (
            request.url.path.startswith("/api/config")
            and request.method != "GET"
            and not request.url.path.endswith("/preview")
        ):
            body = await request.json()
            fixture.config_writes.append((request.url.path, body))
            if (
                fixture.expire_restore_field is not None
                and request.method == "POST"
                and request.url.path == RESTORE_FIELD
                and body.get("field") == fixture.expire_restore_field
            ):
                fixture.expire_restore_field = None
                revoked = await asyncio.to_thread(sessions.revoke_all)
                response = await call_next(request)
                fixture.expired_restore_result = (revoked, response.status_code)
                return response
        if request.url.path.startswith("/api/inbox/") and not await sessions.touch(
            request.cookies.get(SESSION_COOKIE, "")
        ):
            return Response(
                '{"detail":"请先登录。"}', status_code=401, media_type="application/json"
            )
        return await call_next(request)

    try:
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
                    sleep(0.02)
                yield origin, fixture, sessions
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        sessions.close()
        timeline.close()
        people.close()


def login_to_inbox(browser: Browser) -> None:
    # 未登录时路由会立即替换 /inbox，轮询可能错过这个中间地址。
    _navigate(browser, "/inbox", location="/auth")
    assert browser.evaluate("new URL(location.href).searchParams.get('next')") == "/inbox"
    _form(browser, GOOD)
    _evaluate(browser, "await wait(() => location.pathname === '/inbox', '登录后返回收件箱');")


def activate(browser, label: str) -> None:
    _evaluate(
        browser,
        f"const title = {json.dumps(label, ensure_ascii=False)};"
        "(await wait(() => button(title) || [...document.querySelectorAll('button:enabled')].find("
        "node => node.getAttribute('aria-label') === title && node.getClientRects().length),"
        "'button missing')).click();",
    )


def test_inbox_screenshot_layout_and_avatar_cache(tmp_path: Path, built_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        fixture.screenshot_layout = True
        browser.command("Network.enable")
        browser.command("Network.setCacheDisabled", cacheDisabled=True)
        _navigate(browser, "/auth?next=/inbox", location="/auth")
        _form(browser, GOOD)
        activate(browser, "进入 QQ 会话")
        _evaluate(
            browser,
            """
const list = await wait(() => document.querySelector('.ui-thread-list'), '左侧目录');
const incoming = await wait(
  () => document.querySelector('.ui-message[data-direction=incoming]'), '来信');
const outgoing = document.querySelector('.ui-message[data-direction=outgoing]');
const notice = document.querySelector('.ui-message[data-direction=notice]');
const thread = document.querySelector('.ui-thread-pane');
const row = list.querySelector('.ui-thread-entry');
if (thread.getBoundingClientRect().width <= list.getBoundingClientRect().width) {
  throw Error('桌面列宽');
}
if (thread.querySelector('h2').textContent !== '合成群聊') throw Error('会话名');
const threadHeader = thread.querySelector('.ui-thread-heading');
const score = threadHeader.querySelector('.ui-thread-score');
if (score.textContent !== '会话亲和度 45'
  || score.getBoundingClientRect().left < thread.querySelector('h2').getBoundingClientRect().right
  || threadHeader.scrollWidth > threadHeader.clientWidth) throw Error('Affinity placement');
if (row.querySelector('.ui-thread-preview').textContent.trim() !== '合成目录摘要'
  || !row.querySelector('time') || !row.querySelector('[aria-label="1 条未读消息"]')) {
  throw Error('目录摘要');
}
const senderHeader = incoming.querySelector('header');
if (senderHeader.firstElementChild.textContent !== 'LV2 算盘'
  || senderHeader.querySelector('strong').textContent !== '合成群名片') throw Error('独立群头衔');
if (!(incoming.getBoundingClientRect().left < outgoing.getBoundingClientRect().left)) {
  throw Error('消息方向');
}
const middle = node => (node.getBoundingClientRect().left + node.getBoundingClientRect().right) / 2;
if (notice.querySelector('.ui-avatar') || notice.querySelectorAll('strong').length !== 2
  || notice.textContent !== '合成 Bot 戳了戳合成群名片的肩膀'
  || Math.abs(middle(notice) - middle(notice.parentElement)) > 1) throw Error('居中通知');
await wait(() => row.querySelector('.ui-avatar img')?.naturalWidth, '真实群头像');
""",
        )

        def avatar_requests() -> list[dict]:
            return [
                params
                for path, params in fixture.paths
                if path == "/api/inbox/conversations/avatar"
            ]

        assert avatar_requests() == [{k: v for k, v in GROUP.items() if v is not None}]
        _evaluate(
            browser, "link('/overview').click(); await wait(() => heading('总览'), 'overview');"
        )
        _evaluate(
            browser, "link('/inbox').click(); await wait(() => heading('平台桌面'), '平台桌面');"
        )
        activate(browser, "进入 QQ 会话")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('.ui-thread-entry .ui-avatar img')"
            "?.naturalWidth, '切页后复用群头像');",
        )
        assert len(avatar_requests()) == 1
        _evaluate(
            browser,
            """
const list = document.querySelector('.ui-thread-list');
const distant = list.querySelector('.ui-avatar img[src*="recipient_id=peer-99"]');
if (!distant || distant.naturalWidth || distant.getBoundingClientRect().top < innerHeight)
  throw Error('The distant avatar should be offscreen and unloaded');
list.scrollTop = list.scrollHeight;
await wait(() => distant.naturalWidth, 'Load avatar after scrolling');
""",
        )
        assert [request["recipient_id"] for request in avatar_requests()] == ["g", "peer-99"]


def settings_value(browser, label: str, value: str | bool) -> None:
    _evaluate(
        browser,
        f"""
const name = {json.dumps(label, ensure_ascii=False)};
const field = await wait(() => [...document.querySelectorAll('input,select')].find(input =>
  input.getAttribute('aria-label') === name ||
  [...input.labels].some(label => label.childNodes[0]?.textContent.trim() === name)),
  'setting control');
const value = {json.dumps(value, ensure_ascii=False)};
if (field.type === 'checkbox') {{ if (field.checked !== value) field.click(); }}
else {{
  const select = field instanceof HTMLSelectElement;
  const prototype = select ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event(select ? 'change' : 'input', {{bubbles:true}}));
}}
""",
    )


def platform_position(browser) -> dict[str, float]:
    _evaluate(
        browser,
        "const selector = 'button[aria-label=\"进入 QQ 会话\"]';"
        "(await wait(() => {const tile = document.querySelector(selector);"
        "return tile && !tile.closest('[inert]') && tile;}, 'QQ tile 可交互'))"
        ".scrollIntoView({block:'center'});",
    )
    position = browser.evaluate(
        "(() => {const selector = 'button[aria-label=\"进入 QQ 会话\"]';"
        "const box = document.querySelector(selector).getBoundingClientRect();"
        "return {x:box.x+box.width/2,y:box.y+box.height/2};})()"
    )
    assert isinstance(position, dict)
    return position


def open_settings(browser, width: int) -> None:
    position = platform_position(browser)
    if width < 500:
        browser.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[position])
        sleep(0.55)
        browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        _wait_head(browser, "QQ 设置")
    else:
        browser.command(
            "Input.dispatchMouseEvent",
            type="mousePressed",
            button="right",
            buttons=2,
            clickCount=1,
            **position,
        )
        browser.command(
            "Input.dispatchMouseEvent",
            type="mouseReleased",
            button="right",
            buttons=0,
            clickCount=1,
            **position,
        )
        _wait_head(browser, "QQ 设置")


def select_settings_group(browser, title: str) -> None:
    _evaluate(
        browser,
        f"const title = {json.dumps(title, ensure_ascii=False)};"
        """
const tab = await wait(() => [...document.querySelectorAll('.cfg-tabs button:enabled')]
  .find(node => node.textContent.startsWith(title)), title);
tab.click();
await wait(() => tab.getAttribute('aria-current') === 'true', title);
""",
    )


@pytest.mark.parametrize("width", [375, 1280])
def test_qq_settings_from_platform_gesture(tmp_path: Path, built_console: None, width: int) -> None:
    with app_fixture(tmp_path) as (origin, fixture, _sessions):
        assert fixture.links is not None and fixture.service is not None
        with _console_browser(tmp_path / "browser", origin, width, 820) as browser:
            login_to_inbox(browser)
            _wait_head(browser, "平台桌面")
            if width < 500:
                position = platform_position(browser)
                browser.command(
                    "Input.dispatchTouchEvent", type="touchStart", touchPoints=[position]
                )
                browser.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
                _wait_head(browser, "QQ 会话")
                _evaluate(
                    browser, "await wait(() => text('群聊合成正文'), 'short tap opens thread');"
                )
                assert not browser.evaluate(
                    "!!document.querySelector('#cf-details[aria-label=设置项]')"
                )
                assert fixture.config_writes == [] and fixture.folder_requests == 0
                activate(browser, "返回平台桌面")
                _wait_head(browser, "平台桌面")
            open_settings(browser, width)
            _evaluate(
                browser,
                "await wait(() => text('未保存 0 项') && text('连接与账号') && "
                "document.querySelector('input[aria-label=\"QQ 网关地址\"]'), 'real config');",
            )
            assert browser.evaluate("location.pathname") == "/inbox"
            assert fixture.folder_requests == 0
            assert browser.evaluate(
                "document.querySelector('[aria-label=\"QQ 网关地址\"]').disabled"
            )
            assert browser.evaluate(
                "[...document.querySelectorAll('.cfg-tabs button')].map(node => node.textContent)"
            ) == ["连接与账号", "会话范围", "申请与邀请", "QQ 原生动作", "QQ 空间"]
            settings_value(browser, "搜索 QQ 设置", "好友申请")
            _evaluate(
                browser,
                """
const result = await wait(() => document.querySelector('.cfg-search-results [data-result]'),
  'friend request setting');
result.click();
await wait(() => document.activeElement.id === 'config-setting-qq.friend_request_mode',
  'friend request search focus');
const friend = document.activeElement;
const invite = document.getElementById('config-setting-qq.group_invitation_mode');
if (friend.value !== 'off' || invite.value !== 'off' ||
    [...friend.options].map(option => option.value).join() !== 'off,manual,auto,accept_all' ||
    [...invite.options].map(option => option.value).join() !== 'off,manual,auto')
  throw Error('Unexpected QQ request choices');
""",
            )
            assert not browser.evaluate("!!document.querySelector('[aria-label=表情视觉选择]')")
            settings_value(browser, "搜索 QQ 设置", "随机贴表情白名单")
            _evaluate(
                browser,
                """
const result = await wait(() => document.querySelector('.cfg-search-results [data-result]'),
  'QQ search result');
if (!result.textContent.includes('QQ 原生动作')) throw Error('Missing section name');
result.click();
await wait(() => document.activeElement.getAttribute('aria-label') === '随机贴表情白名单' &&
  document.querySelector('.cfg-tabs [aria-current=true]')?.textContent === 'QQ 原生动作',
  'QQ search focus');
""",
            )
            settings_value(browser, "搜索 QQ 设置", "qq.poke_cooldown_seconds")
            _evaluate(
                browser,
                """
const input = document.querySelector('#cf-search');
input.focus();
input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
await wait(() => document.activeElement.id === 'config-setting-qq.poke_cooldown_seconds' &&
  document.activeElement.closest('details')?.open, 'QQ keyboard search reveals advanced field');
""",
            )
            settings_value(browser, "戳一戳冷却（秒）", "42")
            _evaluate(
                browser,
                "await wait(() => text('配置已保存') && text('未保存 0 项'), '自动保存数字');",
            )
            assert fixture.config_writes[-1][1]["changes"] == {"qq": {"poke_cooldown_seconds": 42}}
            select_settings_group(browser, "会话范围")
            settings_value(browser, "平台会话 QQ 头像", False)
            select_settings_group(browser, "QQ 原生动作")
            assert browser.evaluate("document.querySelector('.cfg-tabs .count').textContent") == (
                "改了 1 项"
            )
            settings_value(browser, "随机贴表情白名单", "01")
            _evaluate(browser, "await wait(() => text('每个表情 ID 须为'), 'ID validation');")
            assert browser.evaluate(
                "[...document.querySelectorAll('button')].find(node=>node.ariaLabel==='核对后保存').disabled"
            )
            settings_value(browser, "随机贴表情白名单", "76, 65")
            settings_value(browser, "当前网页密码", "synthetic-wrong-password")
            activate(browser, "核对后保存")
            activate(browser, "确认变更并保存")
            _evaluate(
                browser,
                "await wait(() => text('密码不对。'), 'wrong-password remains operation error');",
            )
            assert browser.evaluate("!!document.querySelector('#cf-details[aria-label=设置项]')")
            settings_value(browser, "当前网页密码", GOOD)
            activate(browser, "核对后保存")
            activate(browser, "确认变更并保存")
            _evaluate(
                browser,
                "await wait(() => text('配置已保存（改了 2 项）') && text('未保存 0 项'),"
                "'cross-section save');",
            )
            assert fixture.config_writes[-1][1]["changes"] == {
                "heartbeat": {
                    "qq_reaction_allowed_ids": ["76", "65"],
                },
                "web": {"qq_avatars_enabled": False},
            }
            select_settings_group(browser, "会话范围")
            _evaluate(
                browser,
                "document.querySelector('button[aria-label=\"恢复平台会话 QQ 头像默认值\"]')"
                ".click(); await wait(() => document.querySelector('dialog[open]'),"
                " 'field restore dialog');",
            )
            settings_value(browser, "当前网页密码", GOOD)
            activate(browser, "确认恢复")
            _evaluate(
                browser,
                "await wait(() => text('已恢复默认，已生效。'), 'field restore');",
            )
            assert fixture.service.view_runtime()["config"]["web"]["qq_avatars_enabled"] is True
            activate(browser, "打开配置文件夹")
            _evaluate(
                browser, "await wait(() => text('已打开配置文件夹。'), 'fixed folder operation');"
            )
            assert fixture.folder_requests == 1
            select_settings_group(browser, "连接与账号")
            settings_value(browser, "本人的 QQ 号", "123456")
            activate(browser, "生成验证码")
            command = _evaluate(
                browser,
                "return await wait(() => document.querySelector("
                "'[aria-label$=账号关联] input[readonly]')?.value, 'challenge command');",
            )
            assert isinstance(command, str)
            assert command.startswith("/aureus-link ")
            activate(browser, "返回平台桌面")
            _wait_head(browser, "平台桌面")
            open_settings(browser, width)
            assert (
                browser.evaluate(
                    "document.querySelector('[aria-label$=账号关联] input[readonly]').value"
                )
                == command
            )
            assert fixture.links.receive("123456", command, is_direct=True)
            activate(browser, "确认授予 QQ 123456 维护员权限")
            _evaluate(
                browser,
                "await wait(() => text('QQ 123456 已获维护员权限') && !document.querySelector("
                "'[aria-label$=账号关联] input[readonly]'), 'confirmed link');",
            )
            settings_value(browser, "本人的 QQ 号", "654321")
            activate(browser, "生成验证码")
            _evaluate(
                browser,
                "await wait(() => document.querySelector('[aria-label$=账号关联] input[readonly]'),"
                "'second challenge');",
            )
            activate(browser, "撤销验证码")
            _evaluate(browser, "await wait(() => text('验证码已撤销。'), 'revoke');")
            select_settings_group(browser, "QQ 原生动作")
            settings_value(browser, "随机贴表情白名单", "76, 66")
            observed = len(fixture.config_writes)
            discard = """
const action = await wait(() => button('放弃修改'), 'discard action');
if (!action.closest('.config-head-actions')) throw Error('Missing header action');
action.click();
await wait(() => document.querySelector('.ui-confirm-dialog:modal'), 'discard confirmation');
"""
            _evaluate(browser, discard)
            _evaluate(browser, "button('继续编辑').click();")
            assert browser.evaluate("document.body.innerText.includes('未保存 1 项')")
            _evaluate(browser, discard)
            _evaluate(
                browser,
                "document.querySelector('.ui-confirm-dialog:modal button:last-child').click();",
            )
            _evaluate(browser, "await wait(() => text('未保存 0 项'), 'discard confirmed');")
            assert len(fixture.config_writes) == observed
            select_settings_group(browser, "QQ 空间")
            assert not browser.evaluate(
                "/恢复全站|恢复受保护设置|全站维护/.test(document.querySelector('#cf-details').innerText)"
            )
            settled = """
await wait(() => !document.getAnimations().some(animation =>
  animation.effect.getTiming().iterations !== Infinity && animation.playState === 'running'),
  'settings transitions');
"""
            _evaluate(browser, settled)
            assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (tmp_path / f"qq-settings-{width}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            _evaluate(
                browser,
                """
window.dispatchEvent(new StorageEvent('storage', {key: 'aureus-theme', newValue: 'dark'}));
""",
            )
            _evaluate(
                browser,
                "const route=document.querySelector('#cf-details');"
                "route.scrollTop=route.scrollHeight;"
                "await wait(() => document.documentElement.dataset.theme === 'dark', 'dark');",
            )
            _evaluate(browser, settled)
            assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert browser.evaluate(
                "document.querySelector('#cf-details .cfg-section-body')"
                ".getBoundingClientRect().height > 0"
            )
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (tmp_path / f"qq-settings-dark-{width}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            select_settings_group(browser, "QQ 原生动作")
            with fixture.expire_on_restore("qq.poke_cooldown_seconds"):
                _evaluate(
                    browser,
                    "document.querySelector('button[aria-label=\"恢复戳一戳冷却（秒）默认值\"]').click();",
                )
                settings_value(browser, "当前网页密码", GOOD)
                activate(browser, "确认恢复")
                _evaluate(
                    browser,
                    "await wait(() => location.pathname === '/auth' && "
                    "new URLSearchParams(location.search).get('next') === '/inbox', "
                    "'settings 401 returns to entry');",
                )


FIRST_PAINT_PROBE = """
const startFirstPaintProbe = () => {
  const probe = {
    intervalMs: 50, startedAt: performance.now(), samples: [],
    longTasksSupported: false, longTasks: [],
  };
  let nextDue = performance.now() + probe.intervalMs;
  let timer = null;
  let longTaskObserver = null;
  const recordLongTask = entry => {
    if (entry.startTime >= probe.startedAt &&
        (probe.stoppedAt === undefined || entry.startTime + entry.duration <= probe.stoppedAt)) {
      probe.longTasks.push({start: entry.startTime, duration: entry.duration});
    }
  };
  const stopProbe = (stoppedAt = performance.now()) => {
    if (timer !== null) clearTimeout(timer);
    probe.stoppedAt = stoppedAt;
    if (longTaskObserver !== null) {
      for (const entry of longTaskObserver.takeRecords()) recordLongTask(entry);
      longTaskObserver.disconnect();
    }
    return probe;
  };
  if (typeof PerformanceObserver !== 'undefined' &&
      PerformanceObserver.supportedEntryTypes?.includes('longtask')) {
    probe.longTasksSupported = true;
    longTaskObserver = new PerformanceObserver(list => {
      for (const entry of list.getEntries()) recordLongTask(entry);
    });
    longTaskObserver.observe({type: 'longtask', buffered: true});
  }
  const sampleDelay = () => {
    const observed = performance.now();
    probe.samples.push({due: nextDue, observed, delay: Math.max(0, observed - nextDue)});
    nextDue = observed + probe.intervalMs;
    timer = setTimeout(sampleDelay, probe.intervalMs);
  };
  timer = setTimeout(sampleDelay, probe.intervalMs);
  return stopProbe;
};
"""

SETTINGS_FIRST_PAINT = (
    FIRST_PAINT_PROBE
    + """
if (location.pathname === '/config') {
  const timing = window.settingsFirstPaint = {
    first: null, interactive: null, skeleton: null, revealing: null,
  };
  const stopProbe = startFirstPaintProbe();
  const visible = element => {
    if (!element.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
    const rect = element.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight
      && rect.right > 0 && rect.left < innerWidth;
  };
  const sample = () => {
    if (timing.skeleton === null &&
        document.querySelector('.console-route-skeleton:not([hidden])')) {
      timing.skeleton = performance.now();
    }
    const title = document.getElementById('inbox-qq-settings-title');
    const search = document.querySelector('#cf-search:enabled');
    if (title?.textContent.trim() === '设置' && search && !title.closest('[data-route-waiting]')) {
      timing.revealing ??= performance.now();
      if (timing.first === null && visible(title)) timing.first = performance.now();
      if (timing.first !== null && !search.closest('[inert]') && visible(search)) {
        timing.interactive = performance.now();
        timing.probe = stopProbe();
        return;
      }
    }
    requestAnimationFrame(sample);
  };
  requestAnimationFrame(sample);
}
"""
)


@pytest.mark.parametrize("width", [375, 1280])
def test_runtime_config_search_save_and_reload_emoji_threshold(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert fixture.service is not None
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        with _console_browser(tmp_path / "browser", origin, width, 820) as browser:
            browser.command(
                "Network.setCookie",
                url=origin,
                name=SESSION_COOKIE,
                value=client.cookies[SESSION_COOKIE],
                httpOnly=True,
                sameSite="Strict",
            )
            probe = browser.command(
                "Page.addScriptToEvaluateOnNewDocument", source=SETTINGS_FIRST_PAINT
            )
            _navigate(browser, "/config")
            metrics = _evaluate(
                browser,
                """
const ready = () => heading('设置') && document.querySelector('input[type=search]:enabled');
const {first, interactive, skeleton, revealing, probe} = await wait(() => {
  const timing = window.settingsFirstPaint;
  return timing?.interactive !== null && timing;
}, '设置首屏可见与可交互');
await wait(() => link('/overview'), 'overview link');
const durations = [];
for (let index = 0; index < 20; index++) {
  link('/overview').click();
  await wait(() => heading('总览'), 'overview layout');
  const start = performance.now();
  link('/config').click();
  await wait(ready, 'cached settings');
  durations.push(performance.now() - start);
}
const entries = performance.getEntriesByType('resource');
const nav = performance.getEntriesByType('navigation')[0];
const resources = entries.filter(entry => entry.startTime < interactive).map(entry => ({
  path: new URL(entry.name).pathname, type: entry.initiatorType,
  start: entry.startTime, response: entry.responseStart, end: entry.responseEnd,
  encodedBytes: entry.encodedBodySize,
}));
return {first, interactive, skeleton, revealing, probe,
  navigation: {request: nav.requestStart, response: nav.responseStart, end: nav.responseEnd},
  resources, p95: durations.toSorted((left, right) => left - right)[18], cachedSamples: durations,
  reads: entries.filter(entry => new URL(entry.name).pathname === '/api/config').length};
""",
            )
            browser.command(
                "Page.removeScriptToEvaluateOnNewDocument", identifier=probe["identifier"]
            )
            assert isinstance(metrics, dict)
            report = {"width": width, **metrics}
            (tmp_path / "settings-first-paint-metrics.json").write_text(
                json.dumps(report), encoding="utf-8"
            )
            print(json.dumps(report))
            assert metrics["first"] <= 1_000, metrics
            assert metrics["interactive"] <= 1_500, metrics
            assert metrics["p95"] <= 300, metrics
            assert metrics["reads"] == 1, metrics
            _evaluate(browser, "await wait(() => text('搜索设置'), 'config controls');")
            settings_value(browser, "搜索设置", "补图 匹配阈值")
            _evaluate(
                browser,
                """
const result = await wait(() => [...document.querySelectorAll('#cf-search-results [data-result]')]
  .find(node => node.querySelector('code')?.textContent === 'heartbeat.qq_emoji_followup_threshold'
      && [...node.querySelectorAll('.cfg-path > span')].map(step => step.textContent).join('/') ===
        '图片与表情/发送频率与补图/高级'
      && !node.closest('[inert]')),
  '补图匹配阈值搜索结果');
result.click();
await wait(() => document.activeElement?.getAttribute('aria-label') === '补图匹配阈值', '聚焦');
const field = document.activeElement;
const slot = field.closest('.ui-setting-control');
const restore = slot.querySelector('button[aria-label="恢复补图匹配阈值默认值"]');
const control = field.getBoundingClientRect();
const reset = restore.getBoundingClientRect();
if (!reset.width || reset.left <= control.right ||
    Math.abs(reset.right - slot.getBoundingClientRect().right) > 1 ||
    Math.abs(reset.top + reset.height / 2 - control.top - control.height / 2) > 1)
  throw Error('重置按钮与设置输入框未居中对齐 ' + JSON.stringify({reset, control}));
""",
            )
            assert browser.evaluate(
                "document.activeElement.getAttribute('aria-label') === '补图匹配阈值'"
            )
            settings_value(browser, "补图匹配阈值", "0.7")
            _evaluate(
                browser, "await wait(() => text('配置已保存（改了 1 项）'), 'threshold save');"
            )
            config = fixture.service.view_runtime()["config"]
            assert config["heartbeat"]["qq_emoji_followup_threshold"] == 0.7
            assert fixture.service.runtime.heartbeat.qq_emoji_followup_threshold == 0.7
            assert fixture.config_writes[-1][1]["changes"] == {
                "heartbeat": {"qq_emoji_followup_threshold": 0.7}
            }
            _navigate(browser, "/config")
            activate(browser, "图片与表情")
            _evaluate(
                browser,
                """
const input = await wait(() => document.querySelector('[aria-label="补图匹配阈值"]'),
  'threshold read after full navigation');
await wait(() => {
  const row = input.closest('.ui-setting-row');
  return input.value === '0.7' && row.textContent.includes('立即生效') &&
    !row.textContent.includes('待重启，查看差异');
}, '补图阈值保存后立即生效');
""",
            )
            assert browser.evaluate("document.documentElement.scrollWidth <= innerWidth")
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (tmp_path / f"runtime-settings-{width}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            settings_value(browser, "补图匹配阈值", "1.8")
            _evaluate(
                browser, "link('/overview').click(); await wait(() => heading('总览'), 'overview');"
            )
            _evaluate(
                browser, "link('/config').click(); await wait(() => heading('设置'), 'settings');"
            )
            _evaluate(
                browser,
                """
const tab = await wait(() => [...document.querySelectorAll('.config-sections button')]
  .find(node => node.firstElementChild?.textContent === '图片与表情' &&
    node.querySelector('.count')?.textContent === '改了 1 项' && !node.closest('[inert]')),
  '图片与表情草稿分区');
tab.click();
""",
            )
            assert (
                browser.evaluate("document.querySelector('[aria-label=\"补图匹配阈值\"]').value")
                == "1.8"
            )
            writes = len(fixture.config_writes)
            activate(browser, "放弃修改")
            activate(browser, "继续编辑")
            assert browser.evaluate("document.body.textContent.includes('未保存 1 项')")
            activate(browser, "放弃修改")
            _evaluate(
                browser,
                """
const confirm = await wait(() => [...document.querySelectorAll('dialog[open] button')]
  .find(node => node.ariaLabel === '放弃修改'), 'discard dialog');
confirm.click();
""",
            )
            _evaluate(
                browser,
                "await wait(() => text('未保存 0 项') && "
                "document.querySelector('[aria-label=\"补图匹配阈值\"]').value === '0.7',"
                "'discard');",
            )
            assert len(fixture.config_writes) == writes
            activate(browser, "恢复补图匹配阈值默认值")
            activate(browser, "确认恢复")
            _evaluate(
                browser,
                "await wait(() => text('已恢复默认，已生效。') && "
                "document.querySelector('[aria-label=\"补图匹配阈值\"]').value === '0.42',"
                "'single threshold reset');",
            )
            config = fixture.service.view_runtime()["config"]
            assert config["heartbeat"]["qq_emoji_semantic_threshold"] == 0.30
            settings_value(browser, "补图匹配阈值", "0.7")
            _evaluate(
                browser, "await wait(() => text('配置已保存（改了 1 项）'), 'threshold save');"
            )
            writes = len(fixture.config_writes)
            activate(browser, "基础设置")
            settings_value(browser, "界面字体", "system")
            assert browser.evaluate("document.documentElement.dataset.font") == "system"
            settings_value(browser, "排版密度", "spacious")
            assert browser.evaluate("document.documentElement.dataset.density") == "spacious"
            assert not browser.evaluate(
                "!!document.querySelector('[aria-label=撤销字体修改],[aria-label=撤销密度修改]')"
            )
            assert browser.evaluate("!!document.querySelector('[aria-label=恢复界面字体默认值]')")
            activate(browser, "高级设置")
            activate(browser, "恢复全站普通偏好")
            _evaluate(
                browser,
                "await wait(() => document.querySelector('dialog[open]'), 'restore dialog');",
            )
            activate(browser, "取消")
            assert len(fixture.config_writes) == writes
            activate(browser, "恢复全站普通偏好")
            _form(browser, GOOD)
            _evaluate(
                browser,
                "await wait(() => text('已恢复核对过的设置') && "
                "document.documentElement.dataset.font === 'system', 'restore all');",
            )
            config = fixture.service.view_runtime()["config"]
            assert config["heartbeat"]["qq_emoji_followup_threshold"] == 0.42
            assert fixture.service.runtime.heartbeat.qq_emoji_followup_threshold == 0.42
            assert config["log_level"] == "INFO"
            assert config["qq"]["account_id"] == "9000"
            assert browser.evaluate("localStorage.getItem('aureus-font')") == "system"


@pytest.mark.parametrize("width", [375, 1280])
def test_runtime_config_login_returns_to_settings(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, width, 820) as browser,
    ):
        _navigate(browser, "/#config", location="/auth")
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/auth' && "
            "new URLSearchParams(location.search).get('next') === '/config', '设置书签登录回跳');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/config' && heading('设置'), '登录回到设置');",
        )
        activate(browser, "高级设置")
        with fixture.expire_on_restore("log_level"):
            _evaluate(
                browser,
                "const restore = await wait(() => {"
                "  const control = document.querySelector("
                "'button[aria-label=\"恢复日志级别默认值\"]');"
                "  return control && !control.closest('[inert]') && control;"
                "}, '恢复日志级别按钮'); restore.click();"
                "await wait(() => document.querySelector('dialog[open]'), '恢复单项确认框');"
                "button('确认恢复').click();"
                "await wait(() => location.pathname === '/auth' && "
                "new URLSearchParams(location.search).get('next') === '/config', "
                "'401 保留设置地址');",
            )
        _form(browser, GOOD)
        _evaluate(
            browser,
            "await wait(() => location.pathname === '/config' && heading('设置'), "
            "'401 后返回设置');",
        )


def test_qq_cooldowns_keep_legacy_value_and_save_and_restore_independently(
    tmp_path: Path, built_console: None
) -> None:
    followup_title = "正文补图冷却（秒）"
    duel_title = "自动斗图冷却（秒）"
    followup_field = "qq_emoji_followup_cooldown_seconds"
    duel_field = "qq_emoji_duel_cooldown_seconds"

    with app_fixture(tmp_path) as (origin, fixture, _sessions):
        assert fixture.service is not None
        paths = fixture.service.paths
        paths.runtime_config_file.write_text(
            f"[heartbeat]\n{followup_field} = 75.0\n", encoding="utf-8"
        )
        with _console_browser(tmp_path / "browser", origin, 1280, 820) as browser:

            def open_qq_settings() -> None:
                _navigate(browser, "/config")
                activate(browser, "图片与表情")

            def check_values(followup: float, duel: float) -> None:
                _evaluate(
                    browser,
                    f"""
const names = [{json.dumps(followup_title)}, {json.dumps(duel_title)}];
const values = [{followup}, {duel}];
await wait(() => names.every((name, index) => {{
  const field = document.querySelector(`input[type=number][aria-label="${{name}}"]`);
  return field && !field.disabled && field.value !== '' && Number(field.value) === values[index];
}}), 'QQ cooldown values');
""",
                )
                loaded = load_runtime_config(paths).heartbeat
                assert loaded.qq_emoji_followup_cooldown_seconds == followup
                assert loaded.effective_qq_emoji_duel_cooldown_seconds == duel

            _navigate(browser, "/auth?next=/config", location="/auth")
            _form(browser, GOOD)
            _wait_head(browser, "设置")
            activate(browser, "图片与表情")
            check_values(75, 75)
            for title, field, value, expected in (
                (followup_title, followup_field, 30, (30, 75)),
                (duel_title, duel_field, 210, (30, 210)),
            ):
                settings_value(browser, title, str(value))
                _evaluate(
                    browser, "await wait(() => text('配置已保存（改了 1 项）'), 'cooldown save');"
                )
                endpoint, change = fixture.config_writes[-1]
                assert endpoint == "/api/config" and change["changes"] == {
                    "heartbeat": {field: value}
                }
                assert change["expected"] == {f"heartbeat.{field}": 75}
                open_qq_settings()
                check_values(*expected)

            for title, field, expected in (
                (followup_title, followup_field, (60, 210)),
                (duel_title, duel_field, (60, 180)),
            ):
                activate(browser, f"恢复{title}默认值")
                activate(browser, "确认恢复")
                _evaluate(
                    browser,
                    "await wait(() => text('已恢复默认，已生效。'), 'restored');",
                )
                endpoint, change = fixture.config_writes[-1]
                assert (
                    endpoint == "/api/config/restore-default"
                    and change["field"] == f"heartbeat.{field}"
                )
                assert change["expected"] == {
                    f"heartbeat.{field}": 30 if field == followup_field else 210
                }
                check_values(*expected)
                open_qq_settings()
                check_values(*expected)


def test_session_edits_survive_independent_saves_and_live_reads(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const baseFetch = window.fetch;
const session = window.sessionTest = {
  get dialog() { return document.querySelector('[aria-label=关闭会话设置]')?.closest('dialog'); },
  snapshot: {enabled:true, manual_prompt:'', learning_enabled:false, notes_locked:false,
    notes:[], audit:[]},
  writes: [], hold:false, denied:false, fail:false, readError:true,
  type(index, value) {
    const field = this.dialog.querySelectorAll('textarea')[index];
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(field,value);
    field.dispatchEvent(new Event('input',{bubbles:true}));
  },
  draft(index) { return this.dialog.querySelectorAll('textarea')[index].value; }
};
window.fetch = async (input, options) => {
  const path = new URL(input, location.href).pathname;
  if (!path.startsWith('/api/sessions/')) return baseFetch(input, options);
  if (session.denied) return Response.json({detail:'无法访问本会话'}, {status:403});
  if (session.readError) return Response.json({detail:'合成读取失败'}, {status:500});
  if (options?.method && options.method !== 'GET') {
    session.writes.push(path);
    const body = JSON.parse(options.body || '{}');
    if (session.fail) return Response.json({detail:'合成写入失败'}, {status:409});
    if (path.endsWith('/settings')) Object.assign(session.snapshot, body);
    if (path.endsWith('/notes/3')) {
      session.snapshot.notes[1].content = body.content;
      return Response.json({id:3});
    }
    if (path.endsWith('/notes')) {
      session.snapshot.notes.push({id:3,content:body.content,source:'user'});
      return Response.json({id:3});
    }
  }
  if (session.hold) await new Promise(resolve => { session.release = resolve; });
  return Response.json(session.snapshot);
};
""",
        )
        login_to_inbox(browser)
        activate(browser, "进入 QQ 会话")
        _evaluate(browser, "await wait(() => text('群聊合成正文'), 'initial group thread');")
        activate(browser, "打开「合成私聊」会话设置")
        _evaluate(
            browser,
            """
const form = sessionTest;
const receipt = (corner, value) => [...document.querySelectorAll(
  '[data-corner=' + corner + '] .notice-card:not([inert])'
)].some(card => card.innerText.includes(value));
const retryButton = () => form.dialog?.querySelector('[aria-label=重试]');
await wait(() => retryButton() && receipt('bottom', '合成读取失败'), 'session read failed');
const retry = retryButton();
if (form.dialog.querySelector('.ui-dialog-body').innerText.includes('合成读取失败'))
  throw Error('inline error');
if (!retry.hasAttribute('data-circular')) throw Error('square retry');
form.readError = false; form.hold = true;
retry.click();
await wait(() => form.release && retry.getAttribute('aria-busy') === 'true', 'held retry');
if (retryButton() !== retry) throw Error('retry disappeared while reading');
form.hold = false; form.release(); delete form.release;
await wait(() => form.dialog?.querySelector('textarea'), 'session settings');
if (!text('群聊合成正文') || text('私聊合成正文')) throw Error('gear changed thread');
const learningLink = sessionTest.dialog?.querySelector('a[href^="/learning"]');
if (!learningLink ||
    !new URL(learningLink.href).searchParams.get('expressionScope').startsWith('chat:') ||
    !text('获准的 QQ 来信仍会记录') || !text('保留已学内容')) throw Error('scope and permissions');
if (form.dialog.querySelector('.ui-region-feedback, .ui-field-error'))
  throw Error('empty feedback row');
if (!form.dialog.textContent.includes('新增注意事项') ||
    /暂无会话注意事项|修改历史|暂无修改记录/.test(form.dialog.textContent))
  throw Error('unexpected empty notes or history');
form.snapshot.notes.push({id:1,content:'原始注意事项',source:'user'});
form.snapshot.audit.push({id:2,action:'update',before_content:'旧值',after_content:'新值'});
form.hold = true;
form.type(1, '新注意事项');
await wait(() => form.release, 'held readback');
form.type(0, '更新后的提示词');
form.type(1, '下一条');
form.hold = false; form.release();
if (form.draft(0) !== '更新后的提示词' || form.draft(1) !== '下一条')
  throw Error('readback erased edits');
await wait(() => receipt('top', '会话设置已保存。') && receipt('top', '会话注意事项已更新。'),
  'both saved');
if (form.dialog.querySelector('.ui-dialog-body').innerText.includes('已保存。'))
  throw Error('duplicate receipt in the form');
if (form.snapshot.notes.length !== 2 || form.snapshot.notes[1].content !== '下一条'
    || form.snapshot.manual_prompt !== '更新后的提示词') throw Error('late note edit');
button('完成编辑').click();
button('撤销设置修改').click();
await wait(() => form.snapshot.manual_prompt === '' && button('撤销设置修改'), 'undo');
form.fail = true;
form.type(0, '本地未提交');
form.type(1, ' ');
if (receipt('top', '会话设置已保存。') || receipt('top', '会话注意事项已更新。'))
  throw Error('stale receipt');
const validation = form.dialog.querySelector('.ui-field-description [role=alert]');
if (!form.dialog.querySelector('textarea[aria-invalid=true]') ||
    !validation?.innerText.includes('注意事项不能为空'))
  throw Error('missing local validation');
await wait(() => receipt('bottom', '合成写入失败') && receipt('bottom', '草稿已保留'),
  'failed edit');
form.snapshot.enabled = false;
form.snapshot.manual_prompt = '远程变更';
""",
        )
        fixture.live.publish(
            LiveEvent("inbox", {"session_settings": True, "conversation": PRIVATE})
        )
        _evaluate(
            browser,
            """
await wait(() => !sessionTest.dialog?.querySelector('[role=switch]').checked,
  'live setting');
if (sessionTest.draft(0) !== '本地未提交' || sessionTest.draft(1) !== ' ')
  throw Error('live refresh erased drafts');
sessionTest.dialog.dispatchEvent(new Event('cancel', {cancelable:true}));
await wait(() => button('继续编辑'), 'dismiss guard');
button('继续编辑').click();
if (sessionTest.draft(0) !== '本地未提交') throw Error('cancel erased drafts');
sessionTest.dialog?.querySelector('a[href^="/learning"]').click();
await wait(() => text('离开会话设置？') && button('继续编辑'), 'navigation guard');
button('继续编辑').click();
await wait(() => !text('离开会话设置？') && location.pathname === '/inbox', 'remain in editor');
if (sessionTest.draft(0) !== '本地未提交') throw Error('navigation erased drafts');
button('清空草稿').click();
button('放弃会话设置草稿').click();
await wait(() => sessionTest.draft(0) === '远程变更', 'draft discarded');
""",
        )
        activate(browser, "编辑注意事项 1")
        activate(browser, "取消编辑")
        activate(browser, "移除注意事项 1")
        activate(browser, "取消")
        _evaluate(browser, "sessionTest.dialog?.querySelector('summary').click();")
        activate(browser, "恢复此操作前")
        activate(browser, "取消")
        assert browser.evaluate("sessionTest.writes.length") == 5
        browser.evaluate("sessionTest.denied = true")
        fixture.live.publish(
            LiveEvent("inbox", {"session_settings": True, "conversation": PRIVATE})
        )
        _evaluate(
            browser,
            """
await wait(() => text('无法访问本会话') && !sessionTest.dialog?.querySelector('textarea'),
  'revoked settings');
if (text('原始注意事项')) throw Error('stale notes after revocation');
""",
        )


@pytest.mark.parametrize("width", [390, 1280])
def test_real_inbox_candidate(tmp_path: Path, built_console: None, width: int) -> None:
    with app_fixture(tmp_path) as (origin, fixture, sessions):
        assert fixture.group_allowed
        with _console_browser(tmp_path / "browser", origin, width, 820) as browser:
            login_to_inbox(browser)
            _wait_head(browser, "平台桌面")
            _evaluate(
                browser,
                """
// 首帧按单列占位，ResizeObserver 测量桌面后才会分配第二列。
await wait(() => button('QQ 空间')?.style.gridColumn === '2', '平台桌面按实宽分列');
const qq = button('QQ').getBoundingClientRect();
const space = button('QQ 空间').getBoundingClientRect();
if (qq.x >= space.x || qq.height !== space.height || qq.width !== space.width ||
    qq.top !== space.top || qq.height < 100)
  throw Error('unaligned platform tiles ' + JSON.stringify([qq, space]));
""",
            )
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (tmp_path / f"inbox-platform-{width}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            activate(browser, "QQ")
            _evaluate(browser, "await wait(() => text('群聊合成正文'), 'group message');")
            if width == 390:
                assert (
                    browser.evaluate(
                        "getComputedStyle(document.querySelector('.ui-thread-list')).display"
                    )
                    == "none"
                )
            _evaluate(
                browser,
                """
const figure = await wait(() => document.querySelector('.ui-media'), '图片区域');
figure.scrollIntoView({block:'center'});
await wait(() => {
  const img = figure.querySelector('img');
  return img?.complete && img.naturalWidth;
}, 'image');
""",
            )
            _evaluate(
                browser,
                """
const preview = await wait(() => {
  const node = document.querySelector('.ui-media-thumbnail button');
  return node?.getClientRects().length && !node.closest('[inert]') && node;
}, '图片预览按钮可交互');
preview.focus();
if (document.activeElement !== preview) {
  throw Error(`缩略图未获得焦点：${document.activeElement.outerHTML.slice(0, 100)}`);
}
preview.click();
await wait(() => document.querySelector('.ui-media dialog:modal'), '图片预览打开');
""",
            )
            browser.command(
                "Input.dispatchKeyEvent", type="rawKeyDown", key="Escape", windowsVirtualKeyCode=27
            )
            browser.command(
                "Input.dispatchKeyEvent", type="keyUp", key="Escape", windowsVirtualKeyCode=27
            )
            _evaluate(
                browser,
                "await wait(() => !document.querySelector('.ui-media dialog:modal') && "
                "document.activeElement.matches('.ui-media-thumbnail button'), "
                "'预览关闭后还原焦点');",
            )
            activate(browser, "查看图片说明")
            _evaluate(browser, "await wait(() => text('合成说明'), 'description');")
            assert fixture.media[0]["account_id"] == "synthetic"
            screenshot = browser.command("Page.captureScreenshot", format="png")
            (tmp_path / f"inbox-thread-{width}.png").write_bytes(
                base64.b64decode(screenshot["data"])
            )
            _evaluate(
                browser,
                """
const review = await wait(() => button('查看旧历史清理提议'), 'cleanup proposal');
const pane = document.querySelector('.ui-thread-pane .ui-toolbar-body');
if (pane.clientHeight < pane.closest('.ui-thread-pane').clientHeight / 2 ||
    document.querySelector('[aria-label=旧历史清理] input'))
  throw Error('proposal obscures messages');
review.click();
const input = await wait(() => document.querySelector('[aria-label=旧历史清理] dialog:modal input'),
  'cleanup preview');
if (!input.labels[0].innerText.includes('当前网页密码') ||
    !text('永久删除 2 条本地收发原件') || !text('从图片搜索移除 1 项') ||
    !text('保留时间线') || !text('不会撤回 QQ')) throw Error('incomplete preview');
document.querySelector('[aria-label=旧历史清理] dialog details').open = true;
const facts = [...document.querySelectorAll('[aria-label=旧历史清理] details dt')];
const value = name => facts.find(item => item.textContent === name)?.nextElementSibling.textContent;
if (value('原件水位') !== '10' || value('关联图片向量') !== undefined)
  throw Error('missing water mark or duplicated image count');
input.value = 'synthetic-cancel';
button('取消').click();
await wait(() => !document.querySelector('[aria-label=旧历史清理] input'), 'password cleared');
""",
            )
            if width == 390:
                activate(browser, "返回会话列表")
                assert (
                    browser.evaluate(
                        "getComputedStyle(document.querySelector('.ui-thread-list')).display"
                    )
                    != "none"
                )
            _evaluate(
                browser,
                "(await wait(() => [...document.querySelectorAll('.ui-thread-list button')]"
                ".find(node => node.innerText.includes('合成私聊')), 'private')).click();",
            )
            _evaluate(
                browser,
                "await wait(() => text('私聊合成正文') && !text('群聊合成正文'),"
                "'switch without old body');"
                "const score = document.querySelector('.ui-thread-score');"
                "if (score.textContent !== '会话亲和度 0') throw Error('Stale group affinity');",
            )
            assert fixture.posts == []
            if width == 390:
                activate(browser, "返回会话列表")
            _evaluate(
                browser,
                "(await wait(() => [...document.querySelectorAll('.ui-thread-list button')]"
                ".find(node => node.innerText.includes('合成群聊')), 'group')).click();",
            )
            _evaluate(
                browser,
                "(await wait(() => button('查看旧历史清理提议'), 'fresh proposal')).click();"
                "const input = await wait(() => "
                "document.querySelector('[aria-label=旧历史清理] input'),"
                "'cleanup preview'); if (input.value) throw Error('stale password');"
                f"input.value = {json.dumps(GOOD)}; button('确认清理本地旧历史').click();",
            )
            _evaluate(
                browser,
                "await wait(() => text('已确认清理后的原件') && "
                "!document.querySelector('figure img'), 'confirmed and refetched');",
            )
            assert len(fixture.posts) == 1
            deadline = monotonic() + 5
            while not fixture.live.subscriber_count:
                assert monotonic() < deadline
                sleep(0.02)
            observed = len(fixture.paths)
            fixture.group_affinity = 50
            fixture.live.publish(
                LiveEvent("timeline", {"event_type": "reply_delivered", "id": 101})
            )
            deadline = monotonic() + 5
            while not any(path == "/api/inbox/messages" for path, _ in fixture.paths[observed:]):
                assert monotonic() < deadline
                sleep(0.03)
            _evaluate(
                browser,
                "await wait(() => document.querySelector('.ui-thread-score')?.textContent"
                " === '会话亲和度 50', 'live catalog affinity');",
            )
            fixture.cleaned = False
            fixture.live.publish(LiveEvent("resync"))
            _evaluate(
                browser,
                "await wait(() => {const img = document.querySelector('figure img');"
                "return img?.complete && img.naturalWidth;}, 'authorized media again');",
            )
            activate(browser, "查看图片说明")
            _evaluate(
                browser, "await wait(() => text('合成说明'), 'authorized description again');"
            )
            _evaluate(
                browser,
                "document.querySelector('.ui-media-thumbnail button').click();"
                "await wait(() => document.querySelector('dialog[open] img')?.naturalWidth,"
                "'撤权前打开原图');"
                "window.previewURL = document.querySelector('dialog[open] img').src;",
            )
            fixture.group_allowed = False
            fixture.live.publish(LiveEvent("resync"))
            _wait_head(browser, "平台桌面")
            assert not browser.evaluate(
                "document.body.textContent.includes('群聊合成正文') || "
                "document.body.textContent.includes('合成说明') || "
                "!!document.querySelector('figure img')"
            )
            _evaluate(
                browser,
                "if (document.querySelector('dialog[open]')) throw Error('撤权仍打开预览');"
                "if (await fetch(previewURL).then(() => true, () => false)) "
                "throw Error('撤权未释放原图 URL');",
            )
            sessions.revoke_all()
            fixture.live.publish(LiveEvent("resync"))
            _evaluate(
                browser,
                "await wait(() => location.pathname === '/auth' && "
                "location.search.includes('inbox'), 'API 401 redirects back to inbox login');",
            )
            _form(browser, GOOD)
            _wait_head(browser, "平台桌面")


def test_inbox_media_unauthorized_uses_the_request_session(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1280, 820) as browser,
    ):
        login_to_inbox(browser)
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            r"""
window.mediaResponse = 'hold';
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (!/\/api\/inbox\/messages\/\d+\/images\/0$/.test(path)) return originalFetch(input, init);
  if (window.mediaResponse === 'hold') return new Promise(resolve => {
    window.oldMediaSignal = init.signal;
    window.finishOldMedia = () => resolve(Response.json({}, {status: 401}));
  });
  if (window.mediaResponse === 'nonimage') return Promise.resolve(Response.json({}));
  return Promise.resolve(Response.json({}, {status: 401}));
};
""",
        )
        activate(browser, "QQ")
        _evaluate(browser, "await wait(() => window.finishOldMedia, '旧媒体请求');")
        _evaluate(
            browser,
            "button('退出登录').click(); await wait(() => heading('登录 Aureus'), '退出');"
            "await wait(() => window.oldMediaSignal.aborted, '旧媒体请求取消');"
            "window.mediaResponse = 'nonimage';",
        )
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        activate(browser, "QQ")
        _evaluate(
            browser,
            """
await wait(() => text('服务未返回支持的图片。') && text('群聊合成正文'), '媒体预览错误');
window.finishOldMedia();
await new Promise(resolve => setTimeout(resolve, 0));
if (heading('登录 Aureus') || !text('群聊合成正文')) throw Error('旧请求影响了新会话');
window.mediaResponse = 'unauthorized';
button('重试图片').click();
await wait(() => heading('登录 Aureus') && text('登录已失效'), '当前媒体 401 重新登录');
""",
        )


class InboxSuggestionHeartbeat(FakeHeartbeat):
    def live_round_snapshot(self, conversation: ConversationKey | None = None) -> dict | None:
        if conversation != ConversationKey(**GROUP):
            return None
        return {
            "id": 100,
            "conversation": GROUP,
            "started_at": NOW.isoformat(),
            "calls": [
                {
                    "organ": "replyer",
                    "label": "回复器",
                    "model": "",
                    "status": "running",
                    "duration_ms": 830,
                    "reason": "",
                }
            ],
            "tools": [],
            "stage_timings": {"inbox_wait_ms": 1, "debounce_ms": 0, "channel_wait_ms": 0},
            "total_first_token_ms": None,
            "total_end_to_end_ms": None,
            "suggestion": {
                "should_reply": True,
                "monologue": "我想问对方读了哪一本。",
                "intent": "追问",
                "reason": "合成原因",
                "length": None,
            },
        }


def test_inbox_shows_live_monologue_in_selected_conversation(
    tmp_path: Path, built_console: None
) -> None:
    with (
        app_fixture(tmp_path, heartbeat=InboxSuggestionHeartbeat()) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 390, 844) as browser,
    ):
        _set_motion_preference(browser, reduced=False)
        login_to_inbox(browser)
        _wait_head(browser, "平台桌面")
        activate(browser, "QQ")
        _evaluate(browser, "await wait(() => text('待机中'), 'group activity ready');")
        assert (
            browser.evaluate(
                "(() => { const dot = document.querySelector('.ui-activity-idle i'); "
                "const style = getComputedStyle(dot); "
                "return style.animationName === 'motion-pixel-step' && "
                "style.animationDuration === "
                "style.getPropertyValue('--motion-activity-duration').trim(); })()"
            )
            is True
        )
        _set_motion_preference(browser, reduced=True)
        assert (
            browser.evaluate(
                "getComputedStyle(document.querySelector('.ui-activity-idle i')).animationName"
            )
            == "none"
        )
        deadline = monotonic() + 5
        while not fixture.live.subscriber_count:
            assert monotonic() < deadline
            sleep(0.02)
        fixture.live.publish(LiveEvent("round", {"active": True, "conversation": GROUP}))
        _evaluate(
            browser,
            """
const activity = document.querySelector('[aria-label="AI伙伴活动"]');
await wait(() => activity?.textContent.includes('我想问对方读了哪一本。'),
  'selected group live monologue');
if (!activity.textContent.includes('内心独白')) {
  throw Error('scoped reply monologue missing');
}
const generation = activity.querySelector('[data-tone="running"]:has(.ui-stage-cursor)');
if (!generation?.innerText.includes('生成回复') || !generation.innerText.includes('0.8 秒')) {
  throw Error('replyer should still be running');
}
const monologue = [...activity.querySelectorAll('details.ui-stage-row')]
  .find(row => row.querySelector('.ui-stage-label').innerText === '内心独白');
if (!monologue || monologue.open || activity.innerText.includes('我想问对方读了哪一本。'))
  throw Error('monologue is not collapsed by default');
monologue.querySelector('summary').click();
await wait(() => monologue.open && monologue.innerText.includes('我想问对方读了哪一本。'),
  'open the scoped monologue');
if (activity.querySelector('.ui-activity-idle')) throw Error('待机动画仍在真实轮次中播放');
""",
        )


FETCH_METRICS = r"""
window.inboxReads = [];
window.inboxFailures = [];
window.inboxCancellations = [];
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (!path.startsWith('/api/')) return originalFetch(input, init);
  const method = init?.method ?? (input instanceof Request ? input.method : 'GET');
  if (method.toUpperCase() === 'GET') inboxReads.push(path);
  return originalFetch(input, init).then(response => {
    if (!response.ok) inboxFailures.push([path, response.status]);
    return response;
  }, error => {
    (error.name === 'AbortError' ? inboxCancellations : inboxFailures).push([path, String(error)]);
    throw error;
  });
};
"""
PLATFORM_READY = """
const platformReady = () => location.pathname === '/inbox' && heading('平台桌面') &&
  document.querySelector('button[aria-label="进入 QQ 会话"]')?.getClientRects().length;
const painted = () => new Promise(resolve =>
  requestAnimationFrame(() => requestAnimationFrame(resolve)));
"""


class InboxFirstPaintSample(TypedDict):
    ready_ms: float
    painted_ms: float
    total_ms: float
    navigation: dict[str, float]
    resources: list[dict[str, str | float]]
    probe: dict[str, object]


class InboxCachedSample(TypedDict):
    overview_ms: float
    navigation_ms: float
    paint_ms: float
    total_ms: float
    overview_gets: list[str]
    inbox_gets: list[str]


class InboxMetrics(TypedDict):
    p95: float
    min: float
    max: float
    thread: float
    cached_gets: list[str]
    cached_samples: list[InboxCachedSample]
    cancelled_background_reads: int


@pytest.mark.parametrize("width", [375, 1280])
def test_inbox_first_paint_and_twenty_cached_returns(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _sessions),
        _console_browser(tmp_path / "browser", origin, width, 820) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command("Network.enable")
        browser.command("Network.setCacheDisabled", cacheDisabled=True)
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=FIRST_PAINT_PROBE
            + "window.stopInboxProbe = startFirstPaintProbe();"
            + FETCH_METRICS,
        )
        _navigate(browser, "/#inbox", location="/inbox")
        first_samples: list[InboxFirstPaintSample] = []
        for index in range(5):
            if index:
                previous_origin = browser.evaluate("performance.timeOrigin")
                browser.command("Page.reload", ignoreCache=True)
                deadline = monotonic() + 5
                while monotonic() < deadline:
                    try:
                        if browser.evaluate(
                            f"performance.timeOrigin !== {previous_origin} && "
                            "document.readyState !== 'loading'"
                        ):
                            break
                    except AssertionError as error:
                        if "Inspected target navigated or closed" not in str(error):
                            raise
                    sleep(0.02)
                else:
                    pytest.fail("平台首屏未真正重载文档")
            first_samples.append(
                cast(
                    InboxFirstPaintSample,
                    _evaluate(
                        browser,
                        PLATFORM_READY
                        + r"""
await wait(platformReady, '平台首屏');
const ready_ms = performance.now();
await painted();
const painted_ms = performance.now();
if (inboxReads.filter(path => path === '/api/inbox/conversations').length !== 1) {
  throw Error('首屏未恰好读取一次真实会话目录');
}
if (!performance.getEntriesByType('resource').some(entry =>
    /\/console\/assets\/inbox-[\w-]+\.js$/.test(new URL(entry.name).pathname))) {
  throw Error('未发现平台会话懒加载产物');
}
if (inboxFailures.length) throw Error(JSON.stringify(inboxFailures));
const total_ms = performance.now();
const probe = window.stopInboxProbe(total_ms);
const timing = entry => ({start: entry.startTime, request: entry.requestStart,
  response: entry.responseStart, end: entry.responseEnd});
const navigation = timing(performance.getEntriesByType('navigation')[0]);
const resources = [];
for (const entry of performance.getEntriesByType('resource')) {
  const {origin, pathname} = new URL(entry.name);
  if (origin !== location.origin || entry.startTime > total_ms) continue;
  if (pathname.startsWith('/console/assets/') || pathname === '/api/inbox/conversations') {
    resources.push({path: pathname, ...timing(entry)});
  }
}
return {ready_ms, painted_ms, total_ms, navigation, resources, probe};
""",
                    ),
                )
            )
        browser.command("Network.setCacheDisabled", cacheDisabled=False)
        metrics = cast(
            InboxMetrics,
            _evaluate(
                browser,
                PLATFORM_READY
                + """
const overviewReady = () => location.pathname === '/overview' && heading('总览');
const navigate = async (path, ready) => {
  const started = performance.now();
  link(path).click();
  await wait(ready, path);
  const readyAt = performance.now();
  await painted();
  const paintedAt = performance.now();
  return {navigation_ms: readyAt - started, paint_ms: paintedAt - readyAt,
    total_ms: paintedAt - started};
};
await navigate('/overview', overviewReady);
await wait(() => !text('正在读取运行状态') && !text('正在读取活动') && !text('正在读取动态'),
  '总览缓存热身');
await navigate('/inbox', platformReady);
const requests = inboxReads.length;
const cancellations = inboxCancellations.length;
const cached_samples = [];
for (let index = 0; index < 20; index++) {
  const before = inboxReads.length;
  const overview = await navigate('/overview', overviewReady);
  const overviewEnd = inboxReads.length;
  const sample = await navigate('/inbox', platformReady);
  cached_samples.push({...sample, overview_ms: overview.total_ms,
    overview_gets: inboxReads.slice(before, overviewEnd),
    inbox_gets: inboxReads.slice(overviewEnd)});
}
const samples = cached_samples.map(sample => sample.total_ms).sort((left, right) => left - right);
const cached_gets = inboxReads.slice(requests);
const cancelled_background_reads = inboxCancellations.length - cancellations;
const threadStart = performance.now();
document.querySelector('button[aria-label="进入 QQ 会话"]').click();
await wait(() => text('群聊合成正文'), '首个会话真实正文');
await painted();
if (inboxFailures.length) throw Error(JSON.stringify(inboxFailures));
return {p95: samples[Math.ceil(samples.length * .95) - 1], min: samples[0],
  max: samples.at(-1), thread: performance.now() - threadStart,
  cached_gets, cached_samples, cancelled_background_reads};
""",
            ),
        )
        first_reads = [sample["total_ms"] for sample in first_samples]
        report = {
            "width": width,
            "first_paint_ms": first_reads,
            "first_paint_samples": first_samples,
            "cached_returns": 20,
            "cached_p95_ms": metrics["p95"],
            "cached_min_ms": metrics["min"],
            "cached_max_ms": metrics["max"],
            "cached_samples": metrics["cached_samples"],
            "cached_catalog_gets": metrics["cached_gets"].count("/api/inbox/conversations"),
            "cached_all_api_gets": len(metrics["cached_gets"]),
            "cached_api_paths": metrics["cached_gets"],
            "open_thread_ms": metrics["thread"],
            "cancelled_background_reads": metrics["cancelled_background_reads"],
        }
        (tmp_path / "inbox-metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
        assert max(first_reads) <= 1000, first_reads
        assert metrics["p95"] <= 300 and not metrics["cached_gets"], metrics
        assert metrics["thread"] <= 1000, metrics
        assert sum(path == "/api/inbox/conversations" for path, _ in fixture.paths) == 5
        assert any(path == "/api/inbox/messages" for path, _ in fixture.paths)


@pytest.mark.parametrize("reduced", [True, False])
def test_inbox_anchor_across_paging_append_and_resync(
    tmp_path: Path, built_console: None, reduced: bool
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 375, 844) as browser,
    ):
        fixture.pagination_head = 1100
        _set_motion_preference(browser, reduced=reduced)
        login_to_inbox(browser)
        if reduced:
            browser.evaluate("document.body.style.zoom = 2")
        activate(browser, "进入 QQ 会话")
        _evaluate(
            browser,
            """
const list = await wait(() => document.querySelector('[aria-label=会话消息]'), 'message list');
await wait(() => text('合成段落 1100') && list.scrollTop > 0 && !list.closest('[inert]'), 'tail');
await document.fonts.ready;
list.scrollTop = 0;
const row = list.querySelector('[data-message-key="inbox:1001"]');
const offset = () => row.getBoundingClientRect().top - list.getBoundingClientRect().top;
const start = offset();
window.reading = {list, row, offset, start};
button('加载更早的消息').click();
await wait(() => text('合成段落 951') && list.scrollTop > 0, 'earlier page');
if (Math.abs(start - offset()) > 1)
  throw Error(JSON.stringify({start, end:offset(), top:list.scrollTop,zoom:list.currentCSSZoom}));
const range = new Range();
range.selectNodeContents(row.querySelector('.ui-message-bubble'));
getSelection().removeAllRanges();
getSelection().addRange(range);
""",
        )
        for topic in ("inbox", "resync"):
            fixture.pagination_head += 1
            fixture.live.publish(LiveEvent(topic, {"conversation": GROUP}))
            _evaluate(
                browser,
                """
const {list, row, offset, start} = window.reading;
await wait(() => text('合成段落 HEAD'), 'newest message');
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
if (!row.isConnected || Math.abs(start - offset()) > 1 ||
    getSelection().toString() !== '合成段落 1001')
  throw Error(JSON.stringify({newest: HEAD, connected: row.isConnected, start,
    offset: offset(), length:getSelection().toString().length, top:list.scrollTop}));
""".replace("HEAD", str(fixture.pagination_head)),
            )
        browser.evaluate("window.reading.beforeY = window.reading.list.getBoundingClientRect().top")
        fixture.catalog_error = True
        fixture.live.publish(LiveEvent("inbox", {"conversation": GROUP}))
        _evaluate(
            browser,
            """
const {row, offset, start, list} = window.reading;
const feedback = document.querySelector('[aria-label=平台会话]');
const retry = await wait(() => feedback.querySelector('[aria-label=重试]'), 'catalog retry');
const header = feedback.closest('header');
const initial = list.getBoundingClientRect().top;
if (!row.isConnected || Math.abs(start - offset()) > 1 || header.scrollWidth > header.clientWidth ||
    Math.abs(initial - window.reading.beforeY) > 1)
  throw Error('directory failure shifted the narrow thread');
feedback.querySelector('[aria-label=平台会话详情]').click();
await wait(() => document.querySelector(':popover-open')?.innerText.includes('合成目录同步超时'),
  'failure detail available without reflow');
document.querySelector(':popover-open').hidePopover();
window.reading.failureY = initial;
""",
        )
        fixture.catalog_error = False
        _evaluate(
            browser,
            """
const feedback = document.querySelector('[aria-label=平台会话]');
feedback.querySelector('[aria-label=重试]').click();
await wait(() => feedback.dataset.phase === 'idle', 'retry succeeds');
const {failureY, list} = window.reading;
if (Math.abs(failureY - list.getBoundingClientRect().top) > 1)
  throw Error('directory recovery moved the stream');
""",
        )
