"""Additional console audit states reached through the synthetic browser fixtures."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.audit_pages import configure_browser
from tests.web.browser_harness import Browser
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_gallery_browser import _exercise, _find, _plugin, _press
from tests.web.test_console_models_candidate import CONTROLS, models_service
from tests.web.test_console_organs_candidate import JS, MODELS
from tests.web.test_console_organs_candidate import _service as organs_service
from tests.web.test_inbox_candidate_browser import (
    app_fixture,
    open_settings,
    select_settings_group,
    settings_value,
)

Capture = Callable[[Browser, str], None]


@dataclass(frozen=True)
class _Audit:
    width: int
    height: int
    scale: float
    dark: bool
    capture: Capture

    @contextmanager
    def browser(self, root: Path, origin: str, session: str) -> Iterator[Browser]:
        with _console_browser(root / "profile", origin, self.width, self.height) as browser:
            configure_browser(browser, self.width, self.height, self.scale, self.dark)
            browser.command("Network.setCookie", url=origin, name=SESSION_COOKIE, value=session)
            yield browser

    def shot(self, browser: Browser, name: str) -> None:
        self.capture(browser, "deep-" + name)


def _models(audit: _Audit, root: Path) -> None:
    with (
        pytest.MonkeyPatch.context() as patch,
        models_service(root, None, patch) as (origin, rig, trace),
        audit.browser(root, origin, rig.sessions.create()) as browser,
    ):
        rig.paths.models_config_file.write_text(
            '[[providers]]\nname="North"\nprotocol="openai"\n'
            'base_url="https://fixture.invalid/v1"\n'
            + "".join(
                f'[[models]]\nname="Model-{index:02d}"\nprovider="North"\n'
                f'identifier="fixture-{index:02d}-{"ab" * 32}"\n'
                for index in range(24)
            ),
            encoding="utf-8",
        )
        trace.read_status = 500
        _navigate(browser, "/models")
        _evaluate(browser, "await wait(() => button('重新读取模型配置'), 'model read failure');")
        audit.shot(browser, "models-failure")
        trace.read_status = 200
        _evaluate(
            browser,
            CONTROLS
            + """
await press('重新读取模型配置');
await wait(() => action('编辑') && text('Model-23'), 'populated model table');
""",
        )
        audit.shot(browser, "models-long")
        _evaluate(
            browser,
            CONTROLS
            + """
const search = document.querySelector('input[type=search]');
change(search, 'no-matching-model');
await wait(() => text('没有匹配的模型。'), 'empty search');
""",
        )
        audit.shot(browser, "models-empty")
        _evaluate(
            browser,
            CONTROLS
            + """
change(document.querySelector('input[type=search]'), '');
await invoke('编辑');
await wait(modelPicker, 'model editor');
""",
        )
        audit.shot(browser, "models-editor")
        _evaluate(
            browser,
            CONTROLS
            + """
await pressAria('选择厂商模型');
await wait(() => dialog().querySelector('[aria-label="可用模型"] [role=option]'), 'catalog');
""",
        )
        audit.shot(browser, "models-picker")
        _press(browser, "Escape", 27)
        _evaluate(
            browser,
            CONTROLS
            + """
await press('高级');
const fieldInput = await wait(() => field('强制流式输出'), 'advanced options');
fieldInput.scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "models-advanced")
        _evaluate(
            browser,
            CONTROLS
            + """
await pressAria('编辑额外参数');
await press('JSON 编辑');
const json = await wait(() => dialog().querySelector('textarea'), 'JSON');
change(json, '{"nested":{"items":["long-value",true,null]},"temperature":0.25}');
await wait(() => dialog().querySelector('pre')?.innerText.includes('long-value'), 'preview');
""",
        )
        audit.shot(browser, "models-json")
        _evaluate(
            browser,
            CONTROLS
            + """
await press('可视化编辑');
await wait(() => dialog().querySelector('[aria-label="数组参数"]'), 'nested parameter list');
""",
        )
        audit.shot(browser, "models-nested")
        assert not trace.writes


def _organs(audit: _Audit, root: Path) -> None:
    with (
        organs_service(root, None) as (origin, rig, requests),
        audit.browser(root, origin, rig.sessions.create()) as browser,
    ):
        rig.paths.models_config_file.write_text(
            MODELS.split("[organs.replyer]")[0]
            + "".join(
                f'[[models]]\nname="{name}"\nidentifier="{name}"\nprovider="fixture-provider"\n'
                for name in ("second", "third")
            )
            + '[organs.planner]\nmodels = ["chat-fixture", "second", "third"]\n',
            encoding="utf-8",
        )
        _navigate(browser, "/organs")
        _evaluate(
            browser,
            JS
            + """
await wait(() => card('planner') && document.querySelector('.ui-flow-wires path[marker-end]'),
  'organ graph');
""",
        )
        audit.shot(browser, "organs-graph")
        _evaluate(
            browser,
            JS
            + """
await openOrgan('planner');
await wait(() => currentBindings().length === 3 &&
  drawer().querySelector('[aria-label="温度滑块"]'), 'planner settings');
""",
        )
        audit.shot(browser, "organs-planner")
        _evaluate(browser, JS + """drawer().querySelector('[data-order="grip"]').focus();""")
        _press(browser, " ", 32)
        _press(browser, "End", 35)
        _evaluate(
            browser,
            JS + "await wait(() => drawer()?.querySelector('[data-insert]'), 'move preview');",
        )
        audit.shot(browser, "organs-sort")
        _press(browser, "Escape", 27)
        _evaluate(
            browser,
            JS
            + """
await clickDrawer('工具列表');
await wait(() => document.querySelector('dialog[open] [aria-label="通用会话工具"]'), 'tools');
""",
        )
        audit.shot(browser, "organs-tools")
        _evaluate(
            browser,
            JS
            + """
document.querySelector('dialog[open] [aria-label="关闭详情"]').click();
await wait(() => !document.querySelector('dialog[open] [aria-label="关闭详情"]'), 'return');
await clickDrawer('关闭编辑');
await wait(() => !drawer(), 'close planner');
await openOrgan('text_embedding');
await wait(() => drawer()?.querySelector('[aria-label="索引项目"] li'), 'embedding indexes');
""",
        )
        audit.shot(browser, "organs-embedding")
        assert not requests.writes


def _gallery(audit: _Audit, root: Path) -> None:
    with (
        app_fixture(root) as (origin, fixture, sessions),
        audit.browser(root, origin, sessions.create()) as browser,
    ):
        _navigate(browser, "/config")
        _exercise(browser, "await wait(() => action('查找示例'), 'gallery');")
        _find(browser, "StageRow")
        _exercise(
            browser,
            """
const details = await wait(() => preview.querySelector('.ui-stage-row[data-tone=error]'),
  'failure stage');
details.querySelector('summary').click();
await wait(() => details.open, 'expanded failure');
details.scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "gallery-expanded")
        _find(browser, "ResourcePage")
        _exercise(
            browser,
            """
(await wait(() => preview.querySelector('button[aria-label=月度归档]'), 'template')).click();
const resource = await wait(() => [...preview.querySelectorAll('.ui-facts dd')]
  .find(node => node.innerText.includes('archive_2026_december')), 'long identifier');
resource.scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "gallery-resource")
        _find(browser, "ConversationPage")
        _exercise(
            browser,
            "(await wait(() => preview.querySelector('.ui-composer textarea'), 'draft')).focus();",
        )
        browser.command("Input.insertText", text="合成草稿保留在本地。" * 24)
        _exercise(
            browser,
            """
[...preview.querySelectorAll('label')].find(l => l.innerText.includes('模拟断线')).click();
await wait(() => preview.querySelector('.ui-composer button[type=submit]').disabled, 'offline');
preview.querySelector('.ui-composer textarea').scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "gallery-offline")
        _find(browser, "AppShell")
        _exercise(
            browser,
            """
action('预览导航与窗口', preview).click();
await wait(() => document.querySelector('dialog[open]'), 'shell preview');
""",
        )
        audit.shot(browser, "gallery-shell")
        assert not fixture.config_writes


def _plugins(audit: _Audit, root: Path) -> None:
    with (
        app_fixture(root) as (origin, _, sessions),
        audit.browser(root, origin, sessions.create()) as browser,
    ):
        _navigate(browser, "/config")
        _exercise(browser, "await wait(() => action('查找示例'), 'gallery');")
        _find(browser, "incremental_updates")
        _plugin(
            browser,
            """
const command = await wait(() => local('继续阅读'), 'plugin commands');
command.scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "plugin-commands")
        _plugin(
            browser,
            """
local('继续阅读').click();
await expectPage('阅读清单');
local('查看同步状态').scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "plugin-library")
        _plugin(browser, "local('查看同步状态').click(); await expectPage('同步状态');")
        for state, role in (("pending", "status"), ("failed", "alert")):
            _plugin(
                browser,
                f"""
select(dropdown('模拟读取结果'), '{state}');
const message = await wait(() => sample.querySelector('.ui-facts dd [role={role}]'), '{state}');
message.scrollIntoView({{block:'center', behavior:'instant'}});
""",
            )
            audit.shot(browser, "plugin-" + state)
        _plugin(
            browser,
            """
local('重试').click();
await wait(() => sample.querySelector('.ui-facts dd').innerText === '开启', 'recovery');
sample.querySelector('.ui-facts dd').scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "plugin-recovered")


def _settings(audit: _Audit, root: Path) -> None:
    with (
        app_fixture(root) as (origin, fixture, sessions),
        audit.browser(root, origin, sessions.create()) as browser,
    ):
        _navigate(browser, "/config")
        point = cast(
            dict[str, float],
            _evaluate(
                browser,
                """
const trigger = await wait(() => button('连接说明'), 'help');
trigger.scrollIntoView({block:'center', behavior:'instant'});
await document.fonts.ready;
await new Promise(requestAnimationFrame);
const {x, y, width, height} = trigger.getBoundingClientRect();
return {x:x+width/2, y:y+height/2};
""",
            ),
        )
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", **point)
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('[role=tooltip]:popover-open'), 'hover help');
""",
        )
        audit.shot(browser, "settings-tooltip")
        browser.command("Input.dispatchMouseEvent", type="mouseMoved", x=audit.width - 1, y=0)
        _evaluate(browser, "document.querySelector('#cf-search').focus();")
        browser.command("Input.insertText", text="补图 匹配阈值")
        _evaluate(browser, "await wait(() => document.querySelector('[data-result]'), 'search');")
        audit.shot(browser, "settings-search")
        _press(browser, "Enter", 13)
        _evaluate(
            browser,
            """
await wait(() => document.activeElement.id ===
  'config-setting-heartbeat.qq_emoji_followup_threshold', 'advanced setting');
""",
        )
        audit.shot(browser, "settings-target")
        assert not fixture.config_writes


def _inbox(audit: _Audit, root: Path) -> None:
    with (
        app_fixture(root) as (origin, fixture, sessions),
        audit.browser(root, origin, sessions.create()) as browser,
    ):
        fixture.screenshot_layout = True
        _navigate(browser, "/inbox")
        _evaluate(
            browser,
            """
(await wait(() => document.querySelector('[aria-label="进入 QQ 会话"]'), 'QQ tile')).click();
await wait(() => text('群聊合成正文') && document.querySelector('.ui-thread-activity'), 'thread');
""",
        )
        audit.shot(browser, "inbox-thread")
        _navigate(browser, "/inbox")
        open_settings(browser, audit.width)
        _evaluate(browser, "await wait(() => text('连接与账号'), 'QQ settings');")
        audit.shot(browser, "inbox-settings")
        select_settings_group(browser, "QQ 原生动作")
        settings_value(browser, "随机贴表情白名单", "01")
        _evaluate(
            browser,
            """
(await wait(() => document.querySelector('input[aria-invalid=true]'), 'invalid field'))
  .scrollIntoView({block:'center', behavior:'instant'});
""",
        )
        audit.shot(browser, "inbox-invalid")
        select_settings_group(browser, "会话范围")
        _evaluate(
            browser,
            """
await wait(() => document.querySelector('.config-feedback [role=alert] button'), 'error link');
""",
        )
        audit.shot(browser, "inbox-recovery")
        assert not fixture.config_writes


def run_scenarios(
    root: Path, width: int, height: int, scale: float, dark: bool, capture: Capture
) -> None:
    """Run independent journeys even if an earlier fixture or interaction fails."""
    audit = _Audit(width, height, scale, dark, capture)
    failures: list[Exception] = []
    for group in (_models, _organs, _gallery, _plugins, _settings, _inbox):
        folder = root / group.__name__
        folder.mkdir(parents=True)
        try:
            group(audit, folder)
        except Exception as exc:
            failures.append(ExceptionGroup(group.__name__, [exc]))
    if failures:
        raise ExceptionGroup("Deep console scenarios", failures)
