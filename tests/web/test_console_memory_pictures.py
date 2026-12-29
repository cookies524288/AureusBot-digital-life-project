"""图片子视图候选使用合成原图、真实资源接口和独立 Chromium。"""

import base64
import json
import socket
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep
from typing import cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from PIL import Image

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.common.write_queue import DatabaseWriteQueue
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_media_archive import InboxMediaArchive
from aureus.heartbeat.inbox_store import InboxImageNote, InboxStore
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.memory import MemoryIndex
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth
from aureus.web.app_context import WebServiceDeps, WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _wait_for_reload,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser
CONSOLE = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/__pictures/src/routes/memory/picture-fixture.html"
PICTURES_READY = """
const ready = () => text('图片记忆') &&
  document.querySelector('.ui-media-grid[data-size] .ui-media-card');
await wait(ready, '图片页面可操作');
"""


@pytest.fixture(scope="module")
def picture_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("picture-assets")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({base:'/__pictures/',build:"
            f"{{outDir:{json.dumps(output.as_posix())},"
            "rollupOptions:{input:'src/routes/memory/picture-fixture.html'}}});",
        ],
        cwd=CONSOLE,
        check=True,
        timeout=30,
    )
    return output


@dataclass
class PictureService:
    origin: str
    memory: MemoryIndex
    sessions: SessionStore
    live: LiveEventHub
    digest: str


@contextmanager
def _picture_service(
    tmp_path: Path,
    assets: Path | None,
    configure: Callable[[FastAPI], None] | None = None,
    *,
    saved_incoming: bool = False,
) -> Iterator[PictureService]:
    clock = ManualClock(NOW)
    database = tmp_path / "pictures.sqlite"
    config = WebConfig()
    sessions = SessionStore(database, clock, config.session_days)
    write_queue = DatabaseWriteQueue(database)
    timeline = TimelineDatabase(database, clock, write_queue=write_queue)
    memory = MemoryIndex(database, timeline, clock)
    passwords = PasswordStore(tmp_path / "pictures.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    memory.open()
    try:
        timeline.append(
            "woke_up", "图片切页合成记录", ActorType.SYSTEM, visibility=VisibilityScope.USER_ONLY
        )
        with BytesIO() as output:
            Image.new("RGB", (40, 30), "#876b12").save(output, format="PNG")
            image = output.getvalue()
        digest = sha256(image).hexdigest()
        archive = tmp_path / "memory"
        (archive / "attachments").mkdir(parents=True)
        (archive / "attachments" / digest).write_bytes(image)
        memory.publish(
            HistoricalMemory(
                MemorySource("aureus", "memory", "image_assets", (index,)),
                f"合成归档图片{index:02}",
                recorded_at=clock.now(),
                evidence=(MemoryEvidence("attachment_archived", f"attachments/{digest}"),),
            )
            for index in range(24)
        )
        inbox = InboxStore(database, clock)

        async def unused_embedding(_request: OrganRequest) -> OrganResponse:
            raise AssertionError("图片浏览不应调用嵌入模型")

        images = InboxImageIndex(database, unused_embedding, lambda: True, clock=clock)
        for index in range(24):
            attachment = MediaReference("image", f"synthetic-{index:02}")
            message = inbox.add(
                Perception(
                    "qq",
                    "synthetic",
                    "合成图片",
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_USER,
                    route=MessageRoute("synthetic", "private", f"synthetic-{index:02}", str(index)),
                    attachments=(attachment,),
                ),
                conversation_name=f"合成引用会话{index:02}",
            )
            assert message is not None
            images._save(message.id, attachment.file_id, "synthetic-space", (1.0, 0.0))
        reader = None
        if saved_incoming:
            media = InboxMediaArchive(
                database,
                tmp_path / "saved",
                clock,
                max_bytes=1024,
                total_bytes=4096,
                retention_days=1,
            )
            original = inbox.add(
                Perception(
                    "qq",
                    "synthetic",
                    "合成原件",
                    VisibilityScope.USER_ONLY,
                    TrustLevel.VERIFIED_USER,
                    route=MessageRoute("synthetic", "private", "saved", "archive"),
                    attachments=(MediaReference("image", "left"), MediaReference("image", "right")),
                ),
                conversation_name="原件会话",
            )
            assert original is not None
            for position, part in enumerate(original.perception.attachments):
                media.save(original, part, image, "image/png")
                note = InboxImageNote(
                    "vlm", f"合成说明{position}" + ("长图注" * 180 if position else "")
                )
                assert inbox.save_image_note(original.id, original.perception, position, note)

            async def read(
                perception: Perception, part: MediaReference
            ) -> tuple[bytes, str] | None:
                assert original is not None and original.perception == perception
                return media.read(original, part)

            reader = read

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
                session_store=sessions,
                timeline_db=timeline,
                resource_memory=memory,
                resource_images=images,
                resource_memory_dir=archive,
                resource_database=database,
                inbox_store=inbox if saved_incoming else None,
            ),
            services=WebServiceDeps(
                allows_inbox_conversation=lambda key: key.recipient_id == "saved",
                read_inbox_attachment=reader,
            ),
        )
        if assets is not None:
            app.mount("/__pictures", StaticFiles(directory=assets))
            app.router.routes.insert(0, app.router.routes.pop())
        if configure is not None:
            configure(app)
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
                yield PictureService(origin, memory, sessions, live, digest)
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        memory.close()
        timeline.close()
        sessions.close()
        write_queue.close()


CONTROL = """
window.pictureRequests = [];
window.pictureDenied = false;
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (['/api/resources/pictures','/api/resources/images'].includes(url.pathname)) {
    pictureRequests.push(url.pathname + url.search);
    if (pictureDenied) return Promise.resolve(Response.json({detail:'合成图片撤权'}, {status:403}));
  }
  return originalFetch(input, init);
};
"""
INPUT = """
const grid = () => document.querySelector('.ui-media-grid[data-size]');
const tiles = () => [...document.querySelectorAll('.ui-media-grid[data-size] .ui-media-card')];
const fill = (field, value) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
const availability = async value => {
  const select = document.querySelector('select');
  select.value = value; select.dispatchEvent(new Event('change', {bubbles:true}));
  await wait(() => grid()?.getAttribute('aria-busy') === 'false' && tiles().length, '原图筛选');
};
"""


@pytest.mark.parametrize(("width", "dark"), [(1280, False), (390, True)])
def test_picture_candidate_real_catalog_media_filters_density_paging_and_similarity(
    tmp_path: Path, picture_assets: Path, width: int, dark: bool
) -> None:
    with (
        _picture_service(tmp_path, picture_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.get("/api/resources/pictures").status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => text('图片记忆') && tiles().length && button('下一页'), '图片首读');
for (const [label, size, pixels] of [['小','small',88], ['中','medium',126]]) {
  button(label).click();
  await wait(() => grid().dataset.size === size && tiles().length &&
    grid().getAttribute('aria-busy') === 'false', '缩略图尺寸切换');
  if (Math.abs(tiles()[0].getBoundingClientRect().height - pixels) > 1) {
    throw Error('缩略图尺寸未应用');
  }
}
button('大').click();
// 切换尺寸后，网格会先套用新样式，再异步更新每页数量。当前窗口恰好容纳一行大图。
await wait(() => grid().dataset.size === 'large' && button('下一页') &&
  tiles().length === getComputedStyle(grid()).gridTemplateColumns.split(' ').length &&
  grid().getAttribute('aria-busy') === 'false', '大缩略图');
await availability('archived');
await wait(() => tiles().every(tile => tile.innerText.includes('合成归档图片')), '仅归档图片');
const firstImage = await wait(() => tiles()[0].querySelector('img'), '归档缩略图');
await wait(() => firstImage.complete && firstImage.naturalWidth === 40, '真实原图未读取');
const detailTrigger = tiles()[0];
detailTrigger.focus(); detailTrigger.click();
const detailImage = await wait(() => document.querySelector('dialog[open] img'), '原图详情');
await wait(() => detailImage.complete && detailImage.naturalWidth === 40, '详情原图');
if (!text('图片资产') || !text('有效')) throw Error('详情缺少来源或状态');
const close = document.querySelector('[aria-label="关闭图片详情"]');
if (document.activeElement !== close) throw Error('打开后关闭按钮未获焦');
close.click();
await wait(() => !document.querySelector('dialog[open]') &&
  document.activeElement === detailTrigger, '关闭详情并回焦');
await availability('reference');
await wait(() => tiles().every(tile => tile.innerText.includes('合成引用会话')), '仅引用');
const first = tiles()[0].innerText;
button('下一页').click();
await wait(() => tiles().length && tiles()[0].innerText !== first && button('上一页'), '引用分页');
const jump = document.querySelector('[inputmode=numeric]');
fill(jump, '1'); await sleep(16); jump.form.requestSubmit();
await wait(() => tiles()[0]?.innerText === first, '页码跳转');
tiles()[0].click();
(await wait(() => button('查找相似图片'), '相似入口')).click();
await wait(() => pictureRequests.some(url => url.startsWith('/api/resources/images?')) &&
  button('返回图片列表') && tiles().length &&
  grid().getAttribute('aria-busy') === 'false', '真实相似查询');
tiles()[0].click();
await wait(() => document.querySelector('dialog[open]')?.innerText.includes('相似度'), '相似度');
document.querySelector('[aria-label="关闭图片详情"]').click();
button('返回图片列表').click();
await wait(() => document.querySelector('select')?.value === 'reference' && tiles().length,
  '返回保留筛选');
const search = document.querySelector('input[type=search]');
fill(search, 'synthetic-07'); await sleep(16); search.form.requestSubmit();
await wait(() => tiles().length === 1 && tiles()[0].innerText.includes('07'), '按附件搜索');
fill(search, '没有这张图'); await sleep(16); search.form.requestSubmit();
await wait(() => text('没有符合条件的图片'), '搜索空状态');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('图片页横向溢出');
fill(search, ''); await sleep(16); search.form.requestSubmit();
await availability('archived');
await wait(() => tiles().some(tile => tile.querySelector('img')?.naturalWidth === 40), '原图列表');
""",
        )
        if dark:
            _evaluate(browser, "button('切换主题').click();")
        screenshot = tmp_path / f"pictures-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        assert (
            client.get(f"/api/resources/media/{service.digest}").headers["content-type"]
            == "image/png"
        )


def test_picture_candidate_unindexed_archive_uses_authorized_original(
    tmp_path: Path, picture_assets: Path
) -> None:
    with (
        _picture_service(tmp_path, picture_assets, saved_incoming=True) as service,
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
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            INPUT
            + """
await wait(() => tiles().length, '初读');
const search = document.querySelector('input[type=search]');
fill(search, '合成说明'); await sleep(16); search.form.requestSubmit();
// A narrow viewport can already show exactly two unfiltered tiles.
await wait(() => pictureRequests.some(url =>
  new URL(url, location.origin).searchParams.get('q') === '合成说明') &&
  grid()?.getAttribute('aria-busy') === 'false' && tiles().length === 2, '按合成图注搜索');
for (const [position, caption] of ['合成说明0', '合成说明1'].entries()) {
  const title = '【未核实】' + caption;
  const tile = tiles().find(tile => tile.getAttribute('aria-label')?.startsWith(title));
  if (!tile || !tile.innerText.includes(title)) throw Error('须标明未核实说明');
  tile.click();
  const dialog = await wait(() => document.querySelector('dialog[open]'), '打开原件 ' + position);
  await wait(() => dialog.querySelector('img')?.naturalWidth === 40, '从授权会话加载图片');
  if (!dialog.querySelector('img').src.includes('/images/' + position + '?') ||
      dialog.scrollWidth > dialog.clientWidth + 1) throw Error('图片位置或详情宽度错误');
  if (![caption, '原件会话', '尚未建立图片索引'].every(label => dialog.innerText.includes(label))) {
    throw Error('图片详情不匹配');
  }
  if (button('查找相似图片')) throw Error('未建索引图片不能提供相似查询');
  document.querySelector('[aria-label="关闭图片详情"]').click();
  await wait(() => !document.querySelector('dialog[open]'), '关闭详情');
}
if (pictureRequests.some(url => url.startsWith('/api/resources/images?'))) {
  throw Error('未建索引图片触发了相似查询');
}
""",
        )


def test_picture_candidate_resource_frames_permissions_and_off_page_reads(
    tmp_path: Path, picture_assets: Path
) -> None:
    with (
        _picture_service(tmp_path, picture_assets) as service,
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
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, FIXTURE)
        _evaluate(browser, INPUT + "await wait(() => tiles().length, '初读');")
        service.memory.publish(
            [
                HistoricalMemory(
                    MemorySource("aureus", "memory", "image_assets", ("new",)),
                    "合成新增图片",
                    recorded_at=NOW.replace(year=2027),
                    evidence=(
                        MemoryEvidence("attachment_archived", f"attachments/{service.digest}"),
                    ),
                )
            ]
        )
        service.live.publish(LiveEvent("resources", {"resource": "images"}))
        _evaluate(
            browser,
            "await wait(() => text('合成新增图片'), '资源帧未刷新');"
            "button('离开图片').click(); window.readCount = pictureRequests.length;",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            """
await sleep(400);
if (pictureRequests.length !== readCount) throw Error('离页仍读取图片');
button('进入图片').click();
await wait(() => pictureRequests.length > readCount && text('合成新增图片'), '重入未读失效缓存');
window.pictureDenied = true;
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "images"}))
        _evaluate(
            browser,
            """
await wait(() => text('合成图片撤权'), '403 未显示');
if (document.querySelector('.ui-media-grid[data-size] .ui-media-card, dialog[open]'))
  throw Error('403 保留图片内容');
window.readCount = pictureRequests.length;
""",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            """
await sleep(400);
if (pictureRequests.length !== readCount) throw Error('403 后自动重试');
window.pictureDenied = false; button('重新读取').click();
await wait(() => text('合成新增图片'), '恢复后不能手动读取');
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            "document.querySelector('button[aria-label=查询图片记忆]:enabled').click(); "
            "await wait(() => text('需要登录'), '401 未清空');",
        )


def test_picture_details_follow_successful_catalog_revisions(
    tmp_path: Path, picture_assets: Path
) -> None:
    with (
        _picture_service(tmp_path, picture_assets) as service,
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
        original = MemorySource("aureus", "memory", "image_assets", ("revision",))
        service.memory.publish(
            [
                HistoricalMemory(
                    original,
                    "更新前合成图片",
                    recorded_at=NOW.replace(year=2027),
                    evidence=(
                        MemoryEvidence("attachment_archived", f"attachments/{service.digest}"),
                    ),
                )
            ]
        )
        updated_at = NOW.replace(year=2027)
        endpoint = "/api/resources/pictures"
        first = client.get(endpoint, params={"q": "更新前合成图片"})
        assert first.status_code == 200
        [original_entry] = first.json()["items"]
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            """
(await wait(() => button('更新前合成图片'), '更新前卡片')).click();
const image = await wait(() => document.querySelector('dialog[open] img'), '更新前原图');
await wait(() => image.naturalWidth === 40, '原图未加载');
""",
        )
        assert (
            service.memory.publish(
                [HistoricalMemory(original, "移除归档引用后的合成图片", recorded_at=updated_at)]
            )
            == 1
        )
        updated = client.get(endpoint, params={"q": "移除归档引用后的合成图片"})
        assert updated.status_code == 200
        [updated_entry] = updated.json()["items"]
        assert updated_entry["id"] == original_entry["id"] and updated_entry["digest"] is None
        service.live.publish(LiveEvent("resources", {"resource": "images"}))
        _evaluate(
            browser,
            """
const dialog = () => document.querySelector('dialog[open]');
await wait(() => dialog()?.innerText.includes('移除归档引用后的合成图片'), '详情元数据须更新');
const status = [...dialog().querySelectorAll('dt')].find(row => row.innerText === '归档状态');
if (dialog().querySelector('img') || status?.nextElementSibling?.innerText !== '仅有引用') {
  throw Error('原图引用消失后继续显示旧图');
}
""",
        )
        assert (
            service.memory.publish(
                [
                    HistoricalMemory(
                        original, "移除归档引用后的合成图片", recorded_at=NOW - timedelta(days=1)
                    )
                ]
            )
            == 1
        )
        current_page = client.get(endpoint, params={"limit": 12})
        assert current_page.status_code == 200
        assert all(
            (item["kind"], item["id"]) != ("archive", original_entry["id"])
            for item in current_page.json()["items"]
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            """
await wait(() => !document.querySelector('dialog[open]') &&
  !text('移除归档引用后的合成图片'), '正常200目录撤下后关闭旧详情');
""",
        )


@pytest.mark.parametrize(
    ("width", "dark"), [(390, False), (390, True), (1280, False), (1280, True)]
)
def test_console_picture_bookmark_filters_and_cached_navigation(
    tmp_path: Path, built_console: None, width: int, dark: bool
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, "/#images", location="/memory/images")
        first = cast(float, _evaluate(browser, PICTURES_READY + "return performance.now();"))
        assert first <= 1000, f"{width}px 图片旧书签打开 {first:.1f}ms"
        browser.command("Page.reload")
        _wait_for_reload(browser)
        elapsed = cast(float, _evaluate(browser, PICTURES_READY + "return performance.now();"))
        assert elapsed <= 1000, f"{width}px 图片刷新首屏 {elapsed:.1f}ms"
        _evaluate(
            browser,
            PICTURES_READY
            + INPUT
            + """
if (location.hash || !link('/memory/images')) throw Error('旧书签未落到生产图片入口');
if (!link('/memory') || !link('/monitor')) throw Error('其他页面入口被替换');
await availability('reference');
if (!tiles().every(tile => tile.innerText.includes('合成引用会话'))) {
  throw Error('生产入口原图筛选未生效');
}
await availability('archived');
if (!tiles().every(tile => tile.innerText.includes('合成归档图片'))) {
  throw Error('生产入口归档筛选未生效');
}
window.readCount = pictureRequests.length;
""",
        )
        service.memory.publish(
            [
                HistoricalMemory(
                    MemorySource("aureus", "memory", "image_assets", ("live-production",)),
                    "生产入口更新图片",
                    recorded_at=NOW.replace(year=2027),
                    evidence=(
                        MemoryEvidence("attachment_archived", f"attachments/{service.digest}"),
                    ),
                )
            ]
        )
        service.live.publish(LiveEvent("resources", {"resource": "images"}))
        _evaluate(
            browser,
            """
await wait(() => text('生产入口更新图片') && pictureRequests.length > readCount, '生产资源事件');
const request = new URL(pictureRequests.at(-1), location.origin);
if (request.searchParams.get('availability') !== 'archived') throw Error('实时刷新丢筛选');
if (!document.getElementById('console-wait-status').hidden) throw Error('后台资源刷新显示等待');
""",
        )
        browser.evaluate(f"window.pictureDark = {str(dark).lower()}")
        metrics = cast(
            dict[str, float],
            _evaluate(
                browser,
                PICTURES_READY
                + """
const go = async (path, predicate) => {
  const start = performance.now();
  link(path).click();
  await wait(() => location.pathname === path && predicate(), path);
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
};
const picture = () => ready() && text('生产入口更新图片');
const memory = () => heading('长期记忆') && link('/memory/images');
const overview = () => heading('总览') && text('测试状态');
await go('/overview', overview);
if (window.pictureDark) {
  const theme = await wait(() => {
    const toggle = document.querySelector('[aria-label=深色主题]');
    return toggle && !toggle.closest('[inert]') && toggle;
  }, '总览主题按钮');
  if (theme.getAttribute('aria-pressed') !== 'true') theme.click();
}
await go('/memory', memory);
await go('/memory/images', picture);
const before = pictureRequests.length;
const samples = [];
for (let index = 0; index < 20; index++) {
  await go('/memory', memory);
  samples.push(await go('/memory/images', picture));
}
samples.sort((left, right) => left - right);
return {
  p95: samples[Math.ceil(samples.length * .95) - 1],
  requests: pictureRequests.length - before,
};
""",
            ),
        )
        assert metrics["requests"] == 0, metrics
        assert metrics["p95"] <= 300, f"{width}px 图片缓存切页 p95 {metrics['p95']:.1f}ms"
        if dark:
            assert browser.evaluate("document.documentElement.dataset.theme") == "dark"
        _evaluate(
            browser,
            """
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('生产图片页横向溢出');
""",
        )
        screenshot = tmp_path / f"console-pictures-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        print(
            f"{width}px 图片：书签 {first:.1f}ms；刷新 {elapsed:.1f}ms；"
            f"缓存返回 p95 {metrics['p95']:.1f}ms；截图 {screenshot}"
        )


def test_console_picture_bookmark_and_401_return_to_picture_view(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _navigate(browser, "/#images", location="/auth")
        login = """
await wait(() => heading('登录 Aureus') &&
  new URLSearchParams(location.search).get('next') === '/memory/images', '图片认证返回路径');
if (document.querySelector('.ui-media-grid[data-size] .ui-media-card, dialog.ui-drawer')) {
  throw Error('登录页残留图片内容');
}
"""
        _evaluate(browser, login)
        _form(browser, GOOD)
        _evaluate(browser, PICTURES_READY)
        service.sessions.revoke_all()
        _evaluate(
            browser, "document.querySelector('button[aria-label=查询图片记忆]:enabled').click();"
        )
        _evaluate(browser, login)
        _form(browser, GOOD)
        _evaluate(
            browser,
            PICTURES_READY
            + """
if (location.pathname !== '/memory/images') throw Error('401 重登没有回图片页');
""",
        )
