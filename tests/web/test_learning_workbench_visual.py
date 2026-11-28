"""合成工作台的宿主边框、图标和窄屏几何检查。"""

import base64
import json
from pathlib import Path

import pytest

from tests.web.test_learning_workbench_browser import WORKBENCH_RESPONSES, _open_browser

pytestmark = pytest.mark.browser


def test_workbench_visual_geometry_and_theme(tmp_path: Path) -> None:
    evidence = Path("build/378-visual")
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    with _open_browser(tmp_path) as browser:
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_RESPONSES)
        for width in (1280, 820, 375):
            browser.open("learning", width=width, height=900)
            assert browser.evaluate("""(async () => {
              for (let attempt = 0; attempt < 100; attempt++) {
                if (document.querySelector('#learning-workbench-host')?.shadowRoot
                  ?.querySelector('[role=tab]')) return true;
                await new Promise(resolve => setTimeout(resolve, 25));
              }
              return false;
            })()""")
            for theme in ("light", "dark"):
                browser.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
                browser.evaluate(f"window.__aureusWorkbenchApplyTheme('{theme}')")
                for tab in ("表达方式", "黑话", "表情包"):
                    result = browser.evaluate(
                        """(async () => {
                      const host = document.querySelector('#learning-workbench-host');
                      const root = host.shadowRoot;
                      const visible = node => node.getClientRects().length > 0;
                      const tab = [...root.querySelectorAll('[role=tab]')]
                        .find(node => node.textContent.includes(TAB));
                      if (!tab) throw Error('找不到页签 ' + TAB);
                      tab.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, button:0}));
                      await new Promise(resolve => setTimeout(resolve, 350));
                      if (root.querySelector('[role=tab][aria-selected=true]')?.textContent !== TAB)
                        throw Error('未切换到 ' + TAB);
                      const shell = host.getBoundingClientRect();
                      const inputs = root.querySelectorAll('input[aria-label^=搜索]');
                      const search = [...inputs].find(visible);
                      const icon = search?.parentElement.querySelector('svg.lucide-search');
                      const style = getComputedStyle(host);
                      const searches = search && icon ? {
                        padding: parseFloat(getComputedStyle(search).paddingLeft),
                        iconLeft: icon.getBoundingClientRect().left
                          - search.getBoundingClientRect().left,
                        iconWidth: icon.getBoundingClientRect().width,
                        centerError: Math.abs(icon.getBoundingClientRect().top + 8
                          - search.getBoundingClientRect().top - search.offsetHeight / 2),
                        mask: getComputedStyle(icon).maskImage,
                      } : null;
                      return {tab: TAB, width: innerWidth,
                        theme: document.documentElement.dataset.theme,
                        radius: parseFloat(style.borderRadius), border: style.borderTopWidth,
                        background: style.backgroundColor, shadow: style.boxShadow,
                        left: shell.left, right: shell.right, top: shell.top, bottom: shell.bottom,
                        inFrame: Boolean(host.closest('#pages')), searches,
                        overflow: document.documentElement.scrollWidth > innerWidth,
                        errors: window.fixture.errors};
                    })()""".replace("TAB", json.dumps(tab))
                    )
                    assert isinstance(result, dict)
                    results.append(result)
                    assert result["radius"] > 0 and result["border"] == "1px", result
                    assert result["shadow"] != "none", result
                    assert 0 <= result["left"] < result["right"] <= width, result
                    assert result["inFrame"] and 0 <= result["top"] < result["bottom"] <= 900, (
                        result
                    )
                    assert not result["overflow"] and not result["errors"], result
                    assert result["searches"], result
                    assert result["searches"]["padding"] == 34, result
                    assert result["searches"]["iconWidth"] == 16, result
                    assert result["searches"]["iconLeft"] == 10, result
                    assert result["searches"]["centerError"] <= 1, result
                    assert result["searches"]["mask"] != "none", result
                    screenshot = browser.command("Page.captureScreenshot", format="png")
                    (evidence / f"{width}-{theme}-{tab}.png").write_bytes(
                        base64.b64decode(screenshot["data"])
                    )
    (evidence / "geometry.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
