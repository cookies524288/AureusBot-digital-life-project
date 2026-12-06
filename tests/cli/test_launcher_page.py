"""C# 启动页纯渲染回归：不运行 exe，不访问任何服务。"""

import json
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.skipif(sys.platform != "win32", reason="启动器使用 Windows .NET Framework"),
    pytest.mark.cli_integration,
]


class Page(HTMLParser):
    def __init__(self, markup: str) -> None:
        super().__init__()
        self.elements: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []
        self.feed(markup)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        self.text.append(data)


@pytest.fixture(scope="module")
def pages() -> dict[str, str]:
    script = Path(__file__).with_name("launcher_page_samples.ps1")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize("mode", ["loading", "ready", "failed", "exited"])
def test_status_markup(pages: dict[str, str], mode: str) -> None:
    page = Page(pages[mode])
    tags = [tag for tag, _ in page.elements]
    assert ("main", {"class": mode}) in page.elements
    assert tags.count("i") == 0
    has_loader = ("div", {"class": "loader", "aria-hidden": "true"}) in page.elements
    assert has_loader == (mode in {"loading", "ready"})
    assert tags.count("svg") == 1
    assert not {"script", "img", "iframe", "object"}.intersection(tags)
    refresh = [
        attrs["content"] for _, attrs in page.elements if attrs.get("http-equiv") == "refresh"
    ]
    expected = {"loading": ["1"], "ready": ["0;url=about:blank"]}
    assert refresh == expected.get(mode, [])
    for _, attrs in page.elements:
        for key in ("href", "src"):
            if reference := attrs.get(key):
                assert reference.startswith(("#", "data:image/x-icon;base64,"))
    if mode == "failed":
        assert "合成错误 <script> & 摘要\n请检查网页服务。" in page.text
        assert "可以关闭这个标签页，然后重新打开 Aureus.exe。" in page.text
        assert "use" not in tags


@pytest.mark.parametrize("mode", ["waiting", "crashloop"])
def test_supervisor_status_markup(pages: dict[str, str], mode: str) -> None:
    page = Page(pages[mode])
    tags = [tag for tag, _ in page.elements]
    assert ("main", {"class": mode}) in page.elements
    assert tags.count("svg") == 1
    assert not {"script", "img", "iframe", "object"}.intersection(tags)
    links = [link for tag, attrs in page.elements if tag == "a" and (link := attrs.get("href"))]
    assert len(links) == 2
    assert all(link.startswith("http://127.0.0.1:9/action/") for link in links)
    text = "".join(page.text)
    assert "RuntimeError" in text
    assert "aureus-heartbeat" in text
    assert "aureus.log" in text
    refresh = [
        attrs["content"] for _, attrs in page.elements if attrs.get("http-equiv") == "refresh"
    ]
    if mode == "waiting":
        assert refresh == ["1"]
        assert "立即重启" in text and "停止" in text
    else:
        assert refresh == []
        assert "连续崩溃，已停止自动重启" in text
        assert "重试" in text and "停止" in text
