"""新壳全局弹窗入场动效的浏览器合同：普通弹窗、抽屉、遮罩和减少动态。"""

import json
from pathlib import Path
from typing import cast

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
)
from tests.web.test_console_model_editor_appearance import source_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

# 只测计算样式和真实运行的 CSS 动画，不读取样式表文本。
MEASURE = """
const measure = (name, className, attributes = {}) => {
  const dialog = document.createElement('dialog');
  dialog.className = className;
  for (const [key, value] of Object.entries(attributes)) dialog.setAttribute(key, value);
  document.body.append(dialog);
  dialog.showModal();
  const style = getComputedStyle(dialog);
  const backdrop = getComputedStyle(dialog, '::backdrop');
  const frames = dialog.getAnimations().map(animation => animation.effect.getKeyframes());
  const sample = {
    name: style.animationName,
    duration: style.animationDuration,
    timing: style.animationTimingFunction,
    backdrop: backdrop.animationName,
    backdropDuration: backdrop.animationDuration,
    backdropFilter: backdrop.backdropFilter,
    backdropBackground: backdrop.backgroundColor,
    animations: frames.length,
    firstOpacity: frames[0]?.[0]?.opacity,
    lastOpacity: frames[0]?.at(-1)?.opacity,
    firstFilter: frames[0]?.[0]?.filter,
    firstTranslate: frames[0]?.[0]?.translate,
    firstScale: frames[0]?.[0]?.scale,
  };
  dialog.close();
  dialog.remove();
  return sample;
};
"""

# 等 0.53 秒入场结束后再取遮罩，验证常驻底色和模糊没有随动画一起消失。
SETTLE = """
const settle = async (name, className, attributes = {}) => {
  const dialog = document.createElement('dialog');
  dialog.className = className;
  for (const [key, value] of Object.entries(attributes)) dialog.setAttribute(key, value);
  document.body.append(dialog);
  dialog.showModal();
  await Promise.all(document.getAnimations()
    .filter(animation => animation.effect.getComputedTiming().iterations !== Infinity)
    .map(animation => animation.finished.catch(() => {})));
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const backdrop = getComputedStyle(dialog, '::backdrop');
  const sample = {
    name: getComputedStyle(dialog).animationName,
    backdrop: backdrop.animationName,
    filter: backdrop.backdropFilter,
    background: backdrop.backgroundColor,
  };
  dialog.close();
  dialog.remove();
  return sample;
};
"""

FOCUS_DIALOGS = {
    "plain": "",
    "audit": "console-audit-dialog",
    "graph": "console-graph-dialog",
    "text": "console-text-dialog",
    "people": "people-dialog",
    "persona": "persona-dialog",
    "organ": "organ-dialog",
    "profile": "console-profile-dialog",
}


def _assert_focus(sample: dict[str, object]) -> None:
    assert sample["name"] == "console-dialog-focus-in"
    assert sample["duration"] == "0.53s"
    assert sample["timing"] == "cubic-bezier(0.22, 0.72, 0.24, 1)"
    assert sample["backdrop"] == "console-dialog-backdrop-in"
    assert sample["backdropDuration"] == "0.53s"
    assert sample["animations"] == 1
    assert sample["firstOpacity"] == "0" and sample["lastOpacity"] == "1"
    assert sample["firstFilter"] == "blur(6px)"


def _assert_drawer(sample: dict[str, object]) -> None:
    assert sample["name"] == "console-dialog-drawer-in"
    assert sample["duration"] == "0.53s"
    assert sample["timing"] == "cubic-bezier(0.22, 0.72, 0.24, 1)"
    assert sample["backdrop"] == "console-dialog-backdrop-in"
    assert sample["backdropDuration"] == "0.53s"
    assert sample["animations"] == 1
    assert sample["firstOpacity"] == "0" and sample["lastOpacity"] == "1"
    assert sample["firstFilter"] == "blur(5px)"


def test_dialog_entrance_motion_covers_console_dialogs(tmp_path: Path) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        source_console(service.origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "no-preference"}],
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览');")
        samples = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                MEASURE
                + f"""
const samples = {{
  ...Object.fromEntries(Object.entries({json.dumps(FOCUS_DIALOGS)}).map(([name, className]) =>
    [name, measure(name, className)])),
  drawer: measure('drawer', 'drawer'),
  dataDrawer: measure('dataDrawer', '', {{'data-drawer': ''}}),
}};
return samples;
""",
            ),
        )
        for name in FOCUS_DIALOGS:
            _assert_focus(samples[name])
        assert "7px" in str(samples["plain"]["firstTranslate"])
        assert float(str(samples["plain"]["firstScale"]).split()[0]) == pytest.approx(0.985)
        _assert_drawer(samples["drawer"])
        _assert_drawer(samples["dataDrawer"])
        assert "12px" in str(samples["drawer"]["firstTranslate"])

        # 已有类选择器动画的路由 CSS 优先级更高，不会被全局兜底覆盖。
        cascade = cast(
            dict[str, object],
            _evaluate(
                browser,
                MEASURE
                + """
const style = document.createElement('style');
style.textContent = '.custom-dialog[open]{animation:custom-dialog-in .2s linear}' +
  '@keyframes custom-dialog-in{from{opacity:0}to{opacity:1}}';
document.head.append(style);
const sample = measure('custom', 'custom-dialog');
style.remove();
return sample;
""",
            ),
        )
        assert cascade["name"] == "custom-dialog-in"
        assert cascade["duration"] == "0.2s"

        # 路由自己的 ::backdrop 背景优先级更高，统一底色只兜底。
        backdrop_cascade = _evaluate(
            browser,
            """
const style = document.createElement('style');
style.textContent = '.custom-backdrop-dialog::backdrop{background:rgb(255,0,0)}';
document.head.append(style);
const dialog = document.createElement('dialog');
dialog.className = 'custom-backdrop-dialog';
document.body.append(dialog);
dialog.showModal();
const background = getComputedStyle(dialog, '::backdrop').backgroundColor;
dialog.close();
dialog.remove();
style.remove();
return background;
""",
        )
        assert backdrop_cascade == "rgb(255, 0, 0)"

        settled = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                SETTLE
                + """
return {
  plain: await settle('plain', ''),
  organ: await settle('organ', 'organ-dialog'),
};
""",
            ),
        )
        for sample in settled.values():
            assert sample["filter"] == "blur(2px)"
            assert sample["background"] == "rgba(0, 20, 25, 0.28)"

        browser.command(
            "Emulation.setEmulatedMedia",
            features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
        )
        reduced = cast(
            dict[str, dict[str, object]],
            _evaluate(
                browser,
                MEASURE
                + """
return {
  plain: measure('plain', ''),
  drawer: measure('drawer', 'drawer'),
  organ: measure('organ', 'organ-dialog'),
};
""",
            ),
        )
        for sample in reduced.values():
            assert sample["name"] == "none"
            assert sample["duration"] == "0s"
            assert sample["backdrop"] == "none"
            assert sample["backdropDuration"] == "0s"
            assert sample["animations"] == 0
            assert sample["backdropFilter"] == "blur(2px)"
            assert sample["backdropBackground"] == "rgba(0, 20, 25, 0.28)"
