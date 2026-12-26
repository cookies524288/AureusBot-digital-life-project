"""在临时库中验证记忆流和移除日志的浏览器合同。"""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest
import uvicorn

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
from aureus.web.server import SESSION_COOKIE, create_app_from_context
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_memory_work_api import WorkRig, _history
from tests.web.test_memory_work_api import work as work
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


@contextmanager
def _history_service(work: WorkRig) -> Iterator[str]:
    """Run the synthetic HTTP fixture with the actual read-only selector and writer."""
    _history(work, 21)
    context = work.rig.context
    stores = replace(context.stores, resource_memory=work.memory, inbox_store=work.inbox)
    app = create_app_from_context(replace(context, stores=stores))
    with socket.socket() as listener:
        _bind_browser_listener(listener)
        listener.listen()
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        thread = start_browser_server_thread(server, listener)
        try:
            deadline = monotonic() + 5
            while not server.started:
                assert thread.is_alive() and monotonic() < deadline
                sleep(0.01)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_console_history_on_demand_confirmation_and_stale_preview(
    tmp_path: Path, work: WorkRig, built_console: None
) -> None:
    with (
        _history_service(work) as origin,
        _console_browser(tmp_path / "chrome", origin, 390, 844) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
window.historyReads = 0;
window.historyCalls = [];
const historyFetch = window.fetch;
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  if (url.searchParams.has('include_history')) historyReads++;
  if (url.pathname.includes('/backfill/'))
    historyCalls.push([url.pathname.split('/').at(-1), JSON.parse(options.body)]);
  return historyFetch(input, options);
};
""",
        )
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
await wait(() => text('没有符合条件的记忆事件'), '记忆流');
if (historyReads || historyCalls.length) throw Error('折叠时读取了历史任务');
const open = [...document.querySelectorAll('summary')]
  .find(el => el.textContent === '整理历史消息');
open.click();
await wait(() => button('预览范围'), '预览入口');
const section = open.parentElement;
const mode = section.querySelector('select');
if (historyCalls.length || mode.value !== 'priority') throw Error('默认应只读任务');
mode.value = 'selected'; mode.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => text('至少指定') && !button('预览范围'), '空指定不能提交');
const conversation = section.querySelectorAll('select')[1];
conversation.value = conversation.options[1].value;
conversation.dispatchEvent(new Event('change', {bubbles:true}));
(await wait(() => button('预览范围'), '按会话预览')).click();
await wait(() => text('可整理 2 条') && text('提取费用估算 未知'), '指定会话与未知估价');
mode.value = 'priority'; mode.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => !button('核对并开始整理') && button('预览范围'), '切换范围清旧预览');
button('预览范围').click();
(await wait(() => text('可整理 21 条') && button('下一页'), '全部计划')).click();
await wait(() => text('第 2 / 2 页') && button('核对并开始整理'), '固定范围末页');
const page = historyCalls.at(-1)[1];
if (page.offset !== 20 || !page.reference || page.mode || historyCalls.length !== 3)
  throw Error('翻页没有沿用同一个计划');
const opener = button('核对并开始整理');
await wait(() => !opener.closest('[inert]'), '历史范围可操作');
opener.focus();
if (document.activeElement !== opener) throw Error('未能聚焦核对按钮');
opener.click();
(await wait(() => button('返回核对'), '取消首次确认')).click();
await wait(() => document.activeElement === opener, '返回原按钮');
if (!text('第 2 / 2 页') || historyCalls.some(([action]) => action !== 'preview'))
  throw Error('取消确认时启动任务或丢失分页');
opener.click();
await wait(() => button('确认开始整理') && text('全部 21 条消息'), '核对全部页');
""",
        )
        first = next(room for room in work.allowed if room.recipient_id == "history-0")
        work.inbox.mark_recalled(first, "msg-0-0")
        _evaluate(
            browser,
            """
const stale = button('确认开始整理');
stale.click(); stale.click();
await wait(() => text('重新预览') && button('预览范围') === document.activeElement,
  '过期后重新聚焦预览');
if (button('核对并开始整理') || historyCalls.length !== 4)
  throw Error('过期计划被重发或可继续提交');
button('预览范围').click();
(await wait(() => text('可整理 20 条') && button('核对并开始整理'), '重新预览')).click();
const confirm = await wait(() => button('确认开始整理'), '新计划确认');
confirm.click(); confirm.click();
await wait(() => text('剩余 20 条') && document.activeElement === button('刷新历史进度'),
  '真实登记和焦点');
if (historyCalls.length !== 6 || historyCalls.at(-1)[1].confirmed_count !== 20)
  throw Error('重复提交或确认了错误的总数');
button('暂停').click();
await wait(() => button('继续整理') && text('已暂停'), '暂停');
button('取消任务').click();
await wait(() => button('确认取消任务') && text('已经写入的事实会保留') &&
  document.querySelector('dialog[open]')?.textContent.includes('操作作用于整个已确认任务'),
  '核对取消影响');
button('确认取消任务').click();
await wait(() => text('已取消') && !button('继续整理'), '取消后不得继续');
if (document.documentElement.scrollWidth > innerWidth) throw Error('窄屏存在水平溢出');
const summary = [...document.querySelectorAll('summary')]
  .find(el => el.textContent === '整理历史消息');
summary.click(); await wait(() => !button('刷新历史进度'), '收起后卸载历史控件');
const reads = historyReads;
button('筛选').click();
await sleep(150);
if (historyReads !== reads || historyCalls.length !== 8) throw Error('折叠后发出额外请求');
""",
        )
