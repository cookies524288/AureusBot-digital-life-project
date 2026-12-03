"""3.146 发布门禁的新壳浏览器基线：刷新、切页和点击。

只测量，不在这里判断阈值；`scripts/release_gate.py` 读取指标后统一决定
是否通过。报告通过环境变量 `AUREUS_RELEASE_BROWSER_REPORT` 写出，运行次数
由 `AUREUS_RELEASE_BROWSER_RUNS` 指定。
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any, cast

import httpx
import pytest

import aureus
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    GOOD,
    SESSION_COOKIE,
    TIMELINE_TEXT,
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
    _wait_for_reload,
    _wait_head,
)

pytestmark = pytest.mark.browser


def _write_report(path: Path, payload: dict[str, Any]) -> None:
    """把指标写成 UTF-8 JSON，供发布门禁读取。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )


def _bundle_info() -> dict[str, object]:
    """记录本次浏览器基线实际使用的静态构建摘要。"""
    index = CONSOLE_ROOT / "index.html"
    assets = CONSOLE_ROOT / "assets"
    return {
        "index_sha256": hashlib.sha256(index.read_bytes()).hexdigest(),
        "asset_count": len(list(assets.glob("*"))),
    }


def test_console_release_baseline_metrics(tmp_path: Path) -> None:
    """在真实 Chromium 和合成服务上采集刷新、缓存切页和点击样本。"""
    report_path = Path(os.environ.get("AUREUS_RELEASE_BROWSER_REPORT", tmp_path / "browser.json"))
    runs = int(os.environ.get("AUREUS_RELEASE_BROWSER_RUNS", "1"))
    report: dict[str, Any] = {
        "status": "error",
        "error": None,
        "aureus_package": str(Path(aureus.__file__).resolve()),
        "runs": runs,
        "refresh_ms": [],
        "tab_ms": [],
        "click_ms": [],
        "bundle": None,
    }
    try:
        assert (CONSOLE_ROOT / "index.html").is_file() and any(
            (CONSOLE_ROOT / "assets").glob("*.js")
        ), "缺少新壳静态产物；发布门禁不构建 aureus/web/static/console"
        report["bundle"] = _bundle_info()
        with (
            _console_service(tmp_path, ready_password=True) as service,
            _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
            httpx.Client(base_url=service.origin, trust_env=False) as login_client,
        ):
            assert login_client.post("/api/login", json={"password": GOOD}).status_code == 200
            browser.command(
                "Network.setCookie",
                url=service.origin,
                name=SESSION_COOKIE,
                value=login_client.cookies[SESSION_COOKIE],
                httpOnly=True,
                sameSite="Strict",
            )
            _navigate(browser, "/", location="/overview")
            _wait_head(browser, "总览")
            for _ in range(runs):
                browser.command("Page.reload")
                _wait_for_reload(browser)
                refresh = cast(
                    float,
                    _evaluate(
                        browser,
                        """
await wait(() => heading('总览') && text('测试状态') && link('/timeline'),
  '总览首屏');
await new Promise(requestAnimationFrame);
return performance.now();
""",
                    ),
                )
                report["refresh_ms"].append(refresh)
                tab_samples = cast(
                    list[float],
                    _evaluate(
                        browser,
                        f"""
const sample = {json.dumps(TIMELINE_TEXT)};
const activate = async (path, title, content) => {{
  const start = performance.now();
  link(path).click();
  await wait(() => location.pathname === path && heading(title) && text(content), title);
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
}};
await activate('/timeline', '时间线', sample);
await activate('/overview', '总览', '测试状态');
const samples = [];
for (let index = 0; index < 10; index++) {{
  samples.push(await activate('/timeline', '时间线', sample));
  samples.push(await activate('/overview', '总览', '测试状态'));
}}
return samples;
""",
                    ),
                )
                report["tab_ms"].extend(tab_samples)
                click_samples = cast(
                    list[float],
                    _evaluate(
                        browser,
                        f"""
const sample = {json.dumps(TIMELINE_TEXT)};
const activate = async (path, title, content) => {{
  const start = performance.now();
  link(path).click();
  await wait(() => location.pathname === path && heading(title) && text(content), title);
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
}};
await activate('/timeline', '时间线', sample);
const samples = [];
for (let index = 0; index < 10; index++) {{
  const toggle = document.querySelector('button[aria-label="深色主题"]');
  if (!toggle) throw Error('时间线缺少主题切换按钮');
  const before = document.documentElement.dataset.theme;
  const expected = before === 'dark' ? 'false' : 'true';
  const start = performance.now();
  toggle.click();
  await wait(() => document.documentElement.dataset.theme !== before &&
    document.querySelector('button[aria-label="深色主题"]')?.getAttribute('aria-pressed') ===
      expected, '主题按钮未更新');
  await new Promise(requestAnimationFrame);
  samples.push(performance.now() - start);
}}
return samples;
""",
                    ),
                )
                report["click_ms"].extend(click_samples)
        report["status"] = "ok"
    except BaseException as error:
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        if report["bundle"] is None and (CONSOLE_ROOT / "index.html").is_file():
            report["bundle"] = _bundle_info()
        _write_report(report_path, report)
