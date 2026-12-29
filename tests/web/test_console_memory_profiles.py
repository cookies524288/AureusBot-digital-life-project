"""画像候选使用独立 Chromium、真实登录与合成人物资料。"""

import base64
import json
import shutil
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat.live import LiveEventHub
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import Browser, start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser
CONSOLE = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/__profiles/src/routes/memory/profile-fixture.html"


@dataclass
class ProfileService:
    origin: str
    sessions: SessionStore
    people: PeopleDirectory
    live: LiveEventHub
    home_requested: Event


@pytest.fixture(scope="module")
def profile_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    node = shutil.which("node")
    assert node and (CONSOLE / "node_modules" / "vite").is_dir(), "先离线 npm ci"
    output = tmp_path_factory.mktemp("profile-assets")
    subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({base:'/__profiles/',build:"
            f"{{outDir:{json.dumps(output.as_posix())},"
            "rollupOptions:{input:'src/routes/memory/profile-fixture.html'}}});",
        ],
        cwd=CONSOLE,
        check=True,
        timeout=30,
    )
    return output


@pytest.fixture(scope="module")
def console_candidate_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    node = shutil.which("node")
    assert node and (CONSOLE / "node_modules" / "vite").is_dir(), "先离线 npm ci"
    output = tmp_path_factory.mktemp("profile-console-assets")
    subprocess.run(
        [
            node,
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({build:{"
            f"outDir:{json.dumps(output.as_posix())},"
            "rollupOptions:{input:'index.html'}}});",
        ],
        cwd=CONSOLE,
        check=True,
        timeout=60,
    )
    return output


def _publish(people: PeopleDirectory) -> None:
    records = [
        HistoricalRecord(
            instance="synthetic",
            kind=HistoricalKind.PROFILE,
            source_key=f"person-{index}",
            subject_key=f"person-{index}",
            name="合成画像甲" if index == 0 else f"合成人物 {index:02}",
            account=("qq", f"synthetic-{index}"),
        )
        for index in range(14)
    ]
    records.extend(
        HistoricalRecord(
            instance="synthetic",
            kind=HistoricalKind.PROFILE_SNAPSHOT,
            source_key=f"snapshot-{version}",
            subject_key="person-0",
            account=("qq", "synthetic-0"),
            name="合成画像甲",
            group_cardname="合成群名片",
            summary=f"合成画像版本 {version}",
            memory_points=[f"合成记忆 {index}" for index in range(32)],
            aliases=["合成来源别名"],
            evidence=["合成证据甲", "合成证据乙"],
            profile_version=version,
            occurred_at=NOW.timestamp() + version,
            expires_at=NOW.timestamp() + 3600,
        )
        for version in (1, 2)
    )
    records.extend(
        HistoricalRecord(
            instance="synthetic",
            kind=HistoricalKind.PROFILE_SNAPSHOT,
            source_key=f"other-{i}",
            subject_key=f"person-{i}",
            summary=f"近况 {i}",
        )
        for i in range(1, 14)
    )
    people.publish_history(records)


@contextmanager
def _profiles_service(
    tmp_path: Path, assets: Path | None, console_assets: Path | None = None
) -> Iterator[ProfileService]:
    database = tmp_path / "profiles.sqlite"
    clock = ManualClock(NOW)
    config = WebConfig()
    people = PeopleDirectory(database, clock)
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    passwords = PasswordStore(tmp_path / "profiles.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    people.open()
    sessions.open()
    timeline.open()
    try:
        _publish(people)
        heartbeat = FakeHeartbeat()
        live = LiveEventHub()
        app = build_web_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            channel=WebChannel(heartbeat),
            heartbeat=heartbeat,
            clock=clock,
            live_hub=live,
            stores=WebStoreDeps(
                timeline_db=timeline,
                session_store=sessions,
                people_directory=people,
            ),
        )
        if assets is not None:
            app.mount("/__profiles", StaticFiles(directory=assets))
            app.router.routes.insert(0, app.router.routes.pop())
        if console_assets is not None:
            app.mount("/console/assets", StaticFiles(directory=console_assets / "assets"))
            app.router.routes.insert(0, app.router.routes.pop())

            async def console_index() -> FileResponse:
                return FileResponse(console_assets / "index.html")

            app.add_api_route("/memory/profiles", console_index, include_in_schema=False)
            app.router.routes.insert(0, app.router.routes.pop())
        home_requested = Event()

        async def observe(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http" and scope["path"] == "/":
                home_requested.set()
            await app(scope, receive, send)

        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(observe, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield ProfileService(origin, sessions, people, live, home_requested)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        sessions.close()
        timeline.close()
        people.close()


INPUT = """
const set = (input, value) => {
  const proto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement : HTMLInputElement;
  Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(input, value);
  input.dispatchEvent(new Event('input', {bubbles:true}));
};
const search = () => document.querySelector('input[type=search]');
const versions = () => document.querySelector('input[type=checkbox]');
"""


@pytest.mark.parametrize("width", [1280, 390])
def test_profile_candidate_search_versions_paging_and_permission(
    tmp_path: Path, profile_assets: Path, width: int
) -> None:
    with (
        _profiles_service(tmp_path, profile_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.get("/api/resources/profiles").status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => heading('维护人物画像') && button('下一页'), '首读缺少分页');
if (document.activeElement !== search()) throw Error('直接打开未聚焦搜索');
if (!versions().checked) throw Error('默认未显示最近三份画像');
button('下一页').click();
await wait(() => text('第 2 / 2 页'), '下一页未读取');
const jump = document.querySelector('[inputmode=numeric]');
set(jump, '1'); await sleep(16); jump.form.requestSubmit();
await wait(() => text('第 1 / 2 页'), '跳页没有生效');
set(search(), '合成群名片'); await sleep(16); search().form.requestSubmit();
await wait(() => text('合成画像版本 2') && text('第 1 / 1 页'), '未按群名片查询');
const profile = document.querySelector('.ui-badge[data-type=profile][data-tone=accent]');
const opener = profile?.closest('button[aria-haspopup=dialog]');
const tag = opener?.querySelector('.ui-preview-details .ui-badge');
if (!tag || getComputedStyle(tag).textOverflow !== 'ellipsis')
  throw Error('Profile type or compact metadata badge missing');
opener.focus(); opener.click();
const drawer = await wait(() => document.querySelector('dialog.ui-drawer[open]'), '打开画像');
const body = drawer.querySelector('[aria-label=画像详情]');
if (!body.contains(document.activeElement))
  throw Error('打开画像后没有聚焦阅读区');
await Promise.all(drawer.getAnimations().map(animation => animation.finished));
const head = drawer.querySelector('.ui-dialog-head');
const close = head.querySelector('[aria-label=关闭编辑]');
const edit = head.querySelector('[aria-label=检修画像]');
if (!close || !edit || drawer.querySelector('.ui-dialog-actions') ||
    drawer.scrollWidth > drawer.clientWidth || body.scrollHeight <= body.clientHeight)
  throw Error('画像抽屉应仅在标题栏显示操作，长画像正文独立滚动');
const title = head.querySelector('h2');
const originalTitle = title.textContent;
const rightGap = () => drawer.getBoundingClientRect().right - close.getBoundingClientRect().right;
const initialGap = rightGap();
for (const name of [originalTitle, '合成超长称呼'.repeat(8)]) {
  title.textContent = name;
  const left = edit.getBoundingClientRect(), right = close.getBoundingClientRect();
  if (title.getBoundingClientRect().right >= left.left || left.right >= right.left ||
      Math.abs(left.top - right.top) > 1 || right.right > innerWidth ||
      Math.abs(rightGap() - initialGap) > 1 || drawer.scrollWidth > drawer.clientWidth)
    throw Error('长短称呼下检修与关闭按钮均应完整并排显示在标题右侧');
}
title.textContent = originalTitle;
const fields = [...drawer.querySelectorAll('dt')];
const identity = fields.find(node => node.innerText === '身份设定')?.nextElementSibling.innerText;
if (!fields.some(node => node.innerText === '称呼') || identity?.includes('称呼：') ||
    !identity?.includes('合成群名片') || !identity.includes('synthetic-0'))
  throw Error('应只在基础信息保留称呼，身份设定保留群名片与账号');
body.scrollTop = body.scrollHeight;
const evidence = fields.at(-1).nextElementSibling;
const last = evidence.getBoundingClientRect(), view = body.getBoundingClientRect();
if (!evidence.innerText.includes('合成证据乙') || last.bottom > view.bottom ||
    drawer.getBoundingClientRect().bottom - view.bottom > 2 ||
    !evidence.contains(document.elementFromPoint(last.left + 5, last.bottom - 5)))
  throw Error('正文应延伸至抽屉底部，最后一行证据应完整可见');
close.click();
await wait(() => !drawer.open && document.activeElement === opener, '关闭后回到原画像');
opener.click();
await wait(() => document.querySelector('dialog.ui-drawer[open]'), '重新打开画像');
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => !document.querySelector('dialog[open]') &&
  document.activeElement.matches('button[aria-haspopup=dialog]'), 'Escape 后回到画像卡片');
versions().click();
await wait(() => !text('合成画像版本 1') && text('合成画像版本 2'), '只看最新版本未生效');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('手机内容横向溢出');
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            INPUT
            + """
set(search(), '权限失效后'); await sleep(16); search().form.requestSubmit();
await wait(() => text('需要登录'), '401 未清掉私有内容');
if (text('合成画像版本')) throw Error('401 后画像仍显示');
""",
        )


def test_profile_candidate_alias_and_previews_use_real_operations(
    tmp_path: Path, profile_assets: Path
) -> None:
    with (
        _profiles_service(tmp_path, profile_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => text('合成画像版本 2'), '未读取最新画像');
set(search(), '合成群名片'); await sleep(16); search().form.requestSubmit();
await wait(() => text('合成画像版本 2') && text('第 1 / 1 页'), '画像筛选');
document.querySelector('[aria-label=人物画像结果] button[aria-haspopup=dialog]').click();
(await wait(() => button('检修画像'), '检修入口')).click();
await wait(() => button('生成预览'), '检修表单未读取');
const aliases = () => document.querySelectorAll('textarea')[1];
if (aliases().value !== '合成来源别名') throw Error('未读取真实别名');
set(aliases(), '合成覆盖别名'); await sleep(16);
const originalFetch = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname.endsWith('/maintenance/preview'))
    return Promise.resolve(Response.json({detail:'合成版本冲突'}, {status:409}));
  return originalFetch(input, options);
};
button('生成预览').click();
await wait(() => text('合成版本冲突') && button('生成预览'), '预览冲突原因');
if (aliases().value !== '合成覆盖别名' || button('确认应用'))
  throw Error('冲突丢失别名草稿或允许应用');
window.fetch = originalFetch;
button('生成预览').click();
await wait(() => button('确认应用') && text('合成覆盖别名') && text('合成来源别名'), '别名预览');
button('返回草稿').click();
await wait(() => aliases()?.value === '合成覆盖别名' && !button('撤销此操作'), '取消保留别名草稿');
button('生成预览').click();
(await wait(() => button('确认应用'), '再次预览')).click();
await wait(() => button('撤销此操作') && aliases()?.value === '合成覆盖别名', '别名未保存');
button('撤销此操作').click();
await wait(() => text('画像检修已撤销') && aliases()?.value === '合成来源别名', '别名未撤销');
set(document.querySelector('textarea'), '合成修正画像'); await sleep(16);
button('生成预览').click();
await wait(() => button('确认应用') && text('合成修正画像'), '生成真实预览');
if (!text('旧画像') || !text('新画像')) throw Error('没有对照');
""",
        )
        assert not client.get("/api/resources/profiles", params={"q": "合成修正画像"}).json()[
            "items"
        ]
        _evaluate(
            browser,
            """
const fetchProfile = window.fetch;
let writes = 0, failRead = true;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname.endsWith('/apply')) writes++;
  if (failRead && url.pathname === '/api/resources/profiles/maintenance') {
    failRead = false;
    return Promise.resolve(Response.json({detail:'合成重读错误'}, {status:500}));
  }
  return fetchProfile(input, options);
};
button('确认应用').click();
await wait(() => findCornerNotice('top', '画像检修已应用') &&
  findCornerNotice('bottom', '合成重读错误') && button('重新读取'),
  '应用回执和重读错误应同时可见');
if (button('确认应用') || button('生成预览')) throw Error('重读失败保留了旧计划');
button('重新读取').click();
await wait(() => button('撤销此操作') && findCornerNotice('top', '画像检修已应用'), '未实际应用');
await wait(() => !text('合成重读错误'), '重读成功后过期错误没有淡出');
if (writes !== 1) throw Error('显式重读重复应用');
window.fetch = fetchProfile;
button('撤销此操作').click();
await wait(() => text('画像检修已撤销') && text('撤销日期'), '未实际撤销');
""",
        )
        _compare_preview(browser, tmp_path, "shared")


def _compare_preview(browser: Browser, tmp_path: Path, edition: str) -> object:
    sample = _evaluate(
        browser,
        INPUT
        + """
const draft = [...document.querySelectorAll('dialog[open] textarea')];
set(draft[0], '合成预览正文：不应用本次修改。');
set(draft[1], '合成甲\\n合成乙');
document.querySelector('dialog[open] fieldset input').click();
button('生成预览').focus(); button('生成预览').click();
await wait(() => button('确认应用'), '尚未收到预览');
const dialog = document.querySelector('dialog[open]');
const body = dialog.querySelector('.ui-dialog-body');
const rect = node => ['x','y','width','height'].map(key => node.getBoundingClientRect()[key]);
const item = element => ({text:element.innerText, rect:rect(element),
  colors:['color','backgroundColor','borderTopColor'].map(key => getComputedStyle(element)[key])});
const old = body.querySelector('[aria-label=旧画像]');
const next = old.nextElementSibling;
if (!old.innerText.includes('合成证据甲') || next.innerText.includes('合成证据甲') ||
    !next.innerText.includes('合成证据乙') || !next.innerText.includes('合成预览正文'))
  throw Error('新旧画像未按草稿展示证据和正文');
return {dialog:rect(dialog), heading:item(dialog.querySelector('.ui-dialog-head h2')),
  body:rect(body),
  before:item(old), after:item(next), back:item(button('返回草稿')),
  apply:item(button('确认应用'))};
""",
    )
    (tmp_path / f"{edition}-preview.png").write_bytes(
        base64.b64decode(browser.command("Page.captureScreenshot")["data"])
    )
    _evaluate(
        browser,
        """
button('返回草稿').click();
const submit = await wait(() => button('生成预览'), '未返回检修草稿');
const areas = [...submit.form.querySelectorAll('textarea')];
const evidence = [...submit.form.querySelectorAll('fieldset input')];
if (areas[0].value !== '合成预览正文：不应用本次修改。' || areas[1].value !== '合成甲\\n合成乙'
  || evidence[0].checked || !evidence[1].checked) throw Error('丢失未提交的草稿');
""",
    )
    return sample
