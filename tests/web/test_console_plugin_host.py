"""Exercise the declarative plugin runtime in an independent Chromium host."""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from tests.web.test_console_browser import _bind_browser_listener, _console_browser, _evaluate

pytestmark = pytest.mark.browser

_CONSOLE = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"


@pytest.fixture
def fixture_assets(tmp_path: Path) -> Path:
    assets = tmp_path / "plugin-host-assets"
    vite = _CONSOLE / "node_modules" / "vite" / "bin" / "vite.js"
    assert vite.is_file(), "先在 frontend/aureus-console 运行 npm ci --offline"
    result = subprocess.run(
        ["node", str(vite), "build", "tests/plugin-host", "--base", "./", "--outDir", str(assets)],
        cwd=_CONSOLE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return assets


@contextmanager
def _fixture_server(assets: Path) -> Iterator[str]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(assets))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler, bind_and_activate=False) as server:
        _bind_browser_listener(server.socket)
        server.server_activate()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.socket.getsockname()[1]}"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_host_isolates_invalid_responses_and_discards_closed_attempts(
    tmp_path: Path, fixture_assets: Path
) -> None:
    with (
        _fixture_server(fixture_assets) as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        browser.command("Page.navigate", url=f"{origin}/")
        assert _evaluate(
            browser,
            """
const click = async label => (await wait(() => button(label), label)).click();
const panel = id => document.querySelector('#contributions [data-owner="' + id + '"]');
const owners = () => [...document.querySelectorAll('#contributions li')]
  .map(node => node.dataset.owner);
const settle = async () => {
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
};
await click('打开 healthy');
const first = await wait(() => panel('healthy')?.innerText.includes('healthy-0') &&
  panel('healthy'), '有效面板');
for (const id of ['faulty', 'mixed']) {
  await click('打开 ' + id);
  await wait(() => [...document.querySelectorAll('[role=alert]')].some(node =>
    node.innerText.includes(id + ' ') && node.innerText.trim().length > id.length + 1),
  '错误需定位到包 ' + id);
  if (owners().join() !== 'healthy' || panel('healthy') !== first || !heading('合成宿主'))
    throw Error('无效贡献影响了健康面板或宿主');
}
await click('打开 delayed');
await wait(() => window.pending.length === 1, '等待第一次激活');
await click('关闭 delayed');
await click('打开 delayed');
await wait(() => window.pending.length === 2, '等待重新激活');
window.pending[1]();
await wait(() => panel('delayed')?.innerText.includes('delayed-1'), '第二次激活未完成');
window.pending[0]();
await settle();
if (owners().length !== 2 || !panel('delayed')?.innerText.includes('delayed-1') ||
    text('delayed-0'))
  throw Error('过期结果覆盖了重新打开的面板');
await click('关闭 delayed');
await click('打开 delayed');
await wait(() => window.pending.length === 3, '等待停用中的激活');
await click('停用 delayed');
await wait(() => button('打开 delayed'), '停用后清理');
window.pending[2]();
await settle();
if (owners().join() !== 'healthy' || panel('healthy') !== first)
  throw Error('停用后发布延迟结果或重挂了其他面板');
await click('停用 healthy');
await wait(() => !owners().length && heading('合成宿主'), '清空后应保留宿主');
return {
  activations: window.requests.filter(path => path.endsWith('/activate')).length,
  writes: window.requests.filter(path => path.endsWith('/enabled')),
  assets: performance.getEntriesByType('resource')
    .filter(item => new URL(item.name).pathname.startsWith('/plugins/')).length,
};
""",
        ) == {"activations": 6, "writes": [], "assets": 0}
