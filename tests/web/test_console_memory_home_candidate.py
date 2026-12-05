"""在真实回环资源 API 上验证未挂载的长期记忆主页。"""

import os
import subprocess
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.heartbeat.events import EVENT_DIARY_WRITTEN
from aureus.memory import MemoryEntry
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/__pictures/src/routes/memory/home-fixture.html"
TRACE = """
window.memoryReads = [];
const request = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.pathname.startsWith('/api/resources/')) memoryReads.push(url.pathname + url.search);
  return request(input, options);
};
"""


@pytest.fixture(scope="module")
def home_assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("memory-home-assets")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({base:'/__pictures/', build:{"
            "outDir:process.env.MEMORY_HOME_ASSETS,"
            "rollupOptions:{input:'src/routes/memory/home-fixture.html'}}});",
        ],
        cwd=FRONTEND,
        env={**os.environ, "MEMORY_HOME_ASSETS": str(output)},
        check=True,
        timeout=30,
    )
    return output


@pytest.mark.parametrize("width", [390, 1280])
def test_memory_home_opens_text_only_and_preserves_inspection_navigation(
    tmp_path: Path, home_assets: Path, width: int
) -> None:
    with (
        _picture_service(tmp_path, home_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        timeline = TimelineDatabase(tmp_path / "pictures.sqlite", ManualClock(NOW))
        timeline.open()
        try:
            timeline.append(
                EVENT_DIARY_WRITTEN,
                "合成主页首读正文",
                ActorType.ME,
                visibility=VisibilityScope.USER_ONLY,
            )
            service.memory.index_more(20, lambda record: MemoryEntry("合成角色", record.content))
        finally:
            timeline.close()
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=TRACE)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            """
await wait(() => heading('长期记忆') && text('合成主页首读正文'), '默认文字查询');
const first = new URL(memoryReads[0], location.origin);
if (first.pathname !== '/api/resources/memory' || first.searchParams.get('offset') !== '0' ||
    first.searchParams.get('q') !== '') throw Error(`错误初次查询: ${memoryReads}`);
const expected = {
  图片记忆:'/memory/images', 记忆流:'/memory/flow', 导入导出:'/memory/transfer',
  记忆检修:'/memory/inspection', 记忆移除:'/memory/operations', 文字记忆:'/memory/text',
  人物画像:'/memory/profiles', 关系图:'/memory/graph',
};
for (const [title, path] of Object.entries(expected)) {
  const anchor = link(path);
  if (anchor?.textContent !== title) throw Error(`错误入口: ${title}`);
  anchor.focus();
  anchor.dispatchEvent(new MouseEvent('mouseover', {bubbles:true}));
}
await sleep(150);
if (memoryReads.length !== 1) throw Error(`离屏入口预取: ${memoryReads}`);
if (document.documentElement.scrollWidth > innerWidth + 1) throw Error('整页横向溢出');
link('/memory/inspection').click();
await wait(() => text('核对本地文字索引'), '真实检修页面');
if (memoryReads.length !== 1) throw Error('检修未点击即扫描');
button('只读检修').click();
await wait(() => text('覆盖') || text('零异常不代表全库完整'), '真实检修结果');
if (memoryReads.filter(path => path === '/api/resources/memory/inspection').length !== 1)
  throw Error('检修应仅点击后读取一次');
document.querySelector('main a[href="/memory/text"]').click();
await wait(() => location.pathname === '/memory/text' && document.activeElement.type === 'search'
  && (document.activeElement.getAttribute('aria-label') || '')
    .includes('搜索文字记忆'), '检修文字维护聚焦');
button('返回候选主页').click();
await wait(() => heading('长期记忆') && text('合成主页首读正文'), '缓存返回主页');
if (memoryReads.filter(path => path.startsWith('/api/resources/memory?')).length !== 1)
  throw Error('子页与主页未复用同一文字缓存');
link('/memory/inspection').click();
await wait(() => text('核对本地文字索引'), '返回检修');
document.querySelector('main a[href="/memory/profiles"]').click();
await wait(() => location.pathname === '/memory/profiles' &&
  document.activeElement.type === 'search' &&
  (document.activeElement.getAttribute('aria-label') || '')
    .includes('搜索人物画像'), '检修画像维护聚焦');
""",
        )
