"""同一合成配置下比较原版 QQ 设置与新平台手势入口。"""

import base64
import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response

from aureus.web import server as web_server
from aureus.web.console_assets import _CONSOLE_PAGES, register_console_assets
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
)
from tests.web.test_console_browser import (
    built_console as built_console,
)
from tests.web.test_inbox_candidate_browser import activate as activate_settings
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    settings_value,
)
from tests.web.test_inbox_candidate_browser import (
    test_qq_settings_from_platform_gesture as existing_settings_flow,
)
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture
def current_qq_console(built_console: None, monkeypatch: pytest.MonkeyPatch) -> None:
    source_origin = os.environ.get("AUREUS_QQ_SOURCE_ORIGIN")
    if source_origin:

        def register_source(app: FastAPI, root: Path, *, default: bool) -> None:
            async def source(request: Request) -> Response:
                path = request.url.path if request.url.path.startswith("/console/") else "/console/"
                async with httpx.AsyncClient() as client:
                    result = await client.get(f"{source_origin}{path}", params=request.query_params)
                return Response(
                    result.content,
                    status_code=result.status_code,
                    headers={
                        key: value for key, value in result.headers.items() if key == "content-type"
                    },
                )

            for path in ("/", *_CONSOLE_PAGES) if default else _CONSOLE_PAGES:
                app.add_api_route(path, source, methods=["GET", "HEAD"])
            app.add_api_route("/console/{path:path}", source, methods=["GET", "HEAD"])

        monkeypatch.setattr(web_server, "register_console_assets", register_source)
        return
    monkeypatch.setattr(
        web_server,
        "register_console_assets",
        lambda app, root, *, default: register_console_assets(app, CONSOLE_ROOT, default=default),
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
        "ark-pixel.woff2",
        "aureus.ico",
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
                _navigate(
                    browser,
                    "/legacy#inbox" if version == "original" else "/config?focus=qq",
                    location="/legacy" if version == "original" else "/config",
                )
                if version == "original":
                    _evaluate(
                        browser, "await wait(() => window.openQQConfig, '原入口'); openQQConfig();"
                    )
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
      folderRequests:0, layout:{
    page:rectangle(page), route:rectangle(document.querySelector('.console-route')),
    header:rectangle(page.querySelector('.page-head,.full-config-head-row')),
    toolbar:rectangle(page.querySelector('.page-head>.row,.config-toolbar')),
    sidebar:rectangle(page.querySelector('.cfg-sidebar,.config-sidebar')),
    detail:rectangle(page.querySelector('.cfg-detail-column,.qq-settings-detail-column')),
    groups:[...page.querySelectorAll('.cfg-qq-group,.qq-settings-group')].map(node=>rectangle(node)),
    footer:rectangle(footer)}};
""",
                )
                (evidence / f"{version}-{theme}-{width}.png").write_bytes(
                    base64.b64decode(browser.command("Page.captureScreenshot")["data"])
                )
                samples[version]["scrollEnd"] = _evaluate(
                    browser,
                    """
const details = document.querySelector('#cf-details,.qq-settings-fields');
details.scrollTop=details.scrollHeight;
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const groups=details.querySelectorAll('.cfg-qq-group,.qq-settings-group');
const last=groups[groups.length-1];
const footer = document.querySelector('#cf-qq-footer,.qq-settings-save');
const rectangle = node => {
  const {x,y,width,height}=node.getBoundingClientRect();return [x,y,width,height];
};
return {details:rectangle(details),last:rectangle(last),footer:rectangle(footer),
  scrollTop:details.scrollTop,scrollHeight:details.scrollHeight,clientHeight:details.clientHeight};
""",
                )
                assert (
                    samples[version]["scrollEnd"]["last"][1]
                    + samples[version]["scrollEnd"]["last"][3]
                    <= samples[version]["scrollEnd"]["footer"][1] + 1
                ), samples[version]["scrollEnd"]
                assert (
                    samples[version]["layout"]["groups"]
                    and len(samples[version]["layout"]["groups"]) == 6
                )
                (evidence / f"{version}-scroll-end-{theme}-{width}.png").write_bytes(
                    base64.b64decode(browser.command("Page.captureScreenshot")["data"])
                )
                _evaluate(
                    browser, "(await wait(() => button('心跳与回复'), '普通设置分区')).click();"
                )
                samples[version]["heartbeat"] = _evaluate(
                    browser,
                    """
await wait(()=>document.querySelector('input[aria-label="分条回复"]'),'普通设置字段');
const rectangle = node => {
  const {x,y,width,height}=node.getBoundingClientRect();return [x,y,width,height];
};
return {sidebar:rectangle(document.querySelector('.cfg-sidebar,.config-sidebar')),
  details:rectangle(document.querySelector('.cfg-details,.qq-settings-fields')),
  footerVisible:!!document.querySelector('#cf-qq-footer,.qq-settings-save')?.getClientRects().length};
""",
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


@pytest.mark.parametrize("width,height", [(375, 820), (1280, 800)])
def test_full_config_qq_workflow_preserves_save_and_challenge(
    tmp_path: Path,
    current_qq_console: None,
    width: int,
    height: int,
) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, width, height) as browser,
    ):
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => button('QQ 设置'), '登录后设置分区');")
        _navigate(browser, "/config?focus=qq", location="/config")
        _evaluate(
            browser,
            """
await wait(() => button('QQ 设置')?.getAttribute('aria-current') === 'true', '深链选中 QQ');
if (location.search !== '?focus=qq') throw Error('深链参数未保留');
""",
        )
        initial_tab = _evaluate(
            browser,
            """
return {selected:document.querySelector('.config-sections [aria-current=true]')?.innerText || null,
  tabs:[...document.querySelectorAll('.config-sections button')].map(button=>[
    button.innerText,button.getAttribute('aria-current')])};
""",
        )
        assert initial_tab["selected"] and initial_tab["selected"].startswith("QQ 设置"), (
            initial_tab
        )
        _evaluate(
            browser, "await wait(() => document.querySelector('.qq-settings-save'), 'QQ底栏');"
        )
        bounds = _evaluate(
            browser,
            """
const side=document.querySelector('.config-sidebar').getBoundingClientRect();
const body=document.querySelector('.qq-settings-detail-column').getBoundingClientRect();
const footer=document.querySelector('.qq-settings-save').getBoundingClientRect();
return {side:[side.x,side.y,side.width,side.height],body:[body.x,body.y,body.width,body.height],
  footer:[footer.x,footer.y,footer.width,footer.height],page:document.querySelector('.full-config-workarea').getBoundingClientRect().toJSON()};
""",
        )
        if width < 821:
            assert bounds["side"][2] == bounds["body"][2]
        else:
            assert bounds["side"][2] == 220
        assert bounds["footer"][1] >= bounds["body"][1]
        assert fixture.config_writes == []
        coverage = _evaluate(
            browser,
            """
const fields=document.querySelector('.qq-settings-fields');
fields.scrollTop=fields.scrollHeight;
await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
const rows=fields.querySelectorAll('.qq-setting-row');
const last=rows[rows.length-1];
const footer=document.querySelector('#cf-qq-footer,.qq-settings-save');
const rect=node=>{const {top,bottom}=node.getBoundingClientRect();return {top,bottom}};
return {last:rect(last),footer:rect(footer),clientHeight:fields.clientHeight,
  scrollHeight:fields.scrollHeight,scrollTop:fields.scrollTop};
""",
        )
        assert coverage["last"]["bottom"] <= coverage["footer"]["top"] + 1, coverage
        assert coverage["scrollHeight"] > coverage["clientHeight"], coverage
        activate_settings(browser, "心跳与回复")
        settings_value(browser, "分条回复", False)
        activate_settings(browser, "QQ 设置")
        assert browser.evaluate("document.querySelector('[aria-label=\"启用 QQ 通道\"]').disabled")
        settings_value(browser, "正文后补发表情", True)
        assert browser.evaluate("document.querySelector('[aria-label=\"正文后补发表情\"]').checked")
        activate_settings(browser, "保存")
        _evaluate(
            browser, "await wait(() => text('配置已保存') && text('未保存 0 项'), '跨分区保存');"
        )
        assert fixture.service is not None
        current = fixture.service.view_runtime()["config"]
        assert current["heartbeat"]["split_reply_enabled"] is False
        assert fixture.config_writes[-1][1]["changes"] == {
            "heartbeat": {"split_reply_enabled": False, "qq_emoji_followup_enabled": True},
        }
        assert current["qq"]["enabled"] is True
        assert current["heartbeat"]["qq_emoji_followup_enabled"] is True
        settings_value(browser, "正文后补发表情", False)
        browser.evaluate("window.confirm = () => true")
        activate_settings(browser, "放弃修改")
        _evaluate(browser, "await wait(() => text('未保存 0 项'), '撤销QQ草稿');")
        assert browser.evaluate("document.querySelector('[aria-label=\"正文后补发表情\"]').checked")
        activate_settings(browser, "打开配置文件夹")
        _evaluate(browser, "await wait(() => text('已打开配置文件夹。'), 'QQ页的全局工具');")
        assert fixture.folder_requests == 1
        settings_value(browser, "平台会话 QQ 头像", False)
        activate_settings(browser, "心跳与回复")
        assert browser.evaluate("!document.querySelector('.qq-settings-save')")
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 1
        settings_value(browser, "当前网页密码", GOOD)
        activate_settings(browser, "保存")
        _evaluate(
            browser, "await wait(() => text('配置已保存') && text('未保存 0 项'), '受保护草稿');"
        )
        assert fixture.config_writes[-1][1]["changes"] == {"web": {"qq_avatars_enabled": False}}
        assert fixture.service.view_runtime()["config"]["web"]["qq_avatars_enabled"] is False
        activate_settings(browser, "QQ 设置")
        toolbar_password = "document.querySelector('.config-toolbar input[type=password]')"
        assert browser.evaluate(f"{toolbar_password}?.value === ''")
        settings_value(browser, "平台会话 QQ 头像", True)
        settings_value(browser, "正文后补发表情", False)
        assert browser.evaluate("document.querySelectorAll('input[type=password]').length") == 1
        assert browser.evaluate(f"{toolbar_password} !== null")
        writes_before = len(fixture.config_writes)
        settings_value(browser, "当前网页密码", GOOD)
        activate_settings(browser, "保存")
        _evaluate(
            browser,
            "await wait(() => text('配置已保存') && text('未保存 0 项'), 'QQ分区保存混合草稿');",
        )
        assert len(fixture.config_writes) == writes_before + 1
        assert fixture.config_writes[-1][1]["changes"] == {
            "heartbeat": {"qq_emoji_followup_enabled": False},
            "web": {"qq_avatars_enabled": True},
        }
        readback = _evaluate(
            browser,
            """
const response = await fetch('/api/config', {cache: 'no-store'});
if (!response.ok) throw Error(`配置读回失败: ${response.status}`);
const {config,readonly,password_sections} = await response.json();
return {avatar:config.web.qq_avatars_enabled,followup:config.heartbeat.qq_emoji_followup_enabled,
  qqEnabled:config.qq.enabled,qqReadonly:readonly.includes('qq.enabled'),password_sections};
""",
        )
        assert readback == {
            "avatar": True,
            "followup": False,
            "qqEnabled": True,
            "qqReadonly": True,
            "password_sections": ["safety", "web"],
        }
        assert browser.evaluate(f"{toolbar_password}?.value === ''")
        settings_value(browser, "本人的 QQ 号", "123456")
        activate_settings(browser, "生成验证码")
        command = _evaluate(
            browser,
            "return await wait(() => document.querySelector("
            "'.qq-settings-link input[readonly]')?.value, '生成挑战');",
        )
        assert isinstance(command, str) and command.startswith("/aureus-link ")
        assert fixture.links is not None
        assert fixture.links.receive("123456", command, is_direct=True)
        activate_settings(browser, "确认已发送")
        _evaluate(browser, "await wait(() => text('已绑定 QQ 账号 123456'), '挑战确认');")
        assert browser.evaluate("!document.querySelector('.qq-settings-save').hidden")


def test_config_read_error_remains_visible_without_data(
    tmp_path: Path,
    current_qq_console: None,
) -> None:
    with (
        app_fixture(tmp_path) as (origin, _, _),
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch=window.fetch.bind(window);
window.fetch=(input,init)=>{
  const url=typeof input==='string'?input:input.url;
  if(new URL(url,location.href).pathname==='/api/config')
    return Promise.resolve(new Response(JSON.stringify({detail:'合成配置读取失败。'}),
      {status:500,headers:{'content-type':'application/json'}}));
  return nativeFetch(input,init);
};
""",
        )
        _navigate(browser, "/config")
        _form(browser, GOOD)
        _evaluate(browser, "await wait(() => heading('设置'), '配置设置');")
        _evaluate(
            browser,
            "await wait(() => [...document.querySelectorAll('[role=alert]')].some(node => "
            "node.innerText.includes('合成配置读取失败。')), '读取错误可见');",
        )
        assert browser.evaluate("document.querySelector('.config-feedback') !== null")
        assert browser.evaluate("document.querySelector('.full-config-head-row') !== null")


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
