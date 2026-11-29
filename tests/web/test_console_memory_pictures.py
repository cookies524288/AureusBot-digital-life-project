"""图片子视图候选使用合成原图、真实资源接口和独立 Chromium。"""

import base64
import json
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi.staticfiles import StaticFiles
from PIL import Image

from aureus.channels import WebChannel
from aureus.common import ManualClock, WebConfig
from aureus.heartbeat.inbox_images import InboxImageIndex
from aureus.heartbeat.inbox_store import InboxStore
from aureus.heartbeat.live import LiveEvent, LiveEventHub
from aureus.heartbeat.perception import MediaReference, MessageRoute, Perception, TrustLevel
from aureus.memory import MemoryIndex
from aureus.memory.history import HistoricalMemory, MemoryEvidence, MemorySource
from aureus.organs import OrganRequest, OrganResponse
from aureus.timeline import TimelineDatabase, VisibilityScope
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_timeline_api import FAST_HASHER, GOOD, NOW, FakeHeartbeat

pytestmark = pytest.mark.browser
CONSOLE = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/__pictures/src/routes/memory/picture-fixture.html"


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
def _picture_service(tmp_path: Path, assets: Path) -> Iterator[PictureService]:
    clock = ManualClock(NOW)
    database = tmp_path / "pictures.sqlite"
    config = WebConfig()
    sessions = SessionStore(database, clock, config.session_days)
    timeline = TimelineDatabase(database, clock)
    memory = MemoryIndex(database, timeline, clock)
    passwords = PasswordStore(tmp_path / "pictures.argon2", FAST_HASHER)
    passwords.set_password(GOOD)
    sessions.open()
    timeline.open()
    memory.open()
    try:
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
        heartbeat = FakeHeartbeat()
        live = LiveEventHub()
        app = create_app(
            config=config,
            auth=WebAuth(passwords, sessions, LoginLimiter(config, clock)),
            sessions=sessions,
            channel=WebChannel(heartbeat),
            timeline=timeline,
            heartbeat=heartbeat,
            resource_memory=memory,
            resource_images=images,
            resource_memory_dir=archive,
            resource_database=database,
            clock=clock,
            live_events=live,
        )
        app.mount("/__pictures", StaticFiles(directory=assets))
        app.router.routes.insert(0, app.router.routes.pop())
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
            thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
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
const grid = () => document.querySelector('.console-picture-grid');
const tiles = () => [...document.querySelectorAll('.console-picture-tile')];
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
await wait(() => heading('图片记忆') && tiles().length && button('下一页'), '图片首读');
for (const [label, size, pixels] of [['小','small',88], ['中','medium',126]]) {
  button(label).click();
  await wait(() => grid().dataset.size === size && tiles().length &&
    grid().getAttribute('aria-busy') === 'false', '缩略图尺寸切换');
  if (Math.abs(tiles()[0].getBoundingClientRect().height - pixels) > 1) {
    throw Error('缩略图尺寸未应用');
  }
}
button('大').click();
await wait(() => grid().dataset.size === 'large' && button('下一页') &&
  grid().getAttribute('aria-busy') === 'false', '大缩略图');
await availability('archived');
await wait(() => tiles().every(tile => tile.innerText.includes('合成归档图片')), '仅归档图片');
const firstImage = await wait(() => tiles()[0].querySelector('img'), '归档缩略图');
await wait(() => firstImage.complete && firstImage.naturalWidth === 40, '真实原图未读取');
tiles()[0].click();
const detailImage = await wait(() => document.querySelector('dialog[open] img'), '原图详情');
await wait(() => detailImage.complete && detailImage.naturalWidth === 40, '详情原图');
if (!text('图片资产') || !text('有效')) throw Error('详情缺少来源或状态');
button('关闭').click();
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
button('关闭').click(); button('返回图片列表').click();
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
if (document.querySelector('.console-picture-tile, dialog[open]')) throw Error('403 保留图片内容');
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
            browser, "button('搜索').click(); await wait(() => text('需要登录'), '401 未清空');"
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
if (dialog().querySelector('img') || !dialog().innerText.includes('原图未归档')) {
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
