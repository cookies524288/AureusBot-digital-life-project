"""Check that the transfer page only mounts its archive and bundle workflows."""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.memory_transfer_target import transfer_target
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser
MONITOR = r"""
const upstream = window.fetch;
window.corpusCalls = [];
window.sourceReads = 0;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (/\/(package\/(expression|jargon)|materials\/import|integrity-preview)$/.test(path))
    corpusCalls.push(path);
  if (path.endsWith('/memory/bundles/sources')) sourceReads++;
  return upstream(input, options);
};
"""


@pytest.mark.parametrize("width", [390, 1280])
def test_console_transfer_omits_corpus_controls_and_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    with (
        transfer_target(tmp_path, monkeypatch) as (service, origin),
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/resources/emoji/integrity-preview").status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/transfer")
        _evaluate(
            browser,
            """
const refresh = () => document.querySelector('[aria-label="刷新可信来源并清除选择"]:enabled');
await wait(() => heading('导入导出') && sourceReads && refresh(), '记忆包管理');
if (!document.querySelector('input[accept*=jsonl]') ||
    !document.querySelector('input[accept=".amembundle"]') || !text('预检生成范围'))
  throw Error('文字记忆包或完整包控件缺失');
const before = sourceReads;
refresh().click();
await wait(() => sourceReads > before && refresh(), '刷新可信来源');
if (text('学习语料导入导出与完整性预览') || text('导入表达方式') || text('导入黑话') ||
    text('导入素材集') || text('完整性预览')) throw Error('语料维护入口仍可见');
if (corpusCalls.length) throw Error('导入导出页不应请求语料维护接口');
if (document.documentElement.scrollWidth > innerWidth) throw Error('导入导出布局溢出');
""",
        )
