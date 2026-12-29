"""Exercise automatic and manual windows on the built console with a synthetic service."""

from pathlib import Path

import pytest

from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_models_candidate import CONTROLS, models_service
from tests.web.test_console_models_candidate import production_console as production_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser


def test_planner_window_and_target_roundtrip(
    tmp_path: Path, production_console: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        models_service(tmp_path, None, monkeypatch, console=production_console) as (
            origin,
            rig,
            trace,
        ),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        rig.paths.models_config_file.write_text(
            """[[providers]]
name = "primary"
protocol = "openai"
[[providers]]
name = "other"
protocol = "openai_responses"
[[models]]
name = "fixture"
provider = "primary"
identifier = "gpt-4o"
max_tokens = 2000
[organs.planner]
models = ["fixture"]
""",
            encoding="utf-8",
        )
        _navigate(browser, "/models", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            CONTROLS
            + """
await selectProvider('primary');
await invoke('编辑');
const windowInput = () => field('上下文总窗口');
const expandWindow = () => press('高级');
const detected = () => dialog()?.textContent.includes('128000 Token');
await expandWindow();
await wait(() => detected() && windowInput()?.value === '', 'automatic window');
await wait(() => windowInput().checkVisibility() && text('128000 Token'), 'advanced window');
change(field('模型标识符'), 'other-id');
await wait(() => !detected(), 'old model estimate removed');
change(field('模型标识符'), 'gpt-4o');
await wait(detected, 'same model estimate');
change(field('模型厂商'), 'other');
await wait(() => !detected(), 'old provider estimate removed');
change(field('模型厂商'), 'primary');
await wait(detected, 'same provider estimate');
change(windowInput(), '0');
check(!windowInput().checkValidity(), 'invalid window');
change(windowInput(), '48000');
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), 'manual window saved');
await invoke('编辑');
await expandWindow();
await wait(() => windowInput()?.value === '48000', 'manual window restored');
change(windowInput(), '');
await press('保存模型');
await wait(() => !dialog() && text('模型已保存。'), 'window cleared');
""",
        )
        [saved] = rig.service.read_models()[1].models
        assert saved.context_window_tokens is None and saved.max_tokens == 2000
        assert trace.writes == 2 and not trace.probes
        _navigate(browser, "/config?focus=heartbeat.planner_context_max_tokens", location="/config")
        _evaluate(
            browser,
            CONTROLS
            + """
const input = () => document.getElementById('config-setting-heartbeat.planner_context_max_tokens');
const row = () => input()?.closest('.ui-setting-row');
const pending = () => [...row().querySelectorAll('details')].find(item =>
    item.querySelector('summary')?.textContent === '待重启，查看差异');
await wait(() => input()?.value === '0' && !input().closest('[inert]') &&
    row().textContent.includes('126000 Token') && row().innerText.includes('自动') && !pending(),
    'applied target');
change(input(), '22000');
await wait(() => input().value === '22000' && pending()?.textContent.includes('当前运行值为 0') &&
    pending().textContent.includes('已保存值为 22000') &&
    row().querySelector('button[aria-label^=恢复]:enabled'), 'target saved');
check(row().textContent.includes('126000 Token'), 'applied target unchanged before restart');
row().querySelector('button[aria-label^=恢复]').click();
await press('确认恢复');
await wait(() => input().value === '0' && row().innerText.includes('自动') &&
    row().textContent.includes('126000 Token') && !pending(), 'target reset');
""",
        )
        assert rig.service.read_runtime()[1].heartbeat.planner_context_max_tokens == 0
