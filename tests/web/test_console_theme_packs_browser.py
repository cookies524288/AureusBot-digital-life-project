"""用独立生产包和合成数据验证材质包的浏览器入口。"""

from pathlib import Path

import pytest

from aureus.web import server
from aureus.web.console_assets import register_console_assets
from aureus.web.theme_packs import ThemePackService
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_console_models_candidate import production_console as production_console
from tests.web.test_inbox_candidate_browser import app_fixture
from tests.web.test_settings_api import GOOD
from tests.web.test_theme_pack_service import _files, _zip

pytestmark = pytest.mark.browser

_THEME_PACK_SELECT = """
const themePackSelect = () => [...document.querySelectorAll('.cfg-appearance select')].find(
  field => [...field.labels].some(label => label.textContent.trim() === '控制台材质包'));
"""


def test_theme_pack_first_paint_and_management(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, production_console: Path
) -> None:
    monkeypatch.setattr(
        server,
        "register_console_assets",
        lambda app, _: register_console_assets(app, production_console),
    )
    with app_fixture(tmp_path) as (origin, fixture, _):
        assert fixture.service is not None
        config = fixture.service
        packs = ThemePackService(config.paths.themes_dir)
        files = _files("demo", entry_css=["tokens.css"], motion_presets={"route-enter": "instant"})
        files["tokens.css"] = (
            b":root { --mat-card-bg: #abc123; } "
            b"@keyframes demo-spin { to { rotate: 360deg; } } "
            b".console-auth-card { animation: demo-spin 1s linear infinite !important; }"
        )
        packs.install(_zip(files))
        config.activate_theme_pack("demo")
        upload = tmp_path / "candidate.zip"
        upload.write_bytes(
            _zip(
                _files("candidate", name="陶瓷材质", entry_css=["tokens.css"])
                | {
                    "tokens.css": b":root { --mat-card-bg: #dabc34; }",
                }
            )
        )
        with _console_browser(tmp_path / "chrome", origin, 375, 844) as browser:
            browser.command(
                "Emulation.setEmulatedMedia",
                features=[
                    {
                        "name": "prefers-reduced-motion",
                        "value": "reduce",
                    }
                ],
            )
            _navigate(browser, "/config", location="/auth")
            assert _evaluate(
                browser,
                """
const auth = await wait(() => document.querySelector('.console-auth-card'), '登录首屏');
return [getComputedStyle(auth).backgroundColor, getComputedStyle(auth).animationName,
  document.documentElement.dataset.motionRouteEnter];
""",
            ) == ["rgb(171, 193, 35)", "none", "instant"]
            _form(browser, GOOD)
            assert (
                _evaluate(
                    browser,
                    _THEME_PACK_SELECT
                    + """
await wait(() => themePackSelect()?.value === 'demo', '当前包');
const gallery = document.querySelector('.ui-gallery-group');
return getComputedStyle(gallery).backgroundColor;
""",
                )
                == "rgb(171, 193, 35)"
            )
            _evaluate(
                browser,
                """
const theme = document.querySelector('.config-toolbar [aria-label="深色主题"]');
const links = () => document.querySelector('link[data-theme-pack-stylesheet]');
theme.click(); await wait(() => text('已使用默认材质') && !links(), '深色回退');
theme.click(); await wait(() => links()?.media === 'all', '浅色恢复');
""",
            )
            document = browser.command("DOM.getDocument")["root"]
            picker = browser.command(
                "DOM.querySelector",
                nodeId=document["nodeId"],
                selector=".cfg-theme-upload input[type=file]",
            )
            browser.command("DOM.setFileInputFiles", nodeId=picker["nodeId"], files=[str(upload)])
            _evaluate(
                browser,
                _THEME_PACK_SELECT
                + """
(await wait(() => button('安装材质包'), '安装按钮可操作')).click();
const select = await wait(() => {
  const field = themePackSelect();
  return field && !field.disabled &&
    [...field.options].some(option => option.value === 'candidate') && field;
}, '安装成功');
select.value = 'candidate'; select.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => getComputedStyle(document.querySelector('.ui-gallery-group')).backgroundColor
  === 'rgb(218, 188, 52)', '激活与画廊同步');
(await wait(() => document.querySelector('[aria-label="删除材质包 陶瓷材质"]:enabled'),
  '激活回读完成')).click();
const confirm = await wait(() => button('确认删除'), '确认删除');
confirm.click();
await wait(() => themePackSelect()?.value === 'builtin-warm-paper', '删除启用包恢复默认');
""",
            )
