"""记忆检修和移除页的旧地址可回到文字卡片。"""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_console_memory_pictures import _picture_service
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("route", ["/memory/inspection", "/memory/operations"])
def test_retired_memory_pages_open_text_cards(
    tmp_path: Path, built_console: None, route: str
) -> None:
    with (
        _picture_service(tmp_path, None) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, route, location="/memory/text")
        _evaluate(browser, "await wait(() => heading('文字记忆'), '旧地址回到文字页');")
