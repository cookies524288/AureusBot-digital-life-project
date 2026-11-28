"""使用合成配置与回环目录应答测量模型页；不启动产品实例。"""

import argparse
import base64
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[4]


def main() -> None:
    """核对编辑入口、按压动画与键盘搜索，保存四组真实浏览器截图。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.extend([str(ROOT / "docs/tasks/evidence/3.66"), str(args.fixture)])
    from audit_preview import Samples
    from browser_ab import _chrome, _serve, _wait_until
    from starlette.responses import JSONResponse
    from ui364_asgi import ROOTS, STATIC, AuditPreview

    class Preview(AuditPreview):
        def __init__(self, port, root, incremental):
            ROOTS[port] = root
            super().__init__(port, root, Samples)

        async def http(self, request):
            if request.method == "POST" and request.url.path == "/api/models/catalog":
                return JSONResponse({"models": ["fixture-text", "fixture-blue"]})
            return await super().http(request)

    STATIC["/assets/timeline-live.js"] = "timeline-live.js"
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    with (
        TemporaryDirectory(ignore_cleanup_errors=True) as profile,
        _serve(Preview, ROOT / "aureus/web/static", False) as origin,
        _chrome(args.chrome, Path(profile)) as browser,
    ):

        def key(name):
            for event in ("keyDown", "keyUp"):
                browser._command("Input.dispatchKeyEvent", type=event, key=name, code=name)

        for width, height in ((1280, 900), (375, 812)):
            browser._command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=False,
            )
            for theme in ("light", "dark"):
                browser.navigate(f"{origin}/?fixture=normal&size={width}&theme={theme}#models")
                _wait_until(
                    lambda: browser.evaluate("!!document.querySelector('.model-action')"),
                    "未载入合成模型",
                )
                if browser.evaluate("document.documentElement.dataset.theme || 'light'") != theme:
                    browser.evaluate("$('theme-btn').click()")
                assert (
                    browser.evaluate("document.documentElement.dataset.theme || 'light'") == theme
                )
                selector = "#md-models" if width > 820 else "#md-cards"
                browser.evaluate(
                    f"window.buttons = [...document.querySelectorAll('{selector} .model-action')]"
                )
                browser.evaluate("buttons[1].scrollIntoView({block:'center',behavior:'instant'})")
                rects = browser.evaluate("buttons.map(b=>b.getBoundingClientRect().toJSON())")
                assert len(rects) == 3 and all(r["width"] == r["height"] == 30 for r in rects)
                assert len({r["top"] for r in rects}) == 1
                page_width = browser.evaluate("document.documentElement.scrollWidth")
                assert page_width <= width, (page_width, width)
                point = {"x": rects[1]["x"] + 15, "y": rects[1]["y"] + 15}
                for motion in ("no-preference", "reduce"):
                    browser._command(
                        "Emulation.setEmulatedMedia",
                        features=[{"name": "prefers-reduced-motion", "value": motion}],
                    )
                    browser._command("Input.dispatchMouseEvent", type="mouseMoved", **point)
                    shift = (
                        "((v)=>new DOMMatrix(v==='none'?undefined:v).m42)"
                        "(getComputedStyle(buttons[1]).transform)"
                    )
                    _wait_until(
                        lambda shift=shift, motion=motion: (
                            browser.evaluate(shift) == (-1 if motion == "no-preference" else 0)
                        ),
                        "悬停位移",
                    )
                    browser._command(
                        "Input.dispatchMouseEvent",
                        type="mousePressed",
                        button="left",
                        clickCount=1,
                        **point,
                    )
                    _wait_until(
                        lambda shift=shift, motion=motion: (
                            browser.evaluate(shift) == (1 if motion == "no-preference" else 0)
                        ),
                        "按压位移",
                    )
                    browser._command("Input.dispatchMouseEvent", type="mouseMoved", x=1, y=1)
                    browser._command(
                        "Input.dispatchMouseEvent", type="mouseReleased", button="left", x=1, y=1
                    )
                browser.evaluate("buttons[0].focus()")
                key("Tab")
                assert browser.evaluate(
                    "document.activeElement === buttons[1] && "
                    "getComputedStyle(buttons[1]).outlineWidth === '2px'"
                )
                for event in ("mousePressed", "mouseReleased"):
                    browser._command(
                        "Input.dispatchMouseEvent", type=event, button="left", clickCount=1, **point
                    )
                trigger = "document.querySelector('#model-editor-body .searchable-select > button')"
                _wait_until(
                    lambda trigger=trigger: browser.evaluate(f"!!{trigger} && !{trigger}.disabled"),
                    "厂商目录",
                )
                browser.evaluate(trigger + ".click()")
                browser._command("Input.insertText", text="BLUE")
                assert (
                    browser.evaluate("document.activeElement.getAttribute('role')") == "searchbox"
                )
                key("ArrowDown")
                shot = browser._command("Page.captureScreenshot", format="png")
                (args.output / f"{width}-{theme}.png").write_bytes(base64.b64decode(shot["data"]))
                key("Enter")
                assert (
                    browser.evaluate("document.querySelector('[aria-label=模型标识符]').value")
                    == "fixture-blue"
                )
                results.append(
                    {
                        "width": width,
                        "height": height,
                        "theme": theme,
                        "button_rects": rects,
                        "normal_shift": [-1, 1],
                        "reduced_shift": [0, 0],
                    }
                )
        assert not browser.errors, browser.errors
    (args.output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
