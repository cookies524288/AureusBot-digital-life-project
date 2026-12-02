"""对照模型页旧版与 React 源码视图，不触碰发布 bundle。"""

# ruff: noqa: E501

import base64
import json
from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_model_editor_appearance import mount_legacy_source, source_console
from tests.web.test_console_models_candidate import models_service

pytestmark = pytest.mark.browser


@pytest.mark.parametrize(
    ("width", "dark"), [(1280, False), (1280, True), (390, False), (390, True)]
)
def test_models_page_source_geometry_matches_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: int, dark: bool
) -> None:
    with models_service(tmp_path, None, monkeypatch) as (api_origin, rig, _trace):
        mount_legacy_source(rig.client.app)
        rig.paths.models_config_file.write_text(
            """[[providers]]
name = "fixture-provider"
protocol = "openai"
base_url = "https://fixture.invalid/v1"

[[models]]
name = "fixture-row"
provider = "fixture-provider"
identifier = "manual-model"
vision = true
price_in = 2.5
price_out = 7.0
""",
            encoding="utf-8",
        )
        rig.log_in()
        with (
            source_console(api_origin, tmp_path) as origin,
            _console_browser(
                tmp_path / "chrome", origin, width, 844 if width == 390 else 800
            ) as browser,
        ):
            cookie = rig.client.cookies.get("aureus_session")
            assert isinstance(cookie, str)
            browser.command("Network.setCookie", name="aureus_session", value=cookie, url=origin)
            browser.command("Network.enable")

            def measure(version: str) -> dict[str, dict[str, float]]:
                return _evaluate(
                    browser,
                    f"""
document.documentElement.dataset.theme = {json.dumps("dark" if dark else "light")};
await document.fonts.ready;
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
const animations = document.getAnimations().filter(animation =>
  Number.isFinite(animation.effect?.getComputedTiming().endTime));
await Promise.all(animations.map(animation => animation.finished));
const rect = selector => {{
  const node = document.querySelector(selector);
  if (!node) throw Error(`未找到待测节点：${{selector}}`);
  const value = node.getBoundingClientRect();
  return {{x:value.x,y:value.y,width:value.width,height:value.height}};
}};
const selectors = {
                        json.dumps(
                            {
                                "legacy": {
                                    "library": "#page-models .model-library",
                                    "vendors": "#page-models .model-vendors",
                                    "main": "#page-models .model-main",
                                    "toolbar": "#page-models .model-toolbar",
                                    "list": "#page-models .model-table-wrap",
                                    "row": "#page-models #md-models tr",
                                    "card": "#page-models .model-compact",
                                },
                                "source": {
                                    "library": ".models-page .models-library",
                                    "vendors": ".models-page .models-vendors",
                                    "main": ".models-page .models-main",
                                    "toolbar": ".models-page .models-toolbar",
                                    "list": ".models-page .models-table-wrap",
                                    "row": ".models-page .models-table tbody tr",
                                    "card": ".models-page .models-model-card",
                                },
                            }
                        )
                    }[{json.dumps(version)}];
return Object.fromEntries(Object.entries(selectors).map(([name,selector])=>[name,rect(selector)]));
""",
                )

            _navigate(browser, "/legacy#models", location="/legacy")
            legacy_selector = (
                "#page-models.active .model-compact"
                if width == 390
                else "#page-models.active #md-models tr"
            )
            _evaluate(
                browser,
                f"await wait(() => document.querySelector({json.dumps(legacy_selector)})?.checkVisibility(), '旧版模型列表');",
            )
            legacy = measure("legacy")
            (tmp_path / f"legacy-{width}-{'dark' if dark else 'light'}.png").write_bytes(
                base64.b64decode(browser.command("Page.captureScreenshot")["data"])
            )

            _navigate(browser, "/models")
            selector = (
                ".models-page .models-model-card"
                if width == 390
                else ".models-page .models-table tbody tr"
            )
            _evaluate(
                browser,
                f"await wait(() => document.querySelector({json.dumps(selector)})?.checkVisibility(), '新壳模型列表');",
            )
            source = measure("source")
            (tmp_path / f"source-{width}-{'dark' if dark else 'light'}.png").write_bytes(
                base64.b64decode(browser.command("Page.captureScreenshot")["data"])
            )
            assert source.keys() == legacy.keys()
            for name in source:
                for dimension in ("x", "y", "width", "height"):
                    assert source[name][dimension] == pytest.approx(
                        legacy[name][dimension], abs=2
                    ), (
                        name,
                        dimension,
                        {"legacy": legacy, "source": source},
                    )
