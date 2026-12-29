"""观察候选的独立 Chromium 合同，不挂载生产入口、不运行旧壳。"""

import asyncio
import base64
import os
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from aureus.channels import WebChannel
from aureus.common import BudgetCalendar
from aureus.core import CognitiveState
from aureus.safety import Ledger
from aureus.timeline import ActorType
from aureus.web.app_context import WebStoreDeps
from aureus.web.server import SESSION_COOKIE
from tests.safety.test_ledger import make_attempt
from tests.web.app_builder import build_web_app
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_log_digest import line
from tests.web.test_server import GOOD, Rig, set_password
from tests.web.test_timeline_api import FakeHeartbeat

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE_HTML = "src/routes/monitor/browser-fixture.html"
INSTRUMENT = """
window.monitorRefresh = () => document.querySelector('button[aria-label="刷新日志"]:enabled');
window.monitorReads = [];
const fetchOriginal = window.fetch;
window.fetch = (input, options) => {
  monitorReads.push(new URL(input, location.href).pathname + new URL(input, location.href).search);
  return fetchOriginal(input, options);
};
window.monitorIntervals = new Map();
const setOriginal = window.setInterval;
const clearOriginal = window.clearInterval;
window.setInterval = (callback, delay, ...args) => {
  if (delay !== 10000) return setOriginal(callback, delay, ...args);
  const id = setOriginal(() => {}, 3600000);
  monitorIntervals.set(id, () => callback(...args));
  return id;
};
window.clearInterval = id => { monitorIntervals.delete(id); clearOriginal(id); };
window.monitorTick = () => [...monitorIntervals.values()].forEach(callback => callback());
"""


@pytest.fixture(scope="module")
def monitor_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("monitor-fixture-bundle")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:false, base:'/monitor-fixture/',"
            "esbuild:{jsx:'automatic'}, build:{outDir:process.env.MONITOR_FIXTURE_OUT,"
            "rollupOptions:{input:'src/routes/monitor/browser-fixture.html'}}});",
        ],
        env={**os.environ, "MONITOR_FIXTURE_OUT": str(output)},
        cwd=FRONTEND,
        check=True,
    )
    return output


@dataclass
class IssueControl:
    response_status: int = 200
    overview_status: int = 200
    persona_status: int = 200
    delay_overview: bool = False
    delay_warn: bool = False
    started: Event = field(default_factory=Event)
    release: Event = field(default_factory=Event)


@contextmanager
def _monitor_service(
    tmp_path: Path, bundle: Path | None = None, *, current_task: str = "合成观察任务"
) -> Iterator[tuple[str, Rig, IssueControl]]:
    rig = Rig(tmp_path)
    ledger = Ledger(tmp_path / "aureus.db", rig.clock, calendar=BudgetCalendar(UTC))
    ledger.open()
    control = IssueControl()
    heartbeat = FakeHeartbeat()
    heartbeat.cognitive_state = CognitiveState(current_task=current_task, energy_level=0)
    try:
        set_password(rig)
        ledger.record("planner", [make_attempt(succeeded=False, failure_reason="timeout PRIVATE")])
        (tmp_path / "aureus.log").write_text(line("connection PRIVATE"), encoding="utf-8")
        rig.timeline.append("judgment", "合成判断", ActorType.SYSTEM)
        rig.timeline.append("persona_changed", "合成人设变化", ActorType.SYSTEM)
        rig.timeline.append("reply_delivery_failed", "PRIVATE 原始正文", ActorType.SYSTEM)
        rig.app = build_web_app(
            config=rig.config,
            auth=rig.auth,
            channel=WebChannel(heartbeat),
            heartbeat=heartbeat,
            clock=rig.clock,
            live_hub=rig.live,
            stores=WebStoreDeps(
                session_store=rig.sessions,
                timeline_db=rig.timeline,
                ledger=ledger,
                log_dir=tmp_path,
            ),
        )

        @rig.app.middleware("http")
        async def synthetic_failures(
            request: Request, call_next: RequestResponseEndpoint
        ) -> Response:
            if request.url.path == "/api/overview" and control.overview_status != 200:
                if control.delay_overview:
                    control.started.set()
                    await asyncio.sleep(10)
                    control.release.set()
                return JSONResponse({"detail": "合成状态超时"}, status_code=control.overview_status)
            if (
                request.url.path == "/api/timeline"
                and request.query_params.get("hours") == "720"
                and control.persona_status != 200
            ):
                return JSONResponse(
                    {"detail": f"合成人设读取失败 {control.persona_status}"},
                    status_code=control.persona_status,
                )
            if request.url.path == "/api/monitor/issues":
                if control.delay_warn and request.query_params.get("level") == "warn":
                    control.started.set()
                    await asyncio.to_thread(control.release.wait, 5)
                if control.response_status != 200:
                    return JSONResponse(
                        {"detail": "合成读取被拒绝"}, status_code=control.response_status
                    )
            return await call_next(request)

        if bundle is not None:
            fixture_html = (bundle / FIXTURE_HTML).read_text(encoding="utf-8")

            async def fixture() -> HTMLResponse:
                return HTMLResponse(fixture_html)

            for path in ("/", "/monitor", "/monitor/logs"):
                rig.app.add_api_route(path, fixture, methods=["GET"], include_in_schema=False)
                rig.app.router.routes.insert(0, rig.app.router.routes.pop())
            rig.app.mount("/monitor-fixture", StaticFiles(directory=bundle))
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(rig.app, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield origin, rig, control
            finally:
                control.release.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        ledger.close()
        rig.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_monitor_logs_bookmark_filters_receipts_and_permission(
    tmp_path: Path, monitor_bundle: Path, width: int
) -> None:
    with (
        _monitor_service(tmp_path, monitor_bundle) as (origin, rig, control),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=INSTRUMENT)
        _navigate(browser, "/#monitor/logs", location="/monitor/logs")
        _evaluate(
            browser,
            """
await wait(() => text('回复投递失败') && text('规划器调用失败'), '真实聚合日志');
window.monitorClick = async label => (await wait(() => label === '刷新日志'
  ? monitorRefresh() : button(label), `按钮：${label}`)).click();
if (location.pathname !== '/monitor/logs' ||
    document.querySelector('#monitor-logs-tab').getAttribute('aria-selected') !== 'true') {
  throw Error('旧日志书签未直达日志');
}
if (monitorReads.some(path => path.startsWith('/api/overview') ||
    path.startsWith('/api/timeline'))) throw Error('日志入口预读状态');
if (text('PRIVATE')) throw Error('显示原始日志');
const card = document.querySelector('#monitor-logs-panel [role=article]');
window.savedCard = card;
card.querySelector('details').open = true;
const before = monitorReads.length;
monitorTick();
await wait(() => monitorReads.length > before && monitorRefresh(), '后台补读');
if (document.querySelector('#monitor-logs-panel [role=article]') !== savedCard ||
    !savedCard.querySelector('details').open) throw Error('刷新重建卡片');
if (text('后端忙') || text('正在保存')) throw Error('后台补读触发主动等待');
await monitorClick('深色主题');
if (document.documentElement.scrollWidth > innerWidth) throw Error('横向溢出');
""",
        )
        screenshot = tmp_path / f"monitor-logs-{width}-dark.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        control.response_status = 503
        _evaluate(
            browser,
            """
await monitorClick('刷新日志');
await wait(() => text('日志刷新失败') && text('合成读取被拒绝'), '普通失败');
if (document.querySelector('#monitor-logs-panel [role=article]') !== savedCard)
  throw Error('普通失败丢弃旧卡片');
""",
        )
        control.response_status = 200
        _evaluate(
            browser,
            """
const choose = (label, value) => {
  const select = [...document.querySelectorAll('label')]
    .find(node => node.textContent.startsWith(label)).control;
  select.value = value;
  select.dispatchEvent(new Event('change', {bubbles:true}));
};
window.chooseMonitor = choose;
choose('级别', 'error');
await wait(() => text('回复投递失败') && !text('连接异常'), '级别筛选');
choose('来源', 'channel');
await wait(() => text('回复投递失败') && !text('规划器调用失败'), '来源筛选');
choose('时间范围', '168');
await wait(() => monitorReads.some(path =>
  path.includes('hours=168&level=error&source=channel')), '时间范围请求');
await wait(monitorRefresh, '请求结束');
Object.defineProperty(document, 'visibilityState', {value:'hidden', configurable:true});
document.dispatchEvent(new Event('visibilitychange'));
const hiddenReads = monitorReads.length;
monitorTick();
await sleep(40);
if (monitorReads.length !== hiddenReads) throw Error('隐藏页面仍轮询');
delete document.visibilityState;
document.dispatchEvent(new Event('visibilitychange'));
await monitorClick('离开观察');
await wait(() => button('进入观察'), '离开');
const count = monitorReads.length;
monitorTick();
await sleep(40);
if (monitorReads.length !== count) throw Error('离页仍轮询');
await monitorClick('进入观察');
await wait(() => text('回复投递失败') && monitorRefresh(), '缓存切回');
if (document.querySelector('select').value !== '168') throw Error('筛选未保留');
""",
        )
        control.delay_warn = True
        _evaluate(browser, "chooseMonitor('级别', 'warn');")
        assert control.started.wait(5)
        _evaluate(
            browser,
            """
chooseMonitor('级别', 'error');
await wait(() => text('回复投递失败'), '切回缓存筛选');
""",
        )
        control.release.set()
        _evaluate(
            browser,
            """
await sleep(80);
if (!text('回复投递失败') || text('连接异常')) throw Error('迟到筛选覆盖当前视图');
""",
        )
        control.response_status = 403
        _evaluate(
            browser,
            """
await monitorClick('刷新日志');
await wait(() => text('合成读取被拒绝') && !text('回复投递失败'), '403 清数据');
if (text('没有活动会话')) throw Error('资源403触发全局退出');
chooseMonitor('时间范围', '24');
await wait(() => text('合成读取被拒绝') && monitorRefresh(), '403清旧筛选');
if (document.querySelector('#monitor-logs-panel [role=article]')) throw Error('拒绝后恢复旧缓存');
""",
        )
        control.response_status = 200
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            """
if (!text('没有活动会话')) await monitorClick('刷新日志');
await wait(() => text('没有活动会话'), '401 交会话层');
if (document.querySelector('#monitor-logs-panel [role=article]')) throw Error('会话失效残留日志');
""",
        )


def test_monitor_status_fields_on_demand_and_tab_navigation(
    tmp_path: Path, monitor_bundle: Path
) -> None:
    with (
        _monitor_service(tmp_path, monitor_bundle) as (origin, _rig, _control),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=INSTRUMENT)
        _navigate(browser, "/monitor")
        _evaluate(
            browser,
            """
await wait(() => text('合成观察任务') && text('合成判断') && text('合成人设变化'), '状态正文');
if (!text('0%') || !text('测试状态') || !text('仅用户可见')) throw Error('状态字段缺失');
if (monitorReads.some(path => path.startsWith('/api/monitor/issues'))) throw Error('预读日志');
const queries = monitorReads.filter(path => path.startsWith('/api/timeline'));
if (queries.length !== 3 || !queries.some(path => path.includes('hours=72&limit=10')) ||
    !queries.some(path => path.includes('hours=720&limit=6'))) throw Error('时间线请求合同');
button('日志').click();
await wait(() => location.pathname === '/monitor/logs' && text('回复投递失败'), '切日志');
button('状态').click();
await wait(() => location.pathname === '/monitor' && text('合成观察任务'), '切状态');
const count = monitorReads.filter(path => path.startsWith('/api/monitor/issues')).length;
monitorTick();
await wait(() => monitorReads.filter(path => path === '/api/overview').length > 1, '状态后台刷新');
if (monitorReads.filter(path => path.startsWith('/api/monitor/issues')).length !== count) {
  throw Error('状态页仍刷新日志');
}
if (document.documentElement.scrollWidth > innerWidth) throw Error('手机状态横向溢出');
""",
        )
        screenshot = tmp_path / "monitor-status-390.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))


def test_monitor_independent_reads_retry_and_revocation(
    tmp_path: Path, monitor_bundle: Path
) -> None:
    with (
        _monitor_service(tmp_path, monitor_bundle) as (origin, _rig, control),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=INSTRUMENT)
        control.overview_status = 504
        control.delay_overview = True
        control.persona_status = 503
        _navigate(browser, "/monitor")
        assert control.started.wait(5)
        _evaluate(
            browser,
            """
window.feedText = label =>
  document.querySelector(`[role=region][aria-label="${label}"]`)?.innerText;
window.retry = label => document.querySelector(`button[aria-label="重试${label}"]:enabled`);
await wait(() => feedText('激素')?.includes('合成判断')
  && feedText('最近活动')?.includes('合成判断')
  && feedText('人设变化')?.includes('合成人设读取失败 503'), '各时间线独立完成');
if (!text('正在读取运行状态') || text('合成观察任务')) throw Error('总览等待状态错误');
""",
        )
        control.persona_status = 200
        _evaluate(
            browser,
            """
const before = monitorReads.length;
retry('人设变化').click();
await wait(() => feedText('人设变化')?.includes('合成人设变化'), '总览挂起时只重试人设');
if (!text('正在读取运行状态') || monitorReads.length !== before + 1 ||
    !monitorReads.at(-1).includes('hours=720')) throw Error('人设重试范围错误');
""",
        )
        assert control.release.wait(12)
        _evaluate(
            browser, "await wait(() => text('合成状态超时') && retry('运行状态'), '总览超时');"
        )
        control.overview_status = 200
        control.delay_overview = False
        _evaluate(
            browser,
            """
const before = monitorReads.length;
retry('运行状态').click();
await wait(() => text('合成观察任务') &&
  document.querySelector('button[aria-label=刷新状态]:enabled'), '总览恢复');
if (monitorReads.length !== before + 1 || monitorReads.at(-1) !== '/api/overview') {
  throw Error('总览重试重复请求时间线');
}
if (!feedText('人设变化').includes('合成人设变化') || !feedText('备忘录')) {
  throw Error('数据丢失');
}
""",
        )
        control.persona_status = 503
        _evaluate(
            browser,
            """
monitorTick();
await wait(() => feedText('人设变化').includes('合成人设读取失败 503'), '普通刷新失败');
if (!feedText('人设变化').includes('合成人设变化')) throw Error('普通失败丢弃可用时间线');
""",
        )
        control.persona_status = 403
        _evaluate(
            browser,
            """
retry('人设变化').click();
await wait(() => feedText('人设变化').includes('合成人设读取失败 403'), '时间线撤权');
if (feedText('人设变化').includes('合成人设变化')) throw Error('撤权后保留时间线');
""",
        )
        control.persona_status = 504
        _evaluate(
            browser,
            """
retry('人设变化').click();
await wait(() => feedText('人设变化').includes('合成人设读取失败 504'), '撤权后重试失败');
if (feedText('人设变化').includes('合成人设变化')) throw Error('撤权后失败恢复旧数据');
button('日志').click();
await wait(() => text('回复投递失败') && monitorRefresh(), '切换日志');
button('状态').click();
await wait(() => feedText('人设变化')?.includes('合成人设读取失败 504'), '切回状态');
if (feedText('人设变化').includes('合成人设变化')) throw Error('切页恢复已撤权数据');
if (!text('合成观察任务') || !feedText('激素').includes('合成判断')) throw Error('其余分区丢失');
""",
        )
