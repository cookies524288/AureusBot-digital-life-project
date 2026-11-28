"""QQ 设置页的隔离浏览器回放；配置和账号关联只保存在夹具内存中。"""

import argparse
import base64
import json
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]


def main() -> None:
    """执行四组实际视口交互并保存几何数据与截图。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--chrome", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    sys.path.extend([str(ROOT / "docs/tasks/evidence/3.66"), str(args.fixture)])
    from audit_preview import Samples
    from browser_ab import _chrome, _serve, _wait_until
    from starlette.responses import JSONResponse
    from ui364_asgi import ROOTS, STATIC, AuditPreview

    from aureus.common import RuntimeConfig
    from aureus.web.config_files import ConfigService

    service = ConfigService.__new__(ConfigService)
    with patch.object(service, "read_runtime", return_value=(True, RuntimeConfig())):
        initial = service.view_runtime()
    initial["config"]["qq"].update(account_id="987654321", allowed_group_id="123456789")
    assert "quote_distance_threshold" in initial["config"]["heartbeat"]
    writes = []

    class Settings(Samples):
        def __init__(self, mode):
            super().__init__(mode)
            self.config = deepcopy(initial)

        def read(self, path, query):
            if path == "/api/config":
                return self.config
            if path == "/api/status":
                return {**super().read(path, query), "qq_link": True}
            return super().read(path, query)

    class Preview(AuditPreview):
        def __init__(self, port, root, incremental):
            ROOTS[port] = root
            super().__init__(port, root, Settings)

        async def http(self, request):
            if request.method == "PUT" and request.url.path == "/api/config":
                body = await request.json()
                changes = body["changes"]
                writes.append(changes)
                scene = self.scenes[(request.headers["host"], "normal")]
                for section, values in changes.items():
                    scene.samples.config["config"][section].update(values)
                return JSONResponse({"changed": list(changes), "restart_required": True})
            if request.method == "POST" and request.url.path == "/api/qq-link":
                return JSONResponse({"command": "合成验证码，仅测试", "expires_in": 300})
            return await super().http(request)

    STATIC["/assets/timeline-live.js"] = "timeline-live.js"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    results = []
    with (
        TemporaryDirectory(ignore_cleanup_errors=True) as profile,
        _serve(Preview, ROOT / "aureus/web/static", False) as origin,
        _chrome(args.chrome, Path(profile)) as browser,
    ):

        def click(selector):
            probe = browser.evaluate(
                """(() => {
              const node = document.querySelector(SELECTOR);
              node.scrollIntoView({block:'center',behavior:'instant'});
              const rect = node.getBoundingClientRect();
              const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
              const top = document.elementFromPoint(x,y);
              return {x,y,hit:node.contains(top),top:top?.outerHTML.slice(0,180)};
            })()""".replace("SELECTOR", json.dumps(selector))
            )
            assert probe["hit"], (selector, probe)
            for event in ["mousePressed", "mouseReleased"]:
                browser._command(
                    "Input.dispatchMouseEvent",
                    type=event,
                    x=probe["x"],
                    y=probe["y"],
                    button="left",
                    clickCount=1,
                )

        def fill(selector, value):
            click(selector)
            browser._command("Input.insertText", text=value)

        for width, height in [(1280, 900), (375, 812)]:
            browser._command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=False,
            )
            for theme in ["light", "dark"]:
                browser.navigate(f"{origin}/?fixture=normal#config")
                _wait_until(lambda: browser.evaluate("cf.tabs.has('qq')"), "设置没有加载")
                if browser.evaluate("document.documentElement.dataset.theme || 'light'") != theme:
                    browser.evaluate("$('theme-btn').click()")
                click("#cf-tabs [data-sec='qq']")
                fill("#qq-link-account", "123456789")
                click("#qq-link-form button")
                _wait_until(
                    lambda: browser.evaluate("$('qq-link-command').value.length > 0"), "验证码"
                )
                fill("#cf-search", "自动引用消息距离")
                click("#cf-search-results button")
                assert browser.evaluate("document.activeElement.id") == (
                    "cf-field-heartbeat.quote_distance_threshold"
                )
                click("#cf-search-clear")
                for key in [
                    "heartbeat.qq_emoji_followup_enabled",
                    "qq.poke_response_enabled",
                    "web.qq_avatars_enabled",
                ]:
                    click(f"[id='cf-field-{key}'] + .track")
                assert browser.evaluate("$('cf-qq-drafts').textContent") == "未保存 3 项"
                assert browser.evaluate("$('qq-link-command').value") == "合成验证码，仅测试"
                fill("#cf-password", "synthetic-password")
                click("#cf-qq-save")
                _wait_until(
                    lambda: browser.evaluate("!cf.busy && !Object.keys(cf.changes).length"),
                    "保存未完成",
                )
                assert set(writes[-1]) == {"qq", "heartbeat", "web"}
                assert browser.evaluate("!$('cf-restart').classList.contains('hidden')")
                assert browser.evaluate("$('qq-link-command').value") == "合成验证码，仅测试"
                click("[id='cf-field-heartbeat.qq_emoji_followup_enabled'] + .track")
                click("#cf-qq-reset")
                click("#confirm-dialog button[value='yes']")
                _wait_until(
                    lambda: browser.evaluate("!cf.busy && !Object.keys(cf.changes).length"),
                    "放弃未完成",
                )
                browser.evaluate("$('cf-details').scrollTop = $('cf-details').scrollHeight")
                _wait_until(lambda: browser.evaluate("!$('toasts').children.length"), "提示收起")
                metrics = browser.evaluate("""(() => {
                  const footer=$('cf-qq-footer').getBoundingClientRect();
                  const last=document.querySelector('[data-group=advanced]')
                    .getBoundingClientRect();
                  const switchNode=document.querySelector('.cfg-qq-group .switch');
                  return {width:innerWidth,pageWidth:document.documentElement.scrollWidth,
                    theme:document.documentElement.dataset.theme||'light',
                    lastBottom:last.bottom,footerTop:footer.top,footerBottom:footer.bottom,
                    switchHeight:switchNode.getBoundingClientRect().height,
                    saveHeight:$('cf-qq-save').getBoundingClientRect().height,
                    columns:getComputedStyle(document.querySelector('.cfg-qq-fields')).gridTemplateColumns,
                    challenge:$('qq-link-command').value, drafts:$('cf-qq-drafts').textContent};
                })()""")
                metrics["errors"] = list(browser.errors)
                print(metrics, flush=True)
                assert metrics["theme"] == theme and metrics["pageWidth"] <= width
                assert metrics["lastBottom"] <= metrics["footerTop"] + 1
                assert metrics["footerBottom"] <= height and not browser.errors
                if width == 375:
                    assert min(metrics["switchHeight"], metrics["saveHeight"]) >= 44
                results.append(metrics)
                shot = browser._command("Page.captureScreenshot", format="png")
                (output / f"qq-{width}-{theme}.png").write_bytes(base64.b64decode(shot["data"]))
        (output / "metrics.json").write_text(
            json.dumps({"cases": results, "writes": writes}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
