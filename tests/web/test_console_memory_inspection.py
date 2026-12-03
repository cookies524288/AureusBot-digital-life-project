"""验证记忆检修的手动读取、权限与维护入口。"""

import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from aureus.common import ManualClock
from aureus.heartbeat.events import EVENT_DIARY_WRITTEN
from aureus.memory import MemoryEntry
from aureus.timeline import ActorType, TimelineDatabase, VisibilityScope
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
MONITOR = """
const upstream = window.fetch;
window.inspections = [];
window.inspectionError = 0;
window.fetch = (input, options) => {
  if (new URL(input, location.origin).pathname !== '/api/resources/memory/inspection')
    return upstream(input, options);
  inspections.push(options.method ?? 'GET');
  return inspectionError ? Promise.resolve(Response.json({detail:`合成错误 ${inspectionError}`},
    {status:inspectionError})) : upstream(input, options);
};
"""


@pytest.mark.parametrize("width", [390, 1280])
def test_console_memory_inspection_click_only_and_focused_destinations(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        closing(sqlite3.connect(tmp_path / "pictures.sqlite")) as connection,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, "/memory/inspection")
        first_paint = _evaluate(
            browser,
            """
await wait(() => text('核对本地文字索引'), '检修页面');
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
return performance.now();
""",
        )
        assert isinstance(first_paint, (int, float)) and first_paint <= 1000
        _evaluate(
            browser,
            """
if (inspections.length || !link('/memory')) throw Error('只读检修抢跑或主页入口消失');
button('只读检修').click();
await wait(() => text('未检查任何原件'), '真实空报告');
if (inspections.join() !== 'GET') throw Error('应仅查询一次');
""",
        )

        timeline = TimelineDatabase(tmp_path / "pictures.sqlite", ManualClock(NOW))
        timeline.open()
        try:
            record = timeline.append(
                EVENT_DIARY_WRITTEN,
                "合成非公开正文",
                ActorType.ME,
                visibility=VisibilityScope.USER_ONLY,
            )
            service.memory.index_more(20, lambda item: MemoryEntry("合成称呼", item.content))
            assert service.memory.update_resource("live", record.id, None, False)
        finally:
            timeline.close()
        before = list(connection.iterdump())
        _evaluate(
            browser,
            """
button('只读检修').click();
await wait(() => text('维护停用：1 条') && text('零异常不代表全库完整'), '真实范围与计数');
if (text('合成非公开正文') || inspections.join() !== 'GET,GET') throw Error('超出报告合同');
""",
        )
        assert list(connection.iterdump()) == before

        _evaluate(
            browser,
            """
for (const status of [403, 409, 503]) {
  window.inspectionError = status; button('只读检修').click();
  await wait(() => text(`合成错误 ${status}`), `明确错误 ${status}`);
  if (text('维护停用：1 条')) throw Error('错误后保留了旧报告');
}
const pageLink = path => document.querySelector(`main a[href="${path}"]`);
const targets = [['/memory/text', '搜索文字记忆'], ['/memory/profiles', '搜索人物画像']];
for (const [path, label] of targets) {
  pageLink(path).click();
  await wait(() => location.pathname === path && document.activeElement.type === 'search'
    && (document.activeElement.getAttribute('aria-label')
      || document.activeElement.labels[0]?.textContent || '').includes(label), `聚焦 ${label}`);
  document.querySelector('nav summary').parentElement.open = true;
  link('/memory/inspection').click();
  await wait(() => text('核对本地文字索引'), '返回检修');
}
pageLink('/inbox').click();
await wait(() => location.pathname === '/inbox' && !text('核对本地文字索引'), '进入平台会话');
link('/memory/inspection').click();
await wait(() => text('核对本地文字索引'), '从平台返回');
if (inspections.length !== 5 || text('维护停用：1 条')) throw Error('重进不自动检修或复显');
window.inspectionError = 0;
""",
        )
        service.sessions.revoke_all()
        _evaluate(
            browser,
            """
button('只读检修').click();
await wait(() => heading('登录 Aureus'), '真实 401');
if (new URLSearchParams(location.search).get('next') !== '/memory/inspection') throw Error('回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => text('核对本地文字索引'), '重登回到检修');
if (inspections.length !== 6) throw Error('重登不自动执行');
""",
        )
        cached_p95 = _evaluate(
            browser,
            """
document.querySelector('nav summary').parentElement.open = true;
const paint = () => new Promise(resolve => {
  requestAnimationFrame(() => requestAnimationFrame(resolve));
});
const samples = [];
for (let attempt = 0; attempt < 21; attempt++) {
  document.querySelector('main a[href="/memory/text"]').click();
  await wait(() => location.pathname === '/memory/text' && document.activeElement.type === 'search',
    '文字缓存页');
  const start = performance.now();
  link('/memory/inspection').click();
  await wait(() => text('核对本地文字索引'), '检修缓存页'); await paint();
  if (attempt) samples.push(performance.now() - start);
}
if (inspections.length !== 6) throw Error('缓存切页触发检修读取');
return samples.sort((left, right) => left - right)[18];
""",
        )
        assert isinstance(cached_p95, (int, float)) and cached_p95 <= 300
        print(f"记忆检修 {width}px：首屏 {first_paint:.1f} ms，缓存切页 p95 {cached_p95:.1f} ms")
