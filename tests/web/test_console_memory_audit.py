"""在临时库中验证记忆流和移除日志的浏览器合同。"""

from datetime import timedelta
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.heartbeat.live import LiveEvent
from aureus.memory import HistoricalMemory, MemoryEntry, MemoryEvent, MemorySource
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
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


def test_console_memory_operations_only_reads_visible_local_audit(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        timeline = TimelineDatabase(tmp_path / "pictures.sqlite", ManualClock(NOW))
        timeline.open()
        try:
            visible = timeline.append(
                "woke_up", "受试移除目标", ActorType.ME, visibility=VisibilityScope.USER_ONLY
            )
            hidden = timeline.append(
                "woke_up", "不可见目标", ActorType.ME, visibility=VisibilityScope.GROUP
            )
            assert service.memory.index_more(20, lambda record: MemoryEntry("合成", record.content))
            for _ in range(7):
                assert service.memory.set_resources_removed([("live", visible.id)], True)
                assert service.memory.set_resources_removed([("live", visible.id)], False)
            assert service.memory.set_resources_removed([("live", hidden.id)], True)
        finally:
            timeline.close()
        assert client.post("/api/login", json={"password": GOOD}).is_success
        assert client.get("/api/resources/memory/operations").json()["total"] == 14
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/operations")
        _evaluate(
            browser,
            """
const rows = () => [...document.querySelectorAll('.console-audit-record')];
await wait(() => rows().length === 12 && text('第 1 / 2 页'), '可见日志总数');
if (!rows()[0].innerText.includes('恢复 1 条') || rows().some(row => row.querySelector('button')))
  throw Error('审计不是恢复目标');
button('下一页').click(); await wait(() => rows().length === 2 && text('第 2 / 2 页'), '分页');
document.querySelector('.console-audit a[href="/memory/text"]').click();
await wait(() => heading('文字记忆') && document.activeElement?.type === 'search', '进入文字目录');
if (text('不可见目标') || button('恢复所选')) throw Error('进入时不应选中还原目标');
const find = async () => wait(() => [...document.querySelectorAll('[data-memory-id]')].find(row =>
  row.textContent.includes('受试移除目标')), '原件在当前可见目录');
const getRemoved = () => [...document.querySelectorAll('label')].find(label =>
  label.textContent.includes('查看已移除')).querySelector('input');
(await find()).querySelector('input').click();
(await wait(() => button('移除所选'), '选中目标')).click();
(await wait(() => button('确认移除'), '移除确认')).click();
await wait(() => text('已移除 1 条') && !document.querySelector('dialog[open]'), '移除回执');
getRemoved().click(); (await find()).querySelector('input').click();
(await wait(() => button('恢复所选'), '选中已移除目标')).click();
(await wait(() => button('确认恢复'), '恢复确认')).click();
await wait(() => text('已恢复 1 条') && !document.querySelector('dialog[open]'), '恢复回执');
link('/memory/operations').click();
await wait(() => rows().length === 12 && text('第 1 / 2 页'), '回到日志');
button('下一页').click(); await wait(() => rows().length === 4, '两项真实操作已读回');
window.auditDenied = true;
""",
        )
        assert client.get("/api/resources/memory/operations").json()["total"] == 16
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => text('合成资源权限撤回') && !document.querySelector('.console-audit-record'),
  '403 清旧日志');
window.auditDenied = false;
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            """
button('重新读取').click(); await wait(() => heading('登录 Aureus'), '401');
if (new URLSearchParams(location.search).get('next') !== '/memory/operations') throw Error('回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('记忆移除') && text('恢复 1 条'), '重登');")
