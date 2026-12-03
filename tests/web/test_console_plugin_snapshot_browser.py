"""在 Chromium 中用独立构建和合成 ESM 验证插件激活快照。"""

import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI

import aureus.web.server as web_server
from aureus.common.plugin_state import PluginStateFile
from tests.web.test_console_browser import (
    GOOD,
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
    _wait_head,
)

pytestmark = pytest.mark.browser

_ENTRY = """
import { message } from './chunk.js';
export function activate(context) {
  context.registerPanel({
    id: 'synthetic-panel', pluginId: context.pluginId, slot: 'plugins',
    component: () => context.runtime.react.createElement('p', null, message),
  });
}
export function component({ context }) {
  const [label] = context.runtime.react.useState('合成扩展组件');
  return context.runtime.react.createElement('p', null, label);
}
"""

_CONTRIBUTIONS = """
export function activate(context) {
  const pluginId = context.pluginId;
  const path = `/extensions/${pluginId}/home`;
  const output = value => () => context.runtime.react.createElement('p', null, value);
  context.registerPanel({
    pluginId, id: 'panel', slot: 'plugins', component: output(`${pluginId} 面板`),
  });
  context.registerRoute({ pluginId, id: 'route', path, component: () => output(
    `${pluginId} 扩展页${context.storage.get('invoked') === 'yes' ? ' · 命令已执行' : ''}`
  )() });
  context.registerNavItem({ pluginId, id: 'nav', href: path, label: `${pluginId} 导航` });
  context.registerSettingsSection({
    pluginId, id: 'settings', label: `${pluginId} 设置`, component: output(`${pluginId} 设置内容`),
  });
  context.registerCommand({
    pluginId, id: 'command', label: `${pluginId} 命令`,
    run: () => context.storage.set('invoked', 'yes'),
  });
  ACTIVATE_FAILURE
}
export function component({ context }) {
  RENDER_FAILURE
  return context.runtime.react.createElement('div', null,
    context.runtime.react.createElement('p', null, `${context.pluginId} 组件`),
    context.runtime.react.createElement(context.runtime.router.Link, {
      to: '/extensions/$', params: { _splat: `${context.pluginId}/home` },
    }, `${context.pluginId} 扩展链接`),
  );
}
"""


@pytest.fixture
def plugin_console_build(monkeypatch: pytest.MonkeyPatch) -> None:
    build = os.environ.get("AUREUS_PLUGIN_TEST_CONSOLE")
    if not build:
        pytest.skip("需要设置独立前端构建目录 AUREUS_PLUGIN_TEST_CONSOLE")
    console_root = Path(build)
    assert (console_root / "index.html").is_file()
    register_console_assets = web_server.register_console_assets

    def register_build(app: FastAPI, _root: Path, *, default: bool) -> None:
        register_console_assets(app, console_root, default=default)

    monkeypatch.setattr(web_server, "register_console_assets", register_build)


def _write_package(plugins: Path, plugin_id: str, module: str) -> Path:
    package = plugins / plugin_id
    package.mkdir(parents=True)
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "id": plugin_id,
                "name": plugin_id,
                "version": "1.0.0",
                "apiVersion": "1",
                "compatibility": {"aureus": "*"},
                "ui": {"entry": "entry.js", "host": "react", "permissions": []},
            }
        ),
        encoding="utf-8",
    )
    (package / "entry.js").write_text(module, encoding="utf-8")
    return package


def test_builtin_distribution_example_opens_explicitly_in_browser(
    tmp_path: Path, plugin_console_build: None
) -> None:
    plugins = tmp_path / "plugins"
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/extensions/welcome-panel/home", location="/auth")
        _evaluate(
            browser,
            """
await wait(() => new URLSearchParams(location.search).get('next') ===
  '/extensions/welcome-panel/home', '登录保留扩展深链接');
""",
        )
        _form(browser, GOOD)
        _wait_head(browser, "扩展未打开")
        _evaluate(
            browser,
            """
if (location.pathname !== '/extensions/welcome-panel/home') throw Error('未返回扩展路由');
(await wait(() => document.querySelector('section[role=status] a[href="/plugins"]'),
  '扩展页返回插件入口')).click();
""",
        )
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            r"""
const sample = '示例观察记录：今天整理了 3 条样例笔记。';
const card = await wait(() => Array.from(document.querySelectorAll('.plugin-card'))
  .find(node => node.querySelector('h2')?.textContent === '官方只读示例'), '缺少官方插件');
if (!card.textContent.includes('内置只读') || text(sample)) throw Error('内置状态不符');
const controls = () => [...card.querySelectorAll('button')].map(button => button.textContent);
if (controls().join() !== '打开扩展') throw Error('内置插件使用了用户授权控制');
const listing = await (await fetch('/api/plugins')).json();
const builtin = listing.plugins.find(item => item.source === 'builtin');
if (builtin?.manifest.id !== 'welcome-panel') throw Error('内置来源不符');
(await wait(() => button('打开扩展'), '缺少打开操作')).click();
await wait(() => text(sample), '官方发行模块未渲染');
const entry = `/plugins/welcome-panel/${builtin.package_sha256}/entry.js`;
if (!performance.getEntriesByName(location.origin + entry).length) throw Error('未加载快照');
button('关闭扩展').click();
await wait(() => button('打开扩展') && !text(sample), '官方插件未关闭');
""",
        )
    assert not (plugins / "plugin-state.json").exists()


def test_legacy_shell_never_loads_plugin_ui(tmp_path: Path, plugin_console_build: None) -> None:
    plugins = tmp_path / "plugins"
    _write_package(plugins, "legacy-hidden", _ENTRY)
    PluginStateFile(plugins).confirm("legacy-hidden", "1.0.0")

    with (
        _console_service(
            tmp_path, ready_password=True, plugins_dir=plugins, legacy_override=False
        ) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/legacy", location="/legacy")
        _evaluate(
            browser,
            f"""
const password = await wait(() => document.querySelector('#password'), '旧壳密码框');
password.value = {json.dumps(GOOD)};
document.querySelector('#login-btn').click();
await wait(() => !document.querySelector('#app').classList.contains('hidden'), '旧壳登录');
if (document.querySelector(
  '.plugin-card, [data-plugin-portal-outlet], a[href="/plugins"], a[href^="/extensions/"]'
)) {{
  throw Error('旧壳出现插件 UI');
}}
if (document.body.innerText.includes('legacy-hidden')) {{
  throw Error('旧壳显示插件名称');
}}
const resources = performance.getEntriesByType('resource').map(entry => entry.name);
const pluginRequests = resources.filter(name =>
  name.includes('/api/plugins') || name.includes('/plugins/legacy-hidden/'));
if (pluginRequests.length) {{
  throw Error('旧壳请求了插件清单或插件资源');
}}
""",
        )


def test_plugin_package_confirmation_activation_and_disable_in_browser(
    tmp_path: Path, plugin_console_build: None
) -> None:
    plugins = tmp_path / "plugins"
    package = _write_package(plugins, "synthetic-card", _ENTRY)
    (package / "style.css").write_text("p {}", encoding="utf-8")
    chunk = package / "chunk.js"
    chunk.write_text("export const message = '合成扩展贡献旧版本';", encoding="utf-8")

    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            """
const userCard = () => [...document.querySelectorAll('.plugin-card')]
  .find(card => card.querySelector('h2')?.textContent === 'synthetic-card');
const cardButton = (label) => [...(userCard()?.querySelectorAll('button:enabled') ?? [])]
  .find(node => node.textContent === label);
const allow = await wait(() => cardButton('确认并启用'), '未找到确认按钮');
allow.click();
const open = await wait(() => cardButton('打开扩展'), '未找到扩展启动按钮');
open.click();
await wait(() => text('合成扩展组件') && text('合成扩展贡献旧版本'), '扩展与贡献未渲染');
""",
        )
        entry_url = _evaluate(
            browser,
            r"""
const pattern = /\/plugins\/synthetic-card\/[a-f0-9]{64}\/entry\.js$/;
const entry = performance.getEntriesByType('resource').find(item => pattern.test(item.name));
return entry?.name;
""",
        )
        assert isinstance(entry_url, str)
        chunk.write_text("export const message = '合成扩展贡献新版本';", encoding="utf-8")
        old_chunk_url = json.dumps(entry_url.replace("entry.js", "chunk.js"))
        assert (
            _evaluate(browser, f"return (await fetch({old_chunk_url})).text();")
            == "export const message = '合成扩展贡献旧版本';"
        )
        _evaluate(
            browser,
            f"""
const userCard = () => [...document.querySelectorAll('.plugin-card')]
  .find(card => card.querySelector('h2')?.textContent === 'synthetic-card');
const cardButton = label => [...(userCard()?.querySelectorAll('button:enabled') ?? [])]
  .find(node => node.textContent === label);
const disable = await wait(() => cardButton('停用'), '未找到停用按钮');
disable.click();
await wait(() => !text('合成扩展组件') && !text('合成扩展贡献旧版本'), '停用没有卸载扩展');
if ((await fetch({old_chunk_url})).status !== 404) throw Error('停用未撤回旧快照');
const allow = await wait(() => cardButton('确认并启用'), '替换包未要求重新确认');
allow.click();
const open = await wait(() => cardButton('打开扩展'), '重新确认后无启动按钮');
open.click();
await wait(() => text('合成扩展贡献新版本'), '新快照贡献未渲染');
""",
        )


@pytest.mark.parametrize("failure", ["activate", "render"])
def test_failing_plugin_isolated_from_other_contributions(
    tmp_path: Path, plugin_console_build: None, failure: str
) -> None:
    plugins = tmp_path / "plugins"
    _write_package(
        plugins,
        "good",
        _CONTRIBUTIONS.replace("ACTIVATE_FAILURE", "").replace("RENDER_FAILURE", ""),
    )
    bad_module = _CONTRIBUTIONS.replace(
        "ACTIVATE_FAILURE", "throw Error('激活测试异常');" if failure == "activate" else ""
    ).replace("RENDER_FAILURE", "throw Error('渲染测试异常');" if failure == "render" else "")
    _write_package(plugins, "bad", bad_module)
    expected = json.dumps("激活测试异常" if failure == "activate" else "渲染测试异常")

    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            f"""
const card = id => [...document.querySelectorAll('.plugin-card')]
  .find(node => node.querySelector('h2')?.textContent === id);
const action = (id, label) => [...(card(id)?.querySelectorAll('button:enabled') ?? [])]
  .find(node => node.textContent === label);
const command = id => [...document.querySelectorAll('[aria-label="插件命令"] button')]
  .find(node => node.textContent === `${{id}} 命令`);
const click = async (id, label) =>
  (await wait(() => action(id, label), `${{id}} ${{label}}`)).click();
const go = async path => (await wait(() => link(path), path)).click();
await click('good', '确认并启用');
await click('good', '打开扩展');
await wait(() => text('good 组件') && text('good 面板') && command('good'), '良好插件贡献');
await click('bad', '确认并启用');
await click('bad', '打开扩展');
await wait(() => text({expected}) && action('bad', '启用'), '坏插件未独立停用');
const badLink = document.querySelector('a[href="/extensions/bad/home"]');
if (badLink || text('bad 面板') || command('bad')) {{
  throw Error('坏插件贡献仍存在');
}}
if (!text('good 面板') || !command('good')) throw Error('良好插件被清理');
if (link('/extensions/good/home')) throw Error('扩展不应出现在主导航');
command('good').click();
const extensionLink = await wait(
  () => document.querySelector('a[href="/extensions/good/home"]'), '健康插件自身的扩展链接');
if (extensionLink.closest('nav')) throw Error('扩展导航不应进入主导航');
extensionLink.click();
await wait(() => text('good 扩展页 · 命令已执行'), '命名空间路由与命令执行');
await go('/config');
await wait(() => text('good 设置内容'), '插件设置分区');
if (text('bad 设置内容')) throw Error('坏插件设置仍存在');
await go('/overview');
await wait(() => heading('总览'), '核心原页面');
if ((await fetch('/api/status')).status !== 200) throw Error('登录状态损坏');
await go('/plugins');
await click('good', '停用');
await wait(() => !document.querySelector('a[href="/extensions/good/home"]') &&
  !command('good') && !text('good 面板'),
  '停用贡献未清除');
await go('/config');
await wait(() => location.pathname === '/config' && heading('设置'), '返回原设置');
if (text('good 设置内容')) throw Error('停用插件设置仍存在');
const removedRoute = await fetch('/extensions/good/home');
if (removedRoute.status !== 200) throw Error('扩展浏览器刷新入口未注册');
""",
        )
        _navigate(browser, "/extensions/good/home")
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/extensions/good/home' && heading('扩展未打开'),
  '扩展未打开页面');
""",
        )
