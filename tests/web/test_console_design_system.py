"""在合成图谱上检查节点、连线与正文的字体同步。"""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_graph_candidate import CATEGORIES, _grant, _graph_service
from tests.web.test_server import GOOD

pytestmark = pytest.mark.browser


def test_graph_font_changes_on_existing_nodes_and_edges(tmp_path: Path) -> None:
    with (
        _graph_service(tmp_path, None) as api_origin,
        httpx.Client(base_url=api_origin, trust_env=False) as client,
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        _grant(client, api_origin, "合成实例", CATEGORIES)
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/memory/graph")
        result = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('.memory-graph-node text'), '实体名称');
const edge = await wait(() => document.querySelector('.memory-graph-edge text'), '关系标签');
const fonts = () => [document.body, node, edge].map(el => getComputedStyle(el).fontFamily);
const pixel = fonts(); document.documentElement.dataset.font = 'system';
return [pixel, fonts()];
""",
        )
        assert isinstance(result, list)
        pixel, system = result
        assert len(set(pixel)) == len(set(system)) == 1
        assert "Ark Pixel" in pixel[0] and "Ark Pixel" not in system[0]
