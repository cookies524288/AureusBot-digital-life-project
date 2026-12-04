"""3.152 导航动效和全局二级弹层的浏览器合同。"""

from pathlib import Path

import pytest

from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
)
from tests.web.test_console_model_editor_appearance import source_console

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"


def test_sidebar_motion_navigation_entries_and_platform_settings_gesture(
    tmp_path: Path,
) -> None:
    """侧栏动效分阶段且导航精简，平台桌面设置只保留右键入口。"""
    with _console_service(tmp_path, ready_password=True) as service:
        with (
            source_console(service.origin, tmp_path / "source") as origin,
            _console_browser(tmp_path / "chrome", origin, 1440, 900) as browser,
        ):
            cookie = service.sessions
            del cookie  # 登录由共享控制台登录助手处理，合成服务已配置固定密码。
            browser.command("Network.enable")
            _navigate(browser, "/overview")
            sample = _evaluate(
                browser,
                """
const nav = document.querySelector('.console-nav');
const brand = document.querySelector('.shell-brand-link');
const label = document.querySelector('.shell-brand .shell-label');
nav.dispatchEvent(new PointerEvent('pointerenter', {bubbles:false}));
nav.dispatchEvent(new MouseEvent('mouseenter', {bubbles:false}));
return {
  entries: [...nav.querySelectorAll('.shell-label')].map(node => node.textContent.trim()),
  backdrop: getComputedStyle(document.querySelector('.shell-backdrop')).backdropFilter,
  edge: getComputedStyle(nav, '::after').filter,
  edgeOpacity: getComputedStyle(nav, '::after').opacity,
  logoDuration: getComputedStyle(brand).transitionDuration,
  logoDelay: getComputedStyle(brand).transitionDelay,
  textDelay: getComputedStyle(label).transitionDelay,
  textFilter: getComputedStyle(label).filter,
  platformButton: Boolean(document.querySelector('.inbox-settings-button')),
};
""",
            )
            assert isinstance(sample, dict)
            assert not {"更多页面", "主题", "修改密码"}.intersection(sample["entries"])
            assert "blur(2px)" == sample["backdrop"]
            assert sample["edgeOpacity"] == "1"
            assert "blur(5px)" in sample["edge"]
            assert "0.7s" in sample["logoDuration"]
            assert "0.46s" in sample["logoDelay"]
            assert "0.46s" in sample["textDelay"]
            assert "blur(5px)" in sample["textFilter"]
            assert sample["platformButton"] is False


def test_secondary_dialog_closes_from_backdrop_but_not_content(
    tmp_path: Path,
) -> None:
    """共用背景关闭流程仅在指针落于弹层背景时生效。"""
    with _console_service(tmp_path, ready_password=True) as service:
        with (
            source_console(service.origin, tmp_path / "source") as origin,
            _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        ):
            _navigate(browser, "/overview")
            result = _evaluate(
                browser,
                """
const dialog = document.createElement('dialog');
dialog.className = 'ui-dialog';
dialog.innerHTML = '<button type="button">内容</button><div style="height:800px">留白</div>';
document.body.append(dialog);
dialog.showModal();
dialog.querySelector('button').dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}));
const contentStayedOpen = dialog.open;
dialog.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true}));
const backdropClosed = !dialog.open;
dialog.remove();
return {contentStayedOpen, backdropClosed};
""",
            )
            assert result == {"contentStayedOpen": True, "backdropClosed": True}

