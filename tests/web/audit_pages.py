"""Fixed console routes backed by the same synthetic servers as release tests."""

import json
from collections.abc import Callable
from pathlib import Path

import httpx

from aureus.web.console_assets import CONSOLE_PAGE_PATHS
from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_console_chat import _chat_service
from tests.web.test_console_learning_candidate import WORKBENCH_FIXTURE
from tests.web.test_console_learning_emoji import EMOJI_FIXTURE
from tests.web.test_console_learning_text_jargon import LEARNING_FIXTURE
from tests.web.test_console_memory_graph_candidate import CATEGORIES, _grant, _graph_service
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_console_memory_profiles import _profiles_service
from tests.web.test_console_memory_text_candidate import _seed
from tests.web.test_console_monitor_candidate import _monitor_service
from tests.web.test_console_organs_candidate import _service as organ_service
from tests.web.test_console_people_candidate import _people_service
from tests.web.test_console_persona_candidate import GOOD as PERSONA_LOGIN
from tests.web.test_console_persona_candidate import _persona_service
from tests.web.test_console_plugin_snapshot_browser import (
    _CHECK_INSTALLED,
    _contributions,
    _write_package,
)
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_timeline_api import GOOD, NOW


def configure_browser(browser: Browser, width: int, height: int, scale: float, dark: bool) -> None:
    browser.command(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=scale,
        mobile=width < 500,
    )
    _set_motion_preference(browser, reduced=True)
    theme = "dark" if dark else "light"
    browser.command(
        "Page.addScriptToEvaluateOnNewDocument",
        # Fix the query update date shown in Overview to match the synthetic server.
        source=f"""
localStorage.setItem('aureus-theme', '{theme}');
if (location.pathname === '/overview') {{
  Date.now = () => {int(NOW.timestamp() * 1000)} + Math.floor(performance.now());
}}
""",
    )


def _login(browser: Browser, origin: str, *, graph: bool = False, password: str = GOOD) -> None:
    browser.origin = origin
    with httpx.Client(base_url=origin, trust_env=False) as client:
        client.post("/api/login", json={"password": password}).raise_for_status()
        if graph:
            _grant(client, origin, "合成实例", CATEGORIES)
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )


def run_pages(
    root: Path,
    width: int,
    height: int,
    scale: float,
    dark: bool,
    capture: Callable[[Browser, str], None],
    smoke: bool,
) -> None:
    errors: list[Exception] = []
    visited: set[str] = set()

    def folder(name: str) -> Path:
        path = root / name
        path.mkdir()
        return path

    def visit(
        path: str,
        title: str,
        ready: str = "true",
        *,
        redirect: str | None = None,
        action: str = "",
        fixture: str = "",
    ) -> None:
        name = path.strip("/").replace("/", "-").replace("?tab=", "-").split("&")[0]
        destination = redirect or path.split("?")[0]
        try:
            if action:
                _evaluate(browser, action)
            elif fixture:
                hook = browser.command("Page.addScriptToEvaluateOnNewDocument", source=fixture)
                try:
                    _navigate(browser, path, location=destination)
                finally:
                    browser.command(
                        "Page.removeScriptToEvaluateOnNewDocument", identifier=hook["identifier"]
                    )
            else:
                _navigate(browser, path, location=destination)
            _evaluate(
                browser,
                f"""
const title = {json.dumps(title)};
await wait(() => location.pathname === {json.dumps(destination)}
  && heading(title) && !heading(title).closest('[inert]') && ({ready}),title);
""",
            )
            capture(browser, name)
            visited.add(path)
        except Exception as exc:
            exc.add_note(path)
            errors.append(exc)

    if not smoke:
        _write_package(root / "plugins", "audit", _contributions("audit"))
    with (
        _console_service(
            folder("shell"), ready_password=True, plugins_dir=root / "plugins"
        ) as service,
        _console_browser(root / "profile", service.origin, width, height) as browser,
    ):
        configure_browser(browser, width, height, scale, dark)
        visit("/auth", "登录 Aureus", "button('登录')")
        _login(browser, service.origin)
        visit("/overview", "总览", "text('测试状态')")
        if not smoke:
            visit("/timeline", "时间线", "text('合成控制台活动记录')")
            visit(
                "/unrecognized",
                "找不到这个页面",
                action="""
history.pushState({}, '', '/unrecognized');
window.dispatchEvent(new PopStateEvent('popstate', {state:history.state}));
""",
            )
            visit(
                "/learning",
                "学习",
                "document.querySelector('textarea') && "
                "learningCalls.filter(call => call.path.endsWith('/workbench-ids/status'))"
                ".length > 1 && !text('工作台 ID 整理')",
                fixture=LEARNING_FIXTURE,
            )
            visit(
                "/learning?tab=jargon",
                "学习",
                "text('合成冰桥') && text('穿越冰面')",
                fixture=LEARNING_FIXTURE,
            )
            visit(
                "/learning?tab=expression",
                "学习",
                "text('旧会话合成表达')",
                fixture=WORKBENCH_FIXTURE,
            )
            visit(
                "/learning?tab=emoji&emojiStatus=all&emojiFormat=gif",
                "学习",
                "text('合成表情示例') && emojiFixture.thumbnailReads === 2",
                fixture=EMOJI_FIXTURE,
            )
            visit("/plugins", "插件", "button('已安装')?.ariaSelected === 'true' && text('梗百科')")
            visit(
                "/extensions/audit/home",
                "audit 扩展页",
                "text('audit 扩展内容')",
                action=_CHECK_INSTALLED
                + """
button('已安装').click();
await click('audit', '确认并启用');
await click('audit', '打开扩展');
await follow('/extensions/audit/home');
""",
            )
            visit("/extensions/welcome-panel/home", "扩展未打开")
            with _chat_service(folder("chat")) as chat:
                _login(browser, chat.origin)
                visit("/chat", "私聊", "text('合成历史 64')")
            with _people_service(folder("people"), CONSOLE_ROOT) as (origin, _):
                _login(browser, origin)
                visit("/people", "人际", "text('机器人')")
            with _profiles_service(folder("profiles"), None) as profiles:
                _login(browser, profiles.origin)
                visit("/memory/profiles", "维护人物画像", "button('下一页')")
            with _graph_service(folder("graph"), None) as origin:
                _login(browser, origin, graph=True)
                visit("/memory/graph", "关系图", "document.querySelector('.ui-network-edge')")
            with _monitor_service(folder("monitor")) as (origin, _, _):
                _login(browser, origin)
                visit("/monitor", "观察", "text('合成观察任务')")
                visit("/monitor/logs", "观察", "text('回复投递失败')")
            with _persona_service(folder("persona")) as (origin, _, _):
                _login(browser, origin, password=PERSONA_LOGIN)
                visit("/persona", "人设", "document.querySelector('input:enabled')")
        with _picture_service(folder("pictures"), None) as pictures:
            _seed(pictures)
            _login(browser, pictures.origin)
            visit("/memory", "长期记忆", "text('段落原文 00')")
            if not smoke:
                visit("/memory/images", "图片记忆", "text('合成归档图片')")
                visit("/memory/flow", "记忆流", "text('没有符合条件的记忆事件')")
                for suffix in ("text", "inspection", "operations"):
                    visit(
                        "/memory/" + suffix,
                        "长期记忆",
                        "text('段落原文 00')",
                        redirect="/memory/text",
                    )
        with app_fixture(folder("settings")) as (origin, fixture, _):
            fixture.screenshot_layout = True
            _login(browser, origin)
            visit("/config", "设置", "document.querySelector('input[type=search]:enabled')")
            visit("/inbox", "平台桌面", "text('QQ 空间')")
            if not smoke:
                visit("/data-management", "数据管理", "text('还没有导出记录')")
        with organ_service(folder("organs"), None) as (origin, _, _):
            _login(browser, origin)
            visit("/models", "模型库", "button('添加模型')")
            visit("/organs", "器官", "text('PLANNER')")
            if not smoke:
                visit("/keys", "密钥库", "button('添加密钥')")
                visit("/prompts", "高级提示词模板", "document.querySelector('textarea')")
    if errors:
        raise ExceptionGroup("Fixed pages", errors)
    if not smoke and (missing := set(CONSOLE_PAGE_PATHS) - visited):
        raise AssertionError(f"Missing console routes: {sorted(missing)}")
