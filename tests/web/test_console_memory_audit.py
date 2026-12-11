"""在临时库中验证记忆流和移除日志的浏览器合同。"""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.common.sqlite import write_transaction
from aureus.memory import HistoricalMemory, MemoryEvent, MemorySource
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
MONITOR = """
const upstream = window.fetch;
window.auditRequests = [];
window.auditHold = false;
window.auditDenied = false;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (!['/api/resources/memory/flow', '/api/resources/memory/operations'].includes(url.pathname))
    return upstream(input, options);
  auditRequests.push(Object.fromEntries(url.searchParams));
  if (auditDenied) return Response.json({detail:'合成资源权限撤回'}, {status:403});
  const response = await upstream(input, options);
  if (auditHold) {
    auditHold = false;
    await new Promise(resolve => { window.auditRelease = resolve; });
  }
  return response;
};
"""


def test_console_memory_flow_fixed_window_late_pagination_and_permission(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        keys = [MemorySource("事件测试", "memory", "paragraphs", (index,)) for index in range(15)]
        snapshot = ("事件测试", "合成事件指纹")
        service.memory.publish(
            (HistoricalMemory(key, "合成原件") for key in keys), snapshot=snapshot
        )
        service.memory.publish_events(
            [
                MemoryEvent(
                    "profile_created",
                    NOW - timedelta(minutes=index),
                    f"合成事件 {index:02}",
                    ("合成会话",),
                    key,
                )
                for index, key in enumerate(keys)
            ],
            snapshot,
        )
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
const rows = () => [...document.querySelectorAll('.console-audit-event')];
await wait(() => rows().length === 12 && !rows()[0].closest('[inert]'), '真实首页');
if (!rows()[0].innerText.includes('合成事件 00') || !text('第 1 / 2 页')) throw Error('排序');
button('最近24小时').click();
await wait(() => document.querySelector('[name=start]').value, '应用服务端快捷时间');
window.auditHold = true; button('下一页').click();
await wait(() => window.auditRelease, '迟到的第二页');
const previous = auditRequests.at(-1);
if (previous.offset !== '12' || !previous.start || !previous.end || previous.hours)
  throw Error('翻页没有沿用固定时间窗');
const type = document.querySelector('select'); type.value = 'relation_frozen';
type.dispatchEvent(new Event('change', {bubbles:true})); button('筛选').click();
await wait(() => text('没有符合条件'), '最新筛选');
auditRelease(); await sleep(80);
if (rows().length) throw Error('旧第二页覆盖了当前筛选');
type.value = 'profile_created'; type.dispatchEvent(new Event('change', {bubbles:true}));
button('筛选').click(); await wait(() => rows().length === 12, '恢复实际筛选');
rows()[0].click();
await wait(() => document.querySelector('dialog[open]')?.textContent.includes('合成会话'), '详情');
document.querySelector('dialog[open] button').click();
window.auditDenied = true; button('筛选').click();
await wait(() => text('合成资源权限撤回') && !rows().length, '403 清旧列表');
window.auditDenied = false;
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            """
button('重新读取').click(); await wait(() => heading('登录 Aureus'), '401');
if (new URLSearchParams(location.search).get('next') !== '/memory/flow') throw Error('回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('记忆流') && text('合成事件 00'), '重登');")


def test_console_memory_flow_loads_reports_only_when_expanded(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        with write_transaction(tmp_path / "pictures.sqlite", operation="test.curation") as conn:
            conn.execute("""CREATE TABLE curation_runs (
                run_id TEXT, mode TEXT, kind TEXT, scanned INTEGER, merged INTEGER,
                disabled INTEGER, enriched INTEGER, reverified INTEGER, items TEXT, recorded_at TEXT
            )""")
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
window.reportReads = [];
const reportFetch = window.fetch;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (/corrections|curation-reports/.test(path)) reportReads.push(path);
  return reportFetch(input, options);
};
""",
        )
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
await wait(() => heading('记忆流') && document.querySelector('summary.ui-disclosure-summary'),
  '折叠报告');
if (reportReads.length) throw Error('折叠状态抢跑查询');
document.querySelector('summary.ui-disclosure-summary').click();
await wait(() => text('没有可见的纠错记录') && text('没有策展报告。'), '真实报告回执');
if (reportReads.length !== 2) throw Error('报告读取次数');
document.querySelector('summary.ui-disclosure-summary').click();
await wait(() => !document.querySelector('#corrections-title, #curation-reports-title'),
  '收起卸载');
""",
        )
