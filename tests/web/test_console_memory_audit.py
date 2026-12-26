"""在临时库中验证记忆流和移除日志的浏览器合同。"""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.heartbeat.memory_summary_source import WEB_PRIVATE_SCOPE
from aureus.memory import HistoricalMemory, MemoryEvent, MemorySource
from aureus.memory.summary_work import (
    Partition,
    SourceRef,
    WorkOutcome,
    record_dispatch,
    reserve_window,
    settle_work,
)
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


def test_console_memory_flow_keeps_filters_without_report_panels(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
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
window.flowReads = 0;
const reportFetch = window.fetch;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (/corrections|curation-reports/.test(path)) reportReads.push(path);
  if (path.endsWith('/memory/flow')) flowReads++;
  return reportFetch(input, options);
};
""",
        )
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
await wait(() => heading('记忆流') && text('没有符合条件的记忆事件'), '记忆流首页');
const before = flowReads;
button('筛选').click();
await wait(() => flowReads > before && text('没有符合条件的记忆事件'), '手动筛选可用');
if (text('纠错记录与语料报告') ||
    document.querySelector('#corrections-title, #curation-reports-title'))
  throw Error('记忆流仍有纠错或策展报告入口');
if (reportReads.length) throw Error('记忆流不应请求独立报告');
""",
        )


def test_console_work_on_demand_paging_review_and_focus(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        with service.memory.write_tx("test.memory_work") as conn:
            partition = Partition("timeline", WEB_PRIVATE_SCOPE)
            for index in range(13):
                at = NOW - timedelta(minutes=13 - index)
                refs = (SourceRef(index + 1, "private-revision"),)
                row = reserve_window(conn, partition, index, refs, at)
                failed = record_dispatch(conn, row, at, 1)
                failure = WorkOutcome(reason="format", field="facts")
                settle_work(conn, row.key, failed.revision, failure, at)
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
window.workReads = 0;
window.workWrites = 0;
const workFetch = window.fetch;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (path.endsWith('/memory/work')) workReads++;
  if (path.endsWith('/resume')) workWrites++;
  return workFetch(input, options);
};
""",
        )
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
await wait(() => text('没有符合条件的记忆事件'), '记忆流首页');
if (workReads || workWrites) throw Error('折叠时读取整理任务');
document.querySelector('.console-memory-work summary').click();
(await wait(() => button('下一页'), '整理任务分页')).click();
await wait(() => text('第 2 / 2 页') && text('序号 1–1'), '整理任务末页');
const opener = button('核对并继续');
await wait(() => !opener.closest('[inert]'), '整理任务可操作');
opener.focus();
if (document.activeElement !== opener) throw Error('未能聚焦核对按钮');
opener.click();
await wait(() => button('确认继续') && text('可能调用模型并产生费用'), '核对范围和费用');
button('取消').click();
await wait(() => document.activeElement === opener, '取消后焦点回到原处');
if (workWrites) throw Error('取消不应发出写入');
opener.click();
const confirm = await wait(() => button('确认继续'), '再次确认');
confirm.click();
confirm.click();
await wait(() => text('已允许再尝试一次') && text('暂停 12 个任务'), '刷新真实结果');
await wait(() => document.activeElement === button('刷新进度'), '确认后焦点');
if (!text('第 2 / 2 页') || workWrites !== 1) throw Error('丢失分页或重复写入');
""",
        )
