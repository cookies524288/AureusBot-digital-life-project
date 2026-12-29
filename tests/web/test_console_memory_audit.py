"""Exercise the key memory event feed against a temporary database in Chromium."""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.memory import HistoricalMemory, MemoryEvent, MemorySource
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
MONITOR = """
const upstream = window.fetch;
window.auditRequests = [];
window.maintenanceRequests = [];
window.auditHold = false;
window.auditDenied = false;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (['/memory/work', '/memory/backfill', '/image-memory/work', '/image-memory/history',
       '/memory/corrections', '/memory/curation-reports'].some(path => url.pathname.includes(path)))
    maintenanceRequests.push(url.pathname);
  if (url.pathname !== '/api/resources/memory/flow') return upstream(input, options);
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


@pytest.mark.parametrize("width", [390, 1280])
def test_console_memory_flow_fixed_window_late_pagination_and_permission(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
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
                    ("合成会话" if index < 12 else "第二页会话",),
                    key,
                )
                for index, key in enumerate(keys)
            ]
            + [
                MemoryEvent("profile_updated", NOW, "普通更新", ("普通会话",), keys[0]),
                MemoryEvent("profile_snapshot", NOW, "普通快照", ("普通会话",), keys[1]),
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
const rows = () => [...document.querySelectorAll(
  '[aria-label="记忆流事件"] .ui-selectable button')];
await wait(() => rows().length === 12 && !rows()[0].closest('[inert]'), '真实首页');
if (!rows()[0].innerText.includes('合成事件 00') || !text('第 1 / 2 页')) throw Error('排序');
const field = label => [...document.querySelectorAll('label')]
  .find(el => el.innerText.trim() === label).control;
const choose = (label, value) => {
  const select = field(label);
  select.value = value;
  select.dispatchEvent(new Event('change', {bubbles:true}));
};
const options = label => [...field(label).options].map(option => option.value);
if (!text('共 15 条') || text('普通更新') || text('普通快照') ||
    options('聊天流').includes('普通会话') || !options('聊天流').includes('第二页会话') ||
    options('事件类型').some(value => ['profile_updated', 'profile_snapshot'].includes(value)))
  throw Error('关键事件数量、会话或事件选项错误');
if (document.documentElement.scrollWidth > innerWidth ||
    rows().some(row => row.getBoundingClientRect().right > innerWidth + 1))
  throw Error('记忆流超出窗口');
button('最近24小时').click();
await wait(() => document.querySelector('[name=start]').value, '应用服务端快捷时间');
window.auditHold = true; button('下一页').click();
await wait(() => window.auditRelease, '迟到的第二页');
const previous = auditRequests.at(-1);
if (previous.offset !== '12' || !previous.start || !previous.end || previous.hours)
  throw Error('翻页没有沿用固定时间窗');
choose('事件类型', 'relation_frozen'); button('筛选').click();
await wait(() => text('没有符合条件'), '最新筛选');
auditRelease(); await sleep(80);
if (rows().length) throw Error('旧第二页覆盖了当前筛选');
choose('事件类型', 'profile_created');
button('筛选').click(); await wait(() => rows().length === 12, '恢复实际筛选');
button('下一页').click();
await wait(() => rows().length === 3 && text('第 2 / 2 页'), '第二页关键事件');
if (!rows()[0].innerText.includes('合成事件 12')) throw Error('第二页偏移错误');
choose('聊天流', '第二页会话'); button('筛选').click();
await wait(() => text('共 3 条') && rows().length === 3 && !rows()[0].disabled, '聊天流筛选');
const query = auditRequests.at(-1);
if (query.conversation !== '第二页会话' || query.offset !== '0' ||
    auditRequests.some(request => request.key_only !== 'true')) throw Error('关键事件请求错误');
rows()[0].click();
await wait(() => {
  const detail = document.querySelector('dialog[open]')?.textContent;
  return detail?.includes('第二页会话') && detail.includes('合成事件 12')
    && detail.includes('画像创建');
}, '详情');
document.querySelector('dialog[open] button').click();
window.auditDenied = true; button('筛选').click();
await wait(() => text('合成资源权限撤回') && !rows().length &&
  !field('事件类型').value && !field('开始时间').value && !field('结束时间').value, '403 清空筛选');
if (field('聊天流').value || options('聊天流').includes('第二页会话') ||
    document.querySelector('dialog[open]')) throw Error('403 后仍保留会话或详情');
if (maintenanceRequests.length) throw Error('筛选或翻页触发维护请求');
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
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/flow")
        _evaluate(
            browser,
            """
await wait(() => heading('记忆流') && text('没有符合条件的记忆事件'), '记忆流首页');
const before = auditRequests.length;
button('筛选').click();
await wait(() => auditRequests.length > before && text('没有符合条件的记忆事件'), '手动筛选可用');
if (text('调整时间范围或事件类型后再试')) throw Error('记忆流空结果重复提示筛选条件');
if (text('纠错记录与语料报告') ||
    document.querySelector('#corrections-title, #curation-reports-title'))
  throw Error('记忆流仍有纠错或策展报告入口');
for (const label of ['会话整理进度', '图片工作与历史处理', '整理历史消息', '估算依据']) {
  if (document.body.textContent.includes(label)) throw Error('仍显示' + label);
}
if (maintenanceRequests.length) throw Error('记忆流不应请求维护任务或独立报告');
""",
        )
