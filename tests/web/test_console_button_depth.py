"""新壳普通动作按钮的 3D 立体感：真实浏览器里的计算样式合同。

旧壳（aureus/web/static/index.html）的 .btn 用 2px 底边加顶部内高光表示可按压，
悬停上浮、按下回落。本测试只读取计算样式，不构建或改写仓库里的静态发布文件。
"""

# ruff: noqa: E501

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

# 在真实页面里插入与各页结构一致的探针节点，再读取浏览器算出的 box-shadow。
PROBE = """
const probe = (root, html, selector) => {
  const host = document.createElement('div');
  host.className = root;
  host.innerHTML = html;
  document.body.append(host);
  const node = host.querySelector(selector);
  if (!node) { host.remove(); throw Error('缺少探针节点：' + selector); }
  const shadow = getComputedStyle(node).boxShadow;
  host.remove();
  return shadow;
};
const measure = selector => {
  const node = document.querySelector(selector);
  if (!node) throw Error('缺少页面元素：' + selector);
  return getComputedStyle(node).boxShadow;
};
"""


def _assert_depth(shadow: str, label: str) -> None:
    assert "0px 2px 0px" in shadow, f"{label} 缺少 2px 底边：{shadow}"
    assert "0px 1px 0px" in shadow and "inset" in shadow, f"{label} 缺少顶部内高光：{shadow}"


def _assert_flat(shadow: str, label: str) -> None:
    assert "0px 2px 0px" not in shadow, f"{label} 不应有立体底边：{shadow}"


def test_console_action_buttons_keep_legacy_depth(tmp_path: Path) -> None:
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

        # 总览保留登录与重试按钮的立体感，图标刷新和侧栏导航保持扁平。
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览');")
        overview = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  auth: probe('console-auth-card', '<button class="ui-btn ui-btn-primary">登录</button>', 'button'),
  authAlert: probe('console-auth', '<div role="alert"><button>重试</button></div>', 'button'),
  retry: probe('console-overview-page', '<div role="alert"><button class="ui-btn">重试</button></div>', 'button'),
  controls: probe('console-overview-page', '<div class="ov-controls"><button class="ui-btn">主题</button></div>', 'button'),
  refresh: probe('console-overview-page', '<button class="ui-btn ui-btn-ghost ov-refresh" data-motion-press="none">x</button>', 'button'),
  shellItem: measure('.shell-item'),
};
""",
            ),
        )
        for key in ("auth", "authAlert", "retry", "controls"):
            _assert_depth(overview[key], key)
        for key in ("refresh", "shellItem"):
            _assert_flat(overview[key], key)

        # 时间线：真实工具栏按钮有立体感，筛选 chips 扁平。
        _navigate(browser, "/timeline")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('.console-timeline-toolbar-inner'), '时间线工具栏');",
        )
        timeline = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  refresh: measure('.console-timeline-page .console-page-header button'),
  filter: measure('.console-timeline-toolbar-inner .console-filter'),
};
""",
            ),
        )
        _assert_depth(timeline["refresh"], "时间线刷新")
        _assert_flat(timeline["filter"], "时间线筛选")
        _evaluate(
            browser,
            "await wait(() => !document.querySelector('.console-timeline-page .console-page-header button').disabled, '刷新按钮可用');",
        )
        browser.command("DOM.enable")
        browser.command("CSS.enable")
        document = browser.command("DOM.getDocument")["root"]
        refresh = browser.command(
            "DOM.querySelector",
            nodeId=document["nodeId"],
            selector=".console-timeline-page .console-page-header button",
        )
        browser.command(
            "CSS.forcePseudoState", nodeId=refresh["nodeId"], forcedPseudoClasses=["active"]
        )
        _evaluate(
            browser,
            PROBE
            + """
await wait(() => {
  const shadow = measure('.console-timeline-page .console-page-header button');
  return shadow.includes('inset') && !shadow.includes('0px 2px 0px');
}, '按下刷新时显示内阴影');
""",
        )
        browser.command("CSS.forcePseudoState", nodeId=refresh["nodeId"], forcedPseudoClasses=[])

        # 观察：状态页刷新有立体感，状态/日志页签扁平。
        _navigate(browser, "/monitor")
        _evaluate(browser, "await wait(() => document.querySelector('.monitor-page'), '观察页');")
        monitor = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  status: measure('.monitor-page .ui-page-header-actions > button'),
  tab: measure('.monitor-tabs [role=tab]'),
};
""",
            ),
        )
        _assert_depth(monitor["status"], "观察状态刷新")
        _assert_flat(monitor["tab"], "观察页签")

        # 收件箱：列表重试、返回、加载更早、图片重试和说明开合有立体感；
        # 图片预览按钮本身保持扁平。
        _navigate(browser, "/inbox")
        _evaluate(browser, "await wait(() => document.querySelector('.inbox-catalog'), '收件箱');")
        inbox = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  catalog: probe('inbox-catalog', '<div role="alert"><button class="ui-btn">重试</button></div>', 'button'),
  back: probe('inbox-thread', '<header class="inbox-thread-heading"><button class="ui-btn">返回会话列表</button></header>',
    '.inbox-thread-heading button'),
  retry: probe('inbox-thread', '<div role="alert"><button class="ui-btn">重试</button></div>', 'button'),
  older: probe('inbox-thread', '<button class="ui-btn ui-btn-sm inbox-load-older">加载更早的消息</button>', 'button'),
  toggle: probe('inbox-private-image', '<button class="ui-btn ui-btn-sm" aria-expanded="false">收起说明</button>', 'button'),
  imageRetry: probe('inbox-private-image',
    '<div class="inbox-image-preview"><button class="ui-btn">重试图片</button></div>',
    '.inbox-image-preview > button'),
  imagePreview: probe('inbox-private-image',
    '<div class="inbox-image-preview"><button><img alt=""></button></div>',
    '.inbox-image-preview > button'),
};
""",
            ),
        )
        for key in ("catalog", "back", "retry", "older", "toggle", "imageRetry"):
            _assert_depth(inbox[key], key)
        _assert_flat(inbox["imagePreview"], "图片预览")

        # 密钥：重新读取和行内操作有立体感。
        _navigate(browser, "/keys")
        _evaluate(browser, "await wait(() => document.querySelector('.key-page'), '密钥页');")
        keys = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  reread: probe('key-page', '<div class="ui-notice-surface"><button class="ui-btn">重新读取</button></div>', 'button'),
  rename: probe('key-page', '<div class="key-actions"><button class="ui-btn">改名</button></div>', 'button'),
};
""",
            ),
        )
        _assert_depth(keys["reread"], "密钥重新读取")
        _assert_depth(keys["rename"], "密钥行内改名")

        # 模型：动作按钮有立体感；厂商模型选择器的触发器和选项保持扁平。
        _navigate(browser, "/models")
        _evaluate(browser, "await wait(() => document.querySelector('.models-page'), '模型页');")
        models = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const editor = '<div class="models-catalog"><button class="ui-btn" data-motion-press="none">选择厂商模型</button>' +
  '<div class="ui-picker-panel"><div role="listbox"><button class="ui-btn ui-btn-ghost" data-motion-press="none" role="option">合成模型</button></div></div></div>' +
  '<div class="models-model-foot"><button class="ui-btn ui-btn-primary">保存模型</button></div>';
return {
  action: probe('models-editor', editor, '.models-model-foot button'),
  trigger: probe('models-editor', editor, '.models-catalog > button'),
  option: probe('models-editor', editor, '[role=option]'),
  provider: probe('models-page', '<button class="ui-btn ui-btn-ghost models-provider" data-motion-press="none">厂商</button>', 'button'),
};
""",
            ),
        )
        _assert_depth(models["action"], "模型动作按钮")
        _assert_flat(models["trigger"], "模型选择触发器")
        _assert_flat(models["option"], "模型选择选项")
        _assert_flat(models["provider"], "模型厂商导航")

        # 器官：错误重试和非抽屉弹窗关闭有立体感；刷新胶囊、流向图节点、
        # 模型选择器触发器和选项保持扁平。
        _navigate(browser, "/organs")
        _evaluate(browser, "await wait(() => document.querySelector('.organ-page'), '器官页');")
        organs = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  retry: probe('organ-page',
    '<div class="console-page-error"><button class="ui-btn">重新读取配置</button></div>', 'button'),
  close: probe('organ-dialog', '<header><button class="ui-btn">关闭</button></header>', 'button'),
  openRefresh: probe('organ-page',
    '<header class="console-page-header"><button class="ui-btn ui-btn-ghost" data-motion-press="none">刷新器官</button></header>',
    '.console-page-header button'),
  node: probe('organ-flow', '<button class="organ-flow-node">CORE</button>', 'button'),
  picker: probe('organ-editor-drawer',
    '<div class="organ-picker"><span class="ui-select-wrap"><button class="ui-btn" data-motion-press="none">添加模型</button></span></div>', '.organ-picker button'),
  pickerOption: probe('organ-editor-drawer',
    '<div class="ui-picker-panel"><div role="listbox"><div role="group"><button class="ui-btn ui-btn-ghost" data-motion-press="none" role="option">合成模型</button></div></div></div>', '[role=option]'),
};
""",
            ),
        )
        _assert_depth(organs["retry"], "器官重试")
        _assert_depth(organs["close"], "器官弹窗关闭")
        for key in ("openRefresh", "node", "picker", "pickerOption"):
            _assert_flat(organs[key], key)

        # 人际：关闭、重试、刷新、登记、关联和机器人操作有立体感；人物卡标题扁平。
        _navigate(browser, "/people")
        _evaluate(browser, "await wait(() => document.querySelector('.people-page'), '人际页');")
        people = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  refresh: probe('people-page', '<div class="people-actions"><button class="ui-btn">刷新</button></div>', 'button'),
  retry: probe('people-page', '<div class="ui-notice-surface"><button class="ui-btn">重试</button></div>', 'button'),
  link: probe('people-page', '<form class="people-account-form"><button class="ui-btn">关联账号</button></form>', 'button'),
  close: probe('people-dialog', '<div class="ui-dialog-head"><button class="ui-btn">关闭</button></div>', 'button'),
  title: probe('people-page', '<button class="ui-nav-item people-card-title">合成人物</button>', 'button'),
};
""",
            ),
        )
        for key in ("refresh", "retry", "link", "close"):
            _assert_depth(people[key], key)
        _assert_flat(people["title"], "人物卡标题")

        # 人设：刷新、重新读取、用这个版本、恢复默认和确认弹窗按钮有立体感。
        _navigate(browser, "/persona")
        _evaluate(browser, "await wait(() => document.querySelector('.persona-page'), '人设页');")
        persona = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  refresh: probe('persona-page',
    '<header class="console-page-header"><button class="ui-btn">刷新人设</button></header>',
    '.console-page-header button'),
  version: probe('persona-page', '<button class="ui-btn ui-btn-sm persona-version-restore">用这个版本</button>',
    'button'),
  restore: probe('persona-page', '<button class="ui-btn ui-btn-sm">恢复默认</button>', 'button'),
  cancel: probe('persona-dialog',
    '<form class="persona-actions"><button class="ui-btn">取消</button><button class="ui-btn ui-btn-primary">确认</button></form>',
    'button'),
};
""",
            ),
        )
        for key in ("refresh", "version", "restore", "cancel"):
            _assert_depth(persona[key], key)

        # 插件：确认启用、启停和命令按钮有立体感。
        _navigate(browser, "/plugins")
        _evaluate(browser, "await wait(() => document.querySelector('.plugin-page'), '插件页');")
        plugins = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  action: probe('plugin-page', '<div class="plugin-card-actions"><button type="button" class="ui-btn">启用</button></div>', 'button'),
  command: probe('plugin-page', '<section class="ui-card" aria-label="插件命令"><button type="button" class="ui-btn">合成命令</button></section>',
    '[aria-label="插件命令"] > button'),
};
""",
            ),
        )
        _assert_depth(plugins["action"], "插件卡片操作")
        _assert_depth(plugins["command"], "插件命令")

        # 学习：工作台加载失败的重试有立体感。
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const nativeFetch = window.fetch.bind(window);
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname === '/api/webui/workbench-ids/status') {
    return Promise.resolve(Response.json({detail:'合成状态读取失败'}, {status:500}));
  }
  return nativeFetch(input, init);
};
""",
        )
        _navigate(browser, "/learning")
        learning = cast(
            str,
            _evaluate(
                browser,
                """
const retry = await wait(() => button('重新读取整理状态'), '工作台状态重试');
return getComputedStyle(retry).boxShadow;
""",
            ),
        )
        _assert_depth(learning, "学习页重试")

        # 设置：紧凑 QQ 设置的普通动作按钮有立体感，搜索结果和分区导航扁平；
        # 完整设置的恢复默认弹窗按钮使用共享部件。
        _navigate(browser, "/config")
        _evaluate(
            browser, "await wait(() => document.querySelector('.inbox-qq-settings'), '设置页');"
        )
        settings = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const compact = '<div class="qq-settings-toolbar"><button class="ui-btn">恢复全部默认设置</button></div>' +
  '<div class="qq-settings-results"><button class="ui-btn ui-btn-ghost" data-motion-press="none">搜索结果</button></div>' +
  '<button class="ui-btn ui-btn-ghost nav-item" data-motion-press="none">分区</button>';
const full = '<dialog class="ui-dialog"><button class="ui-btn">取消</button>' +
  '<button class="ui-btn ui-btn-danger">确认恢复全部默认</button></dialog>' +
  '<button class="ui-btn ui-btn-ghost nav-item" data-motion-press="none">分区</button>';
return {
  compactAction: probe('inbox-qq-settings', compact,
    '.qq-settings-toolbar button'),
  compactSave: probe('inbox-qq-settings', '<footer class="qq-settings-save"><button class="ui-btn">保存设置</button></footer>',
    'button'),
  compactResult: probe('inbox-qq-settings', compact, '.qq-settings-results button'),
  compactNav: probe('inbox-qq-settings', compact, '.nav-item'),
  dialogCancel: probe('inbox-qq-settings full-config-settings', full, 'dialog button.ui-btn'),
  dialogConfirm: probe('inbox-qq-settings full-config-settings', full, 'dialog button.ui-btn-danger'),
  fullNav: probe('inbox-qq-settings full-config-settings', full, '.nav-item'),
};
""",
            ),
        )
        for key in ("compactAction", "compactSave", "dialogCancel", "dialogConfirm"):
            _assert_depth(settings[key], key)
        for key in ("compactResult", "compactNav", "fullNav"):
            _assert_flat(settings[key], key)
