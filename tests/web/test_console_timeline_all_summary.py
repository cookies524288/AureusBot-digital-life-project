"""用真实新壳 Chromium 验证 3.130 单条全部经历摘要的页面语义。"""

import json
from pathlib import Path

import httpx
import pytest

from tests.web import test_console_browser
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


def _service_with_summary(tmp_path: Path, summary: dict[str, str]):
    original_init = test_console_browser.FakeHeartbeat.__init__

    def init(heartbeat: test_console_browser.FakeHeartbeat) -> None:
        original_init(heartbeat)
        heartbeat.summaries = summary

    return init


@pytest.mark.parametrize(
    ("summary", "expected_headings"),
    [
        (
            {
                "all": "总经历摘要",
                '["source","qq","合成账号","group","合成群","临时"]': "其他来源摘要",
            },
            ["全部经历", "群聊 合成群"],
        ),
        ({"all": ""}, ["全部经历"]),
        ({}, []),
    ],
    ids=["all-and-other-source", "all-empty-value", "empty-summary"],
)
def test_console_timeline_renders_all_summary_and_preserves_empty_sources(
    tmp_path: Path,
    built_console: None,
    summary: dict[str, str],
    expected_headings: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        test_console_browser.FakeHeartbeat,
        "__init__",
        _service_with_summary(tmp_path, summary),
    )
    with (
        test_console_browser._console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        cookie = client.cookies[test_console_browser.SESSION_COOKIE]
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=test_console_browser.SESSION_COOKIE,
            value=cookie,
        )
        _navigate(browser, "/timeline")
        _evaluate(
            browser,
            f"""
await wait(() => heading('时间线'), '时间线页面');
const response = await fetch('/api/timeline?types=message');
if (!response.ok) throw Error(`时间线 API ${{response.status}}`);
const payload = await response.json();
const expectedSummary = {json.dumps(summary, ensure_ascii=False)};
if (JSON.stringify(payload.summary) !== JSON.stringify(expectedSummary))
  throw Error('API 摘要不是合成回执');
const feed = await wait(() => document.querySelector(
  '[aria-label="时间线记录"][aria-busy="false"]'), '等待时间线读取完成');
const card = feed.querySelector('[aria-labelledby="console-summary-title"]');
if (!Object.keys(expectedSummary).length) {{
  if (card || feed.innerText.includes('暂无滚动摘要')) throw Error('空摘要仍占用版面');
  return;
}}
if (!card) throw Error('缺少滚动摘要卡片');
const headings = [...card.querySelectorAll('h3')].map(node => node.innerText.trim());
const expectedHeadings = {json.dumps(expected_headings, ensure_ascii=False)};
if (JSON.stringify(headings) !== JSON.stringify(expectedHeadings))
  throw Error(`标题不符：${{headings}}`);
if (expectedHeadings.includes('群聊 合成群') &&
    JSON.stringify([...card.querySelectorAll('dd')].map(item => item.textContent)) !==
    JSON.stringify(['QQ', '合成账号', '临时']))
  throw Error('未完整保留来源信息');
const contents = [...card.querySelectorAll('p[data-preserve]')]
  .map(node => node.textContent);
if (JSON.stringify(contents) !== JSON.stringify(Object.values(expectedSummary)))
  throw Error('滚动摘要正文不符');
if ({str("all" in summary and summary["all"] == "").lower()} &&
    !card.querySelector('h3')?.closest('header').nextElementSibling?.matches('p[data-preserve]'))
  throw Error('空值摘要没有保留正文节点');
""",
        )
