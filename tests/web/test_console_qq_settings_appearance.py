"""同一合成配置下比较原版 QQ 设置与新平台手势入口。"""

import base64
import json
import os
import subprocess
from pathlib import Path

import pytest

from aureus.web import server as web_server
from aureus.web.console_assets import register_console_assets
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_organs_candidate import production_console as production_console
from tests.web.test_inbox_candidate_browser import activate as activate_settings
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
)
from tests.web.test_inbox_candidate_browser import (
    test_qq_settings_from_platform_gesture as existing_settings_flow,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def current_qq_console(production_console: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        web_server,
        "register_console_assets",
        lambda app, root, *, default: register_console_assets(
            app, production_console, default=default
        ),
    )


@pytest.mark.parametrize(("width", "height"), [(375, 820), (1280, 800)])
def test_qq_controls_match_original(
    tmp_path: Path,
    current_qq_console: None,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    reference = subprocess.run(
        ["git", "show", "dc224ded:aureus/web/static/index.html"],
        capture_output=True,
        check=True,
    ).stdout
    reference_page = tmp_path / "reference.html"
    reference_page.write_bytes(reference)
    for name in (
        "organ-graph.js",
        "resource-management.js",
        "memory-graph.js",
        "memory-flow-transfer.js",
        "inbox-retention.js",
        "timeline-live.js",
        "memory-bundles.js",
        "organ-tile.png",
    ):
        (tmp_path / name).write_bytes(web_server.INDEX_PAGE.with_name(name).read_bytes())
    monkeypatch.setattr(web_server, "INDEX_PAGE", reference_page)
    with (
        app_fixture(tmp_path, original_page=True) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/inbox")
        _form(browser, GOOD)
        evidence = Path(os.environ.get("AUREUS_QQ_EVIDENCE", tmp_path / "evidence"))
        evidence.mkdir(parents=True, exist_ok=True)
        for theme in ("light", "dark"):
            browser.evaluate(f"localStorage.setItem('aureus-theme',{json.dumps(theme)})")
            samples = {}
            for version in ("original", "candidate"):
                _navigate(browser, "/legacy#inbox" if version == "original" else "/inbox")
                if version == "original":
                    _evaluate(
                        browser, "await wait(() => window.openQQConfig, '原入口'); openQQConfig();"
                    )
                else:
                    open_settings(browser, width)
                samples[version] = _evaluate(
                    browser,
                    """
const input = await wait(() => document.querySelector(
  'input[aria-label="启用 QQ 通道"]'), 'QQ配置');
await document.fonts.ready;
const page = document.querySelector('#page-config.active,.inbox-qq-settings');
await Promise.all(page.getAnimations({subtree:true}).filter(item =>
  item.effect.getTiming().iterations !== Infinity).map(item => item.finished));
const switchNode=input.closest('.switch,.qq-config-switch');
const track = switchNode?.querySelector('.track,.qq-config-track');
const rectangle = node => {
  if(!node) return null;
  const {x,y,width,height}=node.getBoundingClientRect();return [x,y,width,height];
};
const style = node => {
  if(!node) return null;
  const css=getComputedStyle(node);
  return [css.color,css.backgroundColor,css.fontFamily,css.fontSize,css.lineHeight,
    css.padding,css.borderRadius,css.borderColor];
};
const row=input.closest('.cfg-field,.qq-setting-row');
const restore=row.querySelector('button');
const footer=document.querySelector('#cf-qq-footer,.qq-settings-save');
const group=page.querySelector('.cfg-qq-group,.qq-settings-group');
const cardStyle=style(page.querySelector('.qq-settings-page')||group);
const tag=row.querySelector('.tag,.qq-setting-tag');
const help=row.querySelector('.setting-help,.qq-setting-help');
return {theme:document.documentElement.dataset.theme, switch:rectangle(switchNode),
  track:rectangle(track), trackStyle:style(track), restore:rectangle(restore),
  restoreStyle:style(restore), row:rectangle(row),footer:rectangle(footer),
  groups:page.querySelectorAll('.cfg-qq-group,.qq-settings-group').length,
  visibleHint:!!row.querySelector('p')?.getClientRects().length,
  cardStyle, tag:rectangle(tag), helpInitiallyHidden:!help?.getClientRects().length,
  fieldFont:style(row.querySelector('.name,label')), checked:input.checked,
  folderRequests:0};
""",
                )
                (evidence / f"{version}-{theme}-{width}.png").write_bytes(
                    base64.b64decode(browser.command("Page.captureScreenshot")["data"])
                )
            (evidence / f"controls-{theme}-{width}.json").write_text(
                json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            assert samples["original"]["groups"] == samples["candidate"]["groups"] == 6
            assert samples["candidate"]["checked"] is True
            assert samples["original"]["track"][2:] == samples["candidate"]["track"][2:] == [40, 22]
            assert samples["candidate"]["helpInitiallyHidden"]
            assert samples["candidate"]["tag"] is not None
            assert fixture.config_writes == [] and fixture.folder_requests == 0


@pytest.mark.parametrize("width", [375, 1280])
def test_qq_real_write_receipts_preserved(
    tmp_path: Path,
    current_qq_console: None,
    width: int,
) -> None:
    existing_settings_flow(tmp_path, None, width)


def test_non_qq_fields_keep_original_dom(tmp_path: Path, current_qq_console: None) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('设置'), '配置设置');")
        activate_settings(browser, "心跳与回复")
        result = _evaluate(
            browser,
            """
const input = await wait(() => document.querySelector(
  'input[aria-label="分条回复"]'), '非QQ布尔字段');
const row = input.closest('.qq-setting-row');
return { parent:input.parentElement.tagName, parentClass:input.parentElement.className,
  nameTag:row.firstElementChild.firstElementChild.tagName,
  hint:row.querySelector('p')?.id, tooltip:row.querySelector('.qq-setting-help'),
  tag:row.querySelector('.qq-setting-tag'), qqTrack:row.querySelector('.qq-config-track') };
""",
        )
        assert result == {
            "parent": "DIV",
            "parentClass": "qq-setting-control",
            "nameTag": "LABEL",
            "hint": "config-setting-heartbeat.split_reply_enabled-hint",
            "tooltip": None,
            "tag": None,
            "qqTrack": None,
        }
