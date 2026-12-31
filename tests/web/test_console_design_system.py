"""在合成图谱上检查节点、连线与正文的字体同步。"""

import json
from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from aureus.web.theme_packs import ThemePackService
from tests.web.settings_console_target import settings_bundle as settings_bundle
from tests.web.settings_console_target import settings_console
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_gallery_browser import _close_gallery, _open_gallery
from tests.web.test_console_memory_graph_candidate import CATEGORIES, _grant, _graph_service
from tests.web.test_inbox_candidate_browser import app_fixture, settings_value
from tests.web.test_server import GOOD
from tests.web.test_theme_pack_service import _files, _zip

pytestmark = pytest.mark.browser

_TEMPLATES = """
const page = () => document.querySelector('[aria-label="页面模板"]')?.parentElement;
const visible = element => !!element?.getClientRects().length;
const check = (result, message) => { if (!result) throw Error(message) };
const icon = node => getComputedStyle(node.querySelector('.ui-icon')).maskImage;
const sample = title => [...page().querySelectorAll('button')]
  .find(node => (node.ariaLabel || node.innerText.trim()) === title && visible(node));
const select = async (name, title) => {
  sample(name).click();
  const region = (await wait(() => heading(title), title)).closest('.ui-template');
  const bounds = region.getBoundingClientRect();
  check(bounds.x >= 0 && bounds.right <= innerWidth + 1, title + ' 版心越界');
  check(region.scrollWidth <= region.clientWidth + 1, title + ' 内容溢出');
  check(!region.querySelector('.ui-page-frame'), title + ' 重复嵌套版心');
  return region;
};
"""


@pytest.mark.parametrize("width", [375, 1600])
def test_template_gallery_and_workbench_parity(tmp_path: Path, width: int) -> None:
    with (
        app_fixture(tmp_path) as (origin, fixture, _),
        httpx.Client(base_url=origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, width, 844) as browser,
    ):
        assert fixture.service is not None
        files = _files(
            "templates",
            modes=["light", "dark"],
            entry_css=["tokens.css"],
            icons={"folder": {"src": "icons/folder.svg"}},
        )
        files["tokens.css"] = b":root { --mat-card-bg: #cfdcec; }"
        files["icons/folder.svg"] = (
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            b'<path d="M0 0h8v8H0z"/></svg>'
        )
        ThemePackService(fixture.service.paths.themes_dir).install(_zip(files))
        fixture.service.activate_theme_pack("templates")
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )

        def exercise(script: str) -> None:
            _evaluate(browser, _TEMPLATES + script)

        def press(key: str, code: int) -> None:
            for event in ("keyDown", "keyUp"):
                browser.command(
                    "Input.dispatchKeyEvent",
                    type=event,
                    key=key,
                    code=key,
                    windowsVirtualKeyCode=code,
                    **({"text": "\r"} if event == "keyDown" and key == "Enter" else {}),
                )

        _navigate(browser, "/config")
        lazy_pages = """
const exampleFiles = () => performance.getEntriesByType('resource').filter(entry =>
  /^(?:TemplateExamples|FlowBoard|flow-board)[.-]/
    .test(new URL(entry.name).pathname.split('/').pop()));
"""
        colors = []
        for mode, size, pad, face in [
            ("light", "compact", 12, "pixel"),
            ("dark", "spacious", 20, "system"),
        ]:
            exercise(f"""
const mode = '{mode}';
const theme = await wait(() => document.querySelector(
  '.console-route:not([inert]) .config-toolbar [aria-label=深色主题]:enabled'), '主题切换');
if ((document.documentElement.dataset.theme || 'light') !== mode) {{
  theme.click();
  await wait(() => document.documentElement.dataset.theme === mode, mode);
}}
""")
            settings_value(browser, "界面字体", face)
            settings_value(browser, "排版密度", size)
            reference = _evaluate(
                browser,
                _TEMPLATES
                + f"const size = '{size}', face = '{face}', pad = {pad};"
                + """
await wait(() => document.documentElement.dataset.density === size &&
  document.documentElement.dataset.font === face, '字体与密度生效');
const workbench = document.querySelector('.full-config-settings');
const details = workbench.querySelector('#cf-details');
const open = workbench.querySelector('[aria-label=打开配置文件夹]');
check(visible(open) && visible(details), '设置工作台应可见');
await wait(() => icon(open).includes('icons/folder.svg'), '工作台图标');
const background = getComputedStyle(details.closest('.cfg-detail-card')).backgroundColor;
const padding = parseFloat(getComputedStyle(details).paddingLeft);
const font = getComputedStyle(open).fontFamily;
check(background === 'rgb(207, 220, 236)' && padding === pad, '设置卡片材质与密度');
check(font.includes('Ark Pixel') === (face === 'pixel'), '设置按钮字体 ' + font);
return {background, padding, font, icon: icon(open)};
""",
            )
            _open_gallery(browser)
            if not colors:
                exercise(
                    lazy_pages
                    + """
check(!exampleFiles().length, '设置提前加载页面示例或关系图');
button('页面').click();
await wait(() => visible(page()), '页面模板');
check(!text('正在加载页面示例…'), '加载完成后仍显示等待状态');
sample('目录与编辑').click();
const board = await wait(() => page().querySelector('[aria-label="示例关系"]'), '示例关系');
await wait(() => visible(board) && board.querySelector('path[marker-end]'), '目录与编辑示例');
check(exampleFiles().length, '未按需加载页面示例');
"""
                )
            else:
                exercise("button('页面').click(); await wait(() => visible(page()), '页面模板');")
            color = _evaluate(
                browser,
                _TEMPLATES
                + f"const reference = {json.dumps(reference)};"
                + """
const example = await select('看板', '阅读统计');
const card = example.querySelector('.ui-grid > [data-surface-frame=card] > .ui-card');
check(visible(card), '预览看板卡片应可见');
const style = getComputedStyle(card);
check(style.backgroundColor === reference.background, '共享材质 ' + style.backgroundColor);
check(parseFloat(style.paddingLeft) === reference.padding, '卡片密度 ' + style.paddingLeft);
const color = getComputedStyle(example).color;
await select('资料', '文档目录');
const info = sample('目录信息');
check(icon(info) === reference.icon, '图标同步');
check(getComputedStyle(info).fontFamily === reference.font, '按钮字体同步');
return color;
""",
            )
            colors.append(color)
            if mode == "light":
                _close_gallery(browser)
        assert colors[0] != colors[1], "深浅模式正文颜色相同"
        exercise("""
const info = sample('目录信息');
const resource = info.closest('.ui-template');
info.focus(); info.click();
const drawer = () => resource.querySelector('.ui-drawer[open]');
await wait(() => drawer()?.contains(document.activeElement), '打开详情抽屉');
""")
        press("Escape", 27)
        exercise("""
await wait(() => document.activeElement === sample('目录信息'), '关闭后归还焦点');
const search = page().querySelector('input[aria-label="筛选文档"]');
search.focus();
""")
        browser.command("Input.insertText", text="周末")
        exercise("""
await wait(() => sample('周末阅读计划') && !sample('月度归档'), '筛选后唯一结果');
""")
        press("Tab", 9)
        exercise("""
check(document.activeElement === sample('周末阅读计划'), '筛选后直接进入可选行');
""")
        press("Enter", 13)
        exercise("""
const selected = await wait(() => sample('收起详情'), '选中详情');
const directory = page().querySelector('.ui-directory');
const detail = directory.querySelector('.ui-directory-detail');
check(detail.scrollWidth <= detail.clientWidth + 1, '长编号换行');
const narrow = innerWidth === 375;
const back = sample('返回列表');
check(Boolean(back) === narrow && visible(directory.querySelector('.ui-directory-list')) !== narrow,
  '目录与详情边界 ' + directory.clientWidth);
if (narrow) check(document.activeElement === back, '窄屏焦点在返回命令');
const close = back || selected;
close.focus(); close.click();
await wait(() => document.activeElement === sample('周末阅读计划'), '焦点返回所选条目');
check(page().querySelector('input[aria-label="筛选文档"]').value === '周末', '筛选未保留');
const editor = await select('编辑', '通知偏好');
const desktop = sample('桌面提醒');
desktop.click();
await wait(() => desktop.getAttribute('aria-current') === 'true', '切换设置分区');
const box = editor.querySelector('input[type=checkbox]');
box.click();
await wait(() => box.checked, '切换通知');
const stream = await select('会话', '读书交流');
const feed = stream.querySelector('.ui-toolbar-body');
const badge = stream.querySelector('.ui-badge');
const top = badge.getBoundingClientRect().top;
feed.scrollTop = 100;
check(feed.scrollTop > 0 && Math.abs(top - badge.getBoundingClientRect().top) <= 1, '内容独立滚动');
const task = await select('单项','整理书签');
sample('归档').click();
await wait(() => task.innerText.includes('已归档'), '独立任务');
""")


def test_graph_font_changes_on_existing_nodes_and_edges(tmp_path: Path) -> None:
    with (
        _graph_service(tmp_path, None) as api_origin,
        httpx.Client(base_url=api_origin, trust_env=False) as client,
        settings_console(api_origin, tmp_path / "source") as origin,
        _console_browser(tmp_path / "browser", origin, 1280, 800) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        _grant(client, api_origin, "合成实例", CATEGORIES)
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
            httpOnly=True,
            sameSite="Strict",
        )
        _navigate(browser, "/memory/graph")
        result = _evaluate(
            browser,
            """
const node = await wait(() => document.querySelector('.ui-network-node text'), '实体名称');
const edge = await wait(() => document.querySelector('.ui-network-edge text'), '关系标签');
const fonts = () => [document.body, node, edge].map(el => getComputedStyle(el).fontFamily);
const pixel = fonts(); document.documentElement.dataset.font = 'system';
return [pixel, fonts()];
""",
        )
        assert isinstance(result, list)
        pixel, system = result
        assert len(set(pixel)) == len(set(system)) == 1
        assert "Ark Pixel" in pixel[0] and "Ark Pixel" not in system[0]
