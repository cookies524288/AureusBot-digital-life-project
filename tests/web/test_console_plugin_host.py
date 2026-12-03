"""3.139：在独立 Chromium 中验证合成插件的 Portal 与错误隔离。"""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, cast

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


def test_plugin_portal_isolates_render_error_and_removes_disabled_plugin(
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
const healthy = await wait(
  () => document.querySelector('#healthy-slot [data-plugin-id]'), '健康卡片');
const faulty = await wait(() => document.querySelector('#faulty-slot #fail-render'), '故障卡片');
const before = {
  healthy: healthy.dataset.pluginId,
  context: document.querySelector('#healthy-slot #host-context').textContent,
  contributions: [...document.querySelectorAll('#contributions li')].map(item => item.textContent),
};
faulty.click();
return before;
""",
        ) == {
            "healthy": "readonly-example",
            "context": "保留了宿主上下文",
            "contributions": ["example", "synthetic-card", "faulty-card"],
        }

        result = cast(
            dict[str, Any],
            _evaluate(
                browser,
                """
const reports = await wait(() => {
  const data = JSON.parse(document.querySelector('#error-reports').textContent || '[]');
  return data.length >= 2 && data;
}, '清理和渲染错误都应上报');
await wait(() => !document.querySelector('#faulty-slot').childElementCount, '故障插件应卸载');
return {
  reports,
  shell: document.querySelector('#host-root h1')?.textContent,
  healthy: document.querySelector('#healthy-slot [data-plugin-id]')?.dataset.pluginId,
  contributions: [...document.querySelectorAll('#contributions li')].map(item => item.textContent),
};
""",
            ),
        )
        result["reports"].sort(key=lambda report: report["original"])
        assert result == {
            "reports": [
                {"pluginId": "faulty-example", "original": False, "message": "合成插件清理失败"},
                {"pluginId": "faulty-example", "original": True, "message": "合成插件渲染失败"},
            ],
            "shell": "合成宿主",
            "healthy": "readonly-example",
            "contributions": ["example", "synthetic-card"],
        }

        assert (
            _evaluate(
                browser,
                """
document.querySelector('#disable-healthy').click();
return await wait(() =>
  !document.querySelector('#healthy-slot').childElementCount &&
  !document.querySelector('#contributions').childElementCount && !!heading('合成宿主'),
'停用健康插件后应清除 DOM 与注册项，宿主仍在');
""",
            )
            is True
        )
