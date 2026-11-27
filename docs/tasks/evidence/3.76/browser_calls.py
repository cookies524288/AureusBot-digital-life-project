"""只用 3.64 的合成回环夹具和隔离 Chrome 核验实际静态页面。"""

import argparse
import base64
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def main() -> None:
    """核对真实页面主题、文本和几何，并保存八个本地浏览器画面。"""
    sys.path.append(str(HERE.parent / "3.66"))
    from browser_ab import _chrome, _serve, _wait_until

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.append(str(args.fixture.resolve(strict=True)))
    from audit_preview import Samples, inbox_keys
    from ui364_asgi import ROOTS, STATIC, AuditPreview

    class Calls(Samples):
        def read(self, path, query):
            if path in ("/api/status", "/api/overview"):
                return {**super().read(path, query), "thinking": True, "maintenance_paused": False}
            if path == "/api/inbox/typing":
                return {"typing": True}
            if path == "/api/live-round":
                return {
                    "active": True,
                    "round": {
                        "id": 376,
                        "conversation": inbox_keys(False)[0],
                        "calls": [
                            {
                                "organ": "planner",
                                "label": "规划",
                                "model": "synthetic-planner",
                                "status": "completed",
                                "duration_ms": 812,
                            },
                            {
                                "organ": "replyer",
                                "label": "回复器",
                                "model": "synthetic-replyer",
                                "status": "running",
                                "duration_ms": 420,
                            },
                            {
                                "organ": "judge",
                                "label": "判断",
                                "model": "",
                                "status": "rejected",
                                "duration_ms": None,
                                "reason": "合成拒绝",
                            },
                        ],
                        "tools": [dict(action="query_memory", status="completed", duration_ms=270)],
                        "total_first_token_ms": None,
                    },
                }
            return super().read(path, query)

    class Preview(AuditPreview):
        def __init__(self, port, root, incremental):
            ROOTS[port] = root
            super().__init__(port, root, Calls)

    STATIC["/assets/timeline-live.js"] = "timeline-live.js"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    metrics = []
    with (
        TemporaryDirectory(ignore_cleanup_errors=True) as profile,
        _serve(Preview, ROOT / "aureus/web/static", False) as origin,
        _chrome(args.chrome, Path(profile)) as browser,
    ):
        for width, height in [(1280, 900), (375, 812)]:
            browser._command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=False,
            )
            for theme in ["light", "dark"]:
                for page in ["overview", "inbox"]:
                    browser.navigate(f"{origin}/?fixture=normal#{page}")
                    current_theme = "document.documentElement.dataset.theme || 'light'"
                    if browser.evaluate(current_theme) != theme:
                        browser.evaluate("document.getElementById('theme-btn').click()")
                    assert browser.evaluate(current_theme) == theme
                    if page == "inbox":
                        _wait_until(
                            lambda: browser.evaluate("state.page === 'inbox' && state.loggedIn"),
                            "进入平台桌面",
                        )
                        browser.evaluate("document.querySelector('#inbox-open-qq').click()")
                        _wait_until(
                            lambda: browser.evaluate(
                                "!!document.querySelector('.inbox-conversation')"
                            ),
                            "会话按钮",
                        )
                        browser.evaluate("document.querySelector('.inbox-conversation').click()")
                    node = f"document.querySelector('#{page}-live-calls')"
                    check = f"{node}?.textContent.includes('synthetic-replyer')"
                    _wait_until(lambda check=check: browser.evaluate(check), "缺少实时调用清单")
                    browser.evaluate(
                        f"{node}.scrollIntoView({{block:'center',behavior:'instant'}})"
                    )
                    result = browser.evaluate(
                        """(() => {
                      const section = NODE, bounds = section.getBoundingClientRect();
                      return {theme:document.documentElement.dataset.theme || 'light',
                        width:innerWidth, pageWidth:document.documentElement.scrollWidth,
                        bounds:[bounds.left,bounds.top,bounds.right,bounds.bottom],text:section.innerText,
                        statusHeight:document.querySelector('#ov-state').closest('.ov-slot').offsetHeight,
                        callHeight:document.querySelector('.ov-reference').offsetHeight};
                    })()""".replace("NODE", node)
                    )
                    result.update(page=page, errors=list(browser.errors))
                    assert result["pageWidth"] <= width and not browser.errors
                    assert "查询记忆" in result["text"] and "等待首字" in result["text"]
                    print(page, width, theme, result, flush=True)
                    metrics.append(result)
                    screenshot = browser._command("Page.captureScreenshot", format="png")
                    target = output / f"{page}-{width}-{theme}.png"
                    target.write_bytes(base64.b64decode(screenshot["data"]))
        (output / "metrics.json").write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
