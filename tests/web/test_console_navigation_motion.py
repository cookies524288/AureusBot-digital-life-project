"""3.152 导航、品牌和二级弹层的真实浏览器交互。"""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import Browser
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
from tests.web.test_console_model_editor_appearance import click_element
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def page(tmp_path: Path) -> Iterator[Browser]:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        settings_console(service.origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1440, 900) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览就绪');")
        yield browser


def test_sidebar_brand_and_backdrop(page: Browser) -> None:
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=20, y=100)
    result = _evaluate(
        page,
        """
const nav = document.querySelector('.console-nav');
const mark = nav.querySelector('.shell-brand-link');
const label = nav.querySelector('.shell-brand .shell-label');
const backdrop = document.querySelector('.shell-backdrop');
const timing = node => getComputedStyle(node).transitionDelay.split(',')[0];
const before = [timing(mark),timing(label),getComputedStyle(label).filter];
await wait(() => getComputedStyle(label).opacity === '1', '软件名渐显');
return {before, entries:[...nav.querySelectorAll('.shell-label')].map(e=>e.textContent),
  backdrop:getComputedStyle(backdrop).backdropFilter,color:getComputedStyle(backdrop).backgroundColor,
  edge:getComputedStyle(nav,'::after').pointerEvents,filter:getComputedStyle(label).filter};
""",
    )
    assert isinstance(result, dict)
    assert not {"更多页面", "主题", "修改密码"}.intersection(result["entries"])
    assert result["before"] == ["0.46s", "1.16s", "blur(5px)"]
    assert result["filter"] == "blur(0px)"
    assert result["backdrop"] == "blur(2px)" and result["color"] == "rgba(0, 0, 0, 0)"
    assert result["edge"] == "none"
    page.command("Input.dispatchMouseEvent", type="mouseMoved", x=400, y=200)
    _evaluate(
        page,
        "await wait(() => getComputedStyle(document.querySelector('.shell-backdrop'))"
        ".backdropFilter "
        "=== 'blur(0px)', '背景复原');",
    )


def test_shutdown_dialog_closes_only_on_background(page: Browser) -> None:
    selector = '.console-nav button[aria-label="关闭程序"]'
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '关机确认');")
    click_element(page, ".ui-confirm-dialog h2")
    assert page.evaluate("!!document.querySelector('.ui-confirm-dialog:modal')")
    page.command(
        "Input.dispatchMouseEvent", type="mousePressed", x=500, y=20, button="left", clickCount=1
    )
    page.command(
        "Input.dispatchMouseEvent", type="mouseReleased", x=500, y=20, button="left", clickCount=1
    )
    _evaluate(page, "await wait(() => !document.querySelector('dialog:modal'), '点击背景取消');")
    click_element(page, selector)
    _evaluate(page, "await wait(() => document.querySelector('dialog:modal'), '重新打开确认框');")


def test_route_blur_fade_and_reduced_motion(page: Browser) -> None:
    result = _evaluate(
        page,
        """
link('/timeline').click();
await wait(() => location.pathname === '/timeline' && heading('时间线'), '时间线');
const animation=document.querySelector('.console-route').getAnimations()[0];
const frames = animation.effect.getKeyframes().map(f=>[f.filter,f.opacity]);
return [animation.effect.getTiming().duration,...frames];
""",
    )
    assert result == [360, ["blur(5px)", "0"], ["blur(0px)", "1"]]
    page.command(
        "Emulation.setEmulatedMedia",
        features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
    )
    result = _evaluate(
        page,
        """
link('/overview').click();
await wait(() => location.pathname === '/overview' && heading('总览'), '总览');
return document.querySelector('.console-route').getAnimations().length;
""",
    )
    assert result == 0


@pytest.mark.parametrize("width,height,theme", [(1280, 800, "light"), (375, 812, "dark")])
def test_platform_gesture_and_settings_heading(
    tmp_path: Path, width: int, height: int, theme: str
) -> None:
    from tests.web.test_console_browser import _form, _wait_head
    from tests.web.test_inbox_candidate_browser import app_fixture, open_settings

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('[aria-label=\"进入 QQ 会话\"]'), 'QQ 图标');",
        )
        assert not browser.evaluate(
            "!!document.querySelector('.inbox-settings-button') || "
            "[...document.querySelectorAll('button')].some(b=>"
            "b.textContent.trim()==='打开 QQ 设置')"
        )
        open_settings(browser, width)
        _navigate(browser, "/config")
        _wait_head(browser, "设置")
        browser.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
        assert (
            browser.evaluate(
                "getComputedStyle(document.querySelector('.full-config-head-row')).backgroundColor"
            )
            == "rgba(0, 0, 0, 0)"
        )


def test_organ_name_in_flow_and_drawer(tmp_path: Path) -> None:
    from tests.web.test_console_browser import _form
    from tests.web.test_console_organs_candidate import _service

    with (
        _service(tmp_path, None) as (api_origin, _, _),
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/organs")
        _form(browser, GOOD)
        name = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('button[data-organ=replyer]'), '回复器节点');
node.click();
const drawer = await wait(() => document.querySelector('dialog.organ-dialog:modal'), '器官详情');
return [node.getAttribute('aria-label'), drawer.querySelector('h2').textContent.trim()];
""",
        )
        assert name == ["REPLYER", "REPLYER"]
