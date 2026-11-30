"""已发布新壳的人际与画像维护联合路由，使用合成数据和独立 Chromium。"""

import base64
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.people import HistoricalKind, HistoricalRecord
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_profiles import _profiles_service
from tests.web.test_resource_browser import Browser
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1280, 800)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_profiles_list_preserves_original_density(
    tmp_path: Path, built_console: None, width: int, height: int, theme: str
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "browser", service.origin, width, height) as browser,
    ):
        _navigate(browser, "/memory/profiles")
        _form(browser, GOOD)
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        samples = []
        for path, selector in [
            ("/legacy#memory", "#memory-query-profiles .resource-list"),
            ("/memory/profiles", ".console-profile-list"),
        ]:
            _navigate(browser, path)
            if path.startswith("/legacy"):
                _evaluate(
                    browser,
                    "(await wait(() => document.querySelector('[data-memory-query=profiles]'),"
                    "'画像')).click();",
                )
            samples.append(
                _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {theme!r};
const list = await wait(() => document.querySelector({selector!r}), '列表');
await wait(() => list.querySelector('article')?.innerText.includes('合成'), '合成人物');
await document.fonts.ready;
const card = list.querySelector('article');
const panel = list.closest('#memory-query-profiles, .console-profiles');
const filter = panel.querySelector('form');
const pager = panel.querySelector('.resource-pagination, .console-profile-pagination');
const parts = [filter, ...filter.children, pager, ...pager.children];
const controls = parts.map(el => [el.offsetHeight, el.getBoundingClientRect().y
  - el.closest('form, .resource-pagination').getBoundingClientRect().y]);
const frames = [filter,list,pager].map(el => ['x','y','width','height'].map(key =>
  el.getBoundingClientRect()[key]));
const opener = card.querySelector('button');
opener.focus(); opener.click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '画像详情');
const head = dialog.querySelector('header');
const body = dialog.querySelector('.dialog-body, .console-profile-dialog-body');
const bounds = element => ['x','y','width','height'].map(key =>
  element.getBoundingClientRect()[key]);
const geometry = [list.clientHeight,card.getBoundingClientRect().height,
  bounds(dialog),bounds(head),bounds(body),controls,frames];
body.scrollTop = body.scrollHeight;
if (!body.scrollTop || head.getBoundingClientRect().y !== geometry[3][1])
  throw Error('详情正文未独立滚动');
return geometry;
""",
                )
            )
            browser.command(
                "Input.dispatchKeyEvent",
                type="keyDown",
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
            browser.command(
                "Input.dispatchKeyEvent",
                type="keyUp",
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
            _evaluate(
                browser, "await wait(() => !document.querySelector('dialog[open]'), '键盘关闭');"
            )
        assert samples[0] == samples[1]


CONTROL = r"""
window.profileReads = [];
window.profileFrames = [];
window.forbidProfiles = false;
const NativeSocket = window.WebSocket;
window.WebSocket = class extends NativeSocket {
  set onmessage(handler) {
    super.onmessage = event => {
      profileFrames.push(JSON.parse(event.data)); handler.call(this, event);
    };
  }
};
const originalFetch = window.fetch;
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (/^\/api\/(people|resources\/profiles)/.test(url.pathname)) {
    profileReads.push(url.pathname + url.search);
  }
  if (forbidProfiles && url.pathname === '/api/resources/profiles') {
    return Promise.resolve(Response.json({detail:'合成画像访问已撤回'}, {status:403}));
  }
  return originalFetch(input, init);
};
window.profileReadCount = () => profileReads.filter(url =>
  url.startsWith('/api/resources/profiles')).length;
"""


def _login_cookie(browser: Browser, origin: str) -> None:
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


PEOPLE_READY = """
await wait(() => heading('人际') && document.querySelector('.people-card-title'), '人际概览');
"""
OPEN_PROFILES = """
const card = [...document.querySelectorAll('.people-card')]
  .find(card => card.innerText.includes('synthetic-0'));
if (!card) throw Error('合成人物不在概览');
card.querySelector('button').click();
const destination = await wait(() => document.querySelector('dialog[open] a'), '详情记忆入口');
if (destination.getAttribute('href') !== '/memory/profiles') throw Error('画像维护目的地不精确');
destination.click();
await wait(() => heading('维护人物画像') && button('下一页'), '画像首读');
"""
PROFILES_READY = """
await wait(() => heading('维护人物画像') && button('下一页'), '画像维护');
const search = document.querySelector('input[type=search]');
if (search !== document.activeElement || search.value) throw Error('空搜索未获得焦点');
if (document.querySelector('input[type=checkbox]').checked) throw Error('默认展示历史版本');
if (document.querySelectorAll('.console-profile-list article').length !== 12) {
  throw Error('进入时按当前人物过滤或未保留默认分页');
}
"""


@pytest.mark.parametrize(
    ("width", "dark"), [(1280, False), (1280, True), (390, False), (390, True)]
)
def test_people_details_open_profiles_and_cached_routes_meet_budget(
    tmp_path: Path, built_console: None, width: int, dark: bool
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, "/#people", location="/people")
        people_elapsed = cast(float, _evaluate(browser, PEOPLE_READY + "return performance.now();"))
        assert people_elapsed <= 1000, f"{width}px 人际首屏 {people_elapsed:.1f} ms"
        _evaluate(
            browser,
            f"document.documentElement.dataset.theme = {'dark' if dark else 'light'!r};"
            + PEOPLE_READY
            + r"if (profileReads.some(url => /resources\/profiles|people\/\d/.test(url))) "
            "throw Error('概览预读了详情或画像');",
        )
        people_image = tmp_path / f"people-{width}-{'dark' if dark else 'light'}.png"
        people_image.write_bytes(
            base64.b64decode(browser.command("Page.captureScreenshot")["data"])
        )
        _evaluate(browser, OPEN_PROFILES + PROFILES_READY)
        requests = cast(list[str], _evaluate(browser, "return profileReads;"))
        profile_request = next(url for url in requests if "/api/resources/profiles?" in url)
        assert "q=&" in profile_request and "include_versions" not in profile_request
        assert not any("person_id=" in url for url in requests)
        _evaluate(
            browser,
            """
if (document.querySelector('dialog[open]')) throw Error('离页残留详情');
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('画像横向溢出');
const oldLinks = [...document.querySelectorAll('nav a')].map(link => link.getAttribute('href'));
if (!oldLinks.includes('/memory')) throw Error('长期记忆入口消失');
if (!oldLinks.includes('/inbox') || oldLinks.includes('/legacy#inbox')) {
  throw Error('平台导航未迁移');
}
if (oldLinks.includes('/legacy#people')) throw Error('人际导航仍指向旧版');
""",
        )
        screenshot = tmp_path / f"profiles-{width}-{'dark' if dark else 'light'}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        metrics = cast(
            dict[str, float],
            _evaluate(
                browser,
                """
const navigate = async (path, ready) => {
  const start = performance.now();
  if (path === '/people') link(path).click();
  else {
    const card = [...document.querySelectorAll('.people-card')]
      .find(card => card.innerText.includes('synthetic-0'));
    card.querySelector('button').click();
    (await wait(() => document.querySelector('dialog[open] a'), '详情缓存')).click();
  }
  await wait(ready, path);
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
};
const peopleReady = () => heading('人际') && document.querySelector('.people-card-title');
const profilesReady = () => heading('维护人物画像') &&
  document.querySelectorAll('.console-profile-list article').length === 12;
await navigate('/people', peopleReady);
await navigate('/memory/profiles', profilesReady);
const count = profileReads.length;
const samples = [];
for (let index = 0; index < 10; index++) {
  samples.push(await navigate('/people', peopleReady));
  samples.push(await navigate('/memory/profiles', profilesReady));
}
samples.sort((left, right) => left - right);
return {p95: samples[Math.ceil(samples.length * .95) - 1], requests: profileReads.length - count};
""",
            ),
        )
        assert metrics["requests"] == 0, "缓存切页额外读取人际、详情或画像"
        assert metrics["p95"] <= 300, f"{width}px 缓存往返 p95 {metrics['p95']:.1f} ms"
        _navigate(browser, "/memory/profiles")
        profiles_elapsed = cast(
            float, _evaluate(browser, PROFILES_READY + "return performance.now();")
        )
        assert profiles_elapsed <= 1000, f"{width}px 画像首屏 {profiles_elapsed:.1f} ms"
        print(
            f"{width}px dark={dark}: people {people_elapsed:.1f}ms; "
            f"profiles {profiles_elapsed:.1f}ms; "
            f"cached p95 {metrics['p95']:.1f}ms; screenshots {people_image}; {screenshot}"
        )


@pytest.mark.parametrize(
    ("path", "title"), [("/people", "人际"), ("/memory/profiles", "维护人物画像")]
)
def test_people_and_profiles_401_preserve_their_own_destination(
    tmp_path: Path, built_console: None, path: str, title: str
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _navigate(browser, path)
        _evaluate(
            browser,
            f"await wait(() => heading('登录 Aureus') && "
            f"new URLSearchParams(location.search).get('next') === '{path}', '首次认证目的地');",
        )
        _form(browser, GOOD)
        ready = PEOPLE_READY if path == "/people" else PROFILES_READY
        _evaluate(browser, ready)
        service.sessions.revoke_all()
        _evaluate(
            browser,
            "button('刷新').click();" if path == "/people" else "button('搜索').click();",
        )
        _evaluate(
            browser,
            f"await wait(() => heading('登录 Aureus') && "
            f"new URLSearchParams(location.search).get('next') === '{path}', '401认证目的地');"
            "const privateNodes = '.people-card, .console-profile-list article, dialog[open]';"
            "if (document.querySelector(privateNodes)) "
            "throw Error('失效后残留私人内容');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser, ready + f"if (location.pathname !== '{path}') throw Error('重登目的地错误');"
        )


@pytest.mark.parametrize("topic", ["resources", "resync"])
def test_profile_resource_frames_refresh_active_page_preserve_draft_and_stop_off_page(
    tmp_path: Path, built_console: None, topic: str
) -> None:
    with (
        _profiles_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
    ):
        _login_cookie(browser, service.origin)
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, "/memory/profiles")
        _evaluate(browser, PROFILES_READY)
        deadline = NOW.timestamp() + 100
        service.people.publish_history(
            [
                HistoricalRecord(
                    instance="synthetic",
                    kind=HistoricalKind.PROFILE_SNAPSHOT,
                    source_key="live-profile",
                    subject_key="person-0",
                    account=("qq", "synthetic-0"),
                    name="合成实时画像",
                    summary="资源帧后的真实画像",
                    profile_version=3,
                    occurred_at=deadline,
                    expires_at=deadline + 3600,
                ),
            ]
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(browser, "await wait(() => text('资源帧后的真实画像'), '真实资源帧未刷新画像');")
        _evaluate(
            browser,
            """
const card = [...document.querySelectorAll('.console-profile-list article')]
  .find(card => card.innerText.includes('资源帧后的真实画像'));
card.querySelector('button').click();
(await wait(() => button('维护别名'), '画像详情操作')).click();
const field = await wait(() => document.querySelector('textarea'), '别名编辑器');
Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')
  .set.call(field, '资源更新时保留的草稿');
field.dispatchEvent(new Event('input', {bubbles:true}));
await sleep(16);
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => profileReads.length > readCount, '活动页面未后台刷新');
await sleep(100);
if (document.querySelector('textarea')?.value !== '资源更新时保留的草稿') {
  throw Error('资源事件抹掉编辑草稿');
}
if (!document.getElementById('console-wait-status').hidden) throw Error('后台刷新触发主动等待');
button('关闭').click();
await wait(() => !document.querySelector('dialog[open]'), '关闭编辑器');
link('/people').click();
"""
            + PEOPLE_READY
            + "window.readCount = profileReadCount();",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReadCount() !== readCount) throw Error('离页仍读画像');
"""
            + OPEN_PROFILES
            + """
await wait(() => profileReadCount() > readCount, '重入未读失效缓存');
window.forbidProfiles = true;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => text('合成画像访问已撤回'), '403 未显示明确原因');
if (document.querySelector('.console-profile-list article')) throw Error('403 保留旧画像');
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReads.length !== readCount) throw Error('撤权后自动重读');
button('退出登录').click();
await wait(() => heading('登录 Aureus'), '退出登录');
window.readCount = profileReads.length;
""",
        )
        service.live.publish(LiveEvent(topic, {"resource": "memory"}))
        _evaluate(
            browser,
            """
await sleep(400);
if (profileReads.length !== readCount) throw Error('退出后仍读画像');
""",
        )
