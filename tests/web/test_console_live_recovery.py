"""Cross-client reconciliation on an isolated console build with synthetic sessions."""

from pathlib import Path

import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.web import server
from aureus.web.console_assets import register_console_assets
from aureus.web.theme_packs import ThemePackService
from tests.web.test_console_browser import (
    _console_browser,
    _evaluate,
    _form,
    _login_to,
    _navigate,
    _wait_head,
)
from tests.web.test_console_models_candidate import production_console as production_console
from tests.web.test_console_prompts import FIELDS, _service
from tests.web.test_inbox_candidate_browser import GROUP, activate, app_fixture
from tests.web.test_models_api import saved_config
from tests.web.test_theme_pack_service import _files, _zip
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


@pytest.fixture(autouse=True)
def candidate(monkeypatch: pytest.MonkeyPatch, production_console: Path) -> None:
    monkeypatch.setattr(
        server,
        "register_console_assets",
        lambda app, _: register_console_assets(app, production_console),
    )


def test_open_prompt_draft_tracks_focus_fallback_and_restoration(tmp_path: Path) -> None:
    with (
        _service(tmp_path) as (origin, rig, counts),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        config = saved_config(rig)
        config["organs"]["fast_model"] = {"models": ["first"]}
        config["organs"]["focus"] = {"models": ["second"]}
        assert rig.client.put("/api/models", json={"config": config}).is_success
        _login_to(browser, "/prompts")
        _evaluate(
            browser,
            FIELDS
            + """
await wait(ready, 'prompt catalog');
await pick('REPLY_INSTRUCTION', '发言要求');
await wait(() => editor() && !editor().readOnly, 'editable prompt');
if (text('无变量')) throw Error('Unexpected empty variable hint');
change(editor(), '尚未提交的提示词');
await wait(() => editor().value === '尚未提交的提示词', 'draft');
""",
        )
        # The focus scene uses literal instructions, so its effective route appears in
        # prompt previews while the editable catalog only exposes the available groups.
        for models, expected in [([], "fast_model"), (["second"], "focus")]:
            before = counts.catalog
            config["organs"]["focus"]["models"] = models
            assert rig.client.put("/api/models", json={"config": config}).is_success
            _evaluate(
                browser,
                FIELDS
                + f"""
await wait(() => performance.getEntriesByType('resource').filter(entry =>
  entry.name.endsWith('/api/prompts')).length > {before}, 'catalog response');
await sleep(50);
if (editor().value !== '尚未提交的提示词') throw Error('draft replaced');
""",
            )

            assert counts.catalog > before
            for organ in ("focus", "fast_model"):
                preview = rig.client.get(f"/api/organs/{organ}/prompt-preview").json()
                assert any(item["id"] == "working_memory_focus" for item in preview["scenes"]) == (
                    organ == expected
                )


def test_qzone_visibility_and_scoped_typing_after_missing_events(tmp_path: Path) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        _login_to(browser, "/inbox")
        _wait_head(browser, "平台桌面")
        _evaluate(
            browser,
            """
const original = window.fetch.bind(window);
const schedule = window.setInterval.bind(window);
window.setInterval = (fn, ms, ...args) => schedule(fn, ms === 10000 ? 150 : ms, ...args);
window.sample = {connected:false, enabled:true, feeds:[], actions:[]};
window.samples = 0;
window.fetch = async (path, options) => {
  if (path === '/api/qzone/status') {
    window.samples++;
    return window.failure ? Response.json({detail:'合成故障'}, {status:500}) :
      Response.json(window.sample);
  }
  if (path.startsWith('/api/inbox/typing?')) {
    if (window.delay) await new Promise(resolve => window.release = resolve);
    return Response.json({typing:!!window.typing});
  }
  return original(path, options);
};
""",
        )
        activate(browser, "QQ 空间")
        _evaluate(
            browser,
            """
await wait(() => text('等待 QQ 连接'), 'disconnected');
window.sample.connected = true;
await wait(() => text('已连接'), 'connected');
window.failure = true;
await wait(() => text('合成故障') && !text('已连接'), 'read failure');
window.failure = false;
Object.defineProperty(document, 'visibilityState', {value:'hidden', configurable:true});
document.dispatchEvent(new Event('visibilitychange'));
const previous = window.samples;
await sleep(500);
if (window.samples !== previous) throw Error('hidden sampling');
delete document.visibilityState;
document.dispatchEvent(new Event('visibilitychange'));
await wait(() => text('已连接') && !text('合成故障'), 'visible');
window.sample.actions = [{detail:'合成空间回执',recorded_at:'2026-12-01T10:05:00Z'}];
""",
        )
        fixture.live.publish(LiveEvent("timeline", {"event_type": "qzone_action"}))
        _evaluate(browser, "await wait(() => text('合成空间回执'), 'action');")
        activate(browser, "QQ")
        _evaluate(browser, "await wait(() => text('待机中'), 'thread'); window.typing=true;")
        fixture.live.publish(LiveEvent("resync"))
        _evaluate(browser, "await wait(() => text('正在输入…'), 'missed start');")
        fixture.live.publish(LiveEvent("round", {"active": True, "conversation": GROUP}))
        _evaluate(browser, "window.typing=false;")
        fixture.live.publish(LiveEvent("resync"))
        _evaluate(browser, "await wait(() => !text('正在输入…'), 'missed end'); window.delay=true;")
        fixture.live.publish(LiveEvent("resync"))
        _evaluate(browser, "await wait(() => window.release, 'pending sample');")
        fixture.live.publish(LiveEvent("round", {"active": True, "conversation": GROUP}))
        _evaluate(
            browser,
            """
await wait(() => text('正在输入…'), 'new live event');
window.release();
await sleep(350);
if (!text('正在输入…')) throw Error('late sample replaced live event');
""",
        )


def test_reconnect_restores_actual_styles_icons_and_web_pronoun(tmp_path: Path) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        _console_browser(tmp_path / "browser", origin, 1200, 800) as browser,
    ):
        assert fixture.service is not None
        files = _files("demo", entry_css=["tokens.css"], icons={"home": {"src": "icons/home.svg"}})
        files["tokens.css"] = b":root { --live-sample: ready; }"
        files["icons/home.svg"] = (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            b'<path d="M0 0h8v8H0z"/></svg>'
        )
        ThemePackService(fixture.service.paths.themes_dir).install(_zip(files))
        _navigate(browser, "/chat")
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('form input[name=password]'), 'login');
window.WebSocket = class extends WebSocket {
  constructor(url) { super(url); window.connection = this; }
};
window.pronoun = '他';
const original = window.fetch.bind(window);
window.fetch = async (path, options) => {
  if (path === '/api/chat/typing') return Response.json({typing:!window.silent});
  if (path === '/api/status' && window.holdReconnect) {
    await new Promise(resolve => window.resumeReconnect = resolve);
  }
  const result = await original(path, options);
  if (path !== '/api/status' || !result.ok) return result;
  return Response.json({...await result.json(), bot_pronoun:window.pronoun});
};
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => text('他正在输入…'), 'Web activity');
window.holdReconnect = true;
window.connection.close();
await wait(() => window.connection.readyState === WebSocket.CLOSED, 'disconnected');
await wait(() => window.resumeReconnect, 'reconnect probe');
await wait(() => document.querySelector('[data-notice-category=connection]'), 'connection warning');
if (document.querySelectorAll('[data-notice-category=connection]').length !== 1)
  throw Error('duplicate connection warning');
window.pronoun = '她';
""",
        )
        fixture.service.activate_theme_pack("demo")
        _evaluate(
            browser,
            """
window.holdReconnect = false;
window.resumeReconnect();
await wait(() => text('她正在输入…'), 'reconnected pronoun');
await wait(() => !document.querySelector('[data-notice-category=connection]'), 'warning cleared');
await wait(() => getComputedStyle(document.documentElement).getPropertyValue('--live-sample')
  .trim() === 'ready', 'stylesheet');
await wait(() => document.querySelector('img[src*="/themes/demo/icons/home.svg"]')?.naturalWidth,
  'navigation icon');
window.pronoun = '它';
""",
        )
        fixture.live.publish(LiveEvent("console", {"section": "persona"}))
        _evaluate(browser, "await wait(() => text('它正在输入…'), 'connected pronoun');")
        fixture.live.publish(LiveEvent("round", {"active": True, "web": True}))
        _evaluate(browser, "window.silent=true; window.established=window.connection;")
        fixture.live.publish(LiveEvent("resync"))
        _evaluate(browser, "await wait(() => !text('正在输入…'), 'missed Web end');")
        fixture.live.publish(LiveEvent("round", {"active": False, "web": True}))
        _evaluate(browser, "window.silent=false;")
        fixture.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            """
await wait(() => text('它正在输入…'), 'missed Web start');
if (window.established !== window.connection) throw Error('unexpected reconnect');
""",
        )
