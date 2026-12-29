"""新壳普通动作按钮的 3D 立体感：真实浏览器里的计算样式合同。

旧壳（aureus/web/static/index.html）的 .btn 用 2px 底边加顶部内高光表示可按压，
悬停上浮、按下回落。本测试只读取计算样式，不构建或改写仓库里的静态发布文件。
"""

# ruff: noqa: E501

from pathlib import Path
from typing import cast

import pytest

from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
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
const refreshShadow = selector => {
  const node = document.querySelector(selector);
  const style = getComputedStyle(node);
  if (node.offsetWidth !== node.offsetHeight || !node.offsetWidth || !node.querySelector('.ui-icon'))
    throw Error(selector + ' 刷新图标或点击范围丢失');
  const clear = 'rgba(0, 0, 0, 0)';
  if (style.backgroundColor !== clear || style.borderColor !== clear || style.boxShadow !== 'none')
    throw Error(selector + ' 刷新图标出现按钮底色、边框或阴影');
  return style.boxShadow;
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
    ):
        # Fail each first read, then exercise the real retry and recovery transitions.
        failures = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const failedReads = new Set(['/api/status', '/api/overview']);
const fetchRead = window.fetch.bind(window);
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (failedReads.delete(url.pathname))
    return Promise.resolve(Response.json({detail:'合成读取失败'}, {status:500}));
  return fetchRead(input, init);
};
""",
        )
        _navigate(browser, "/auth")
        browser.command(
            "Page.removeScriptToEvaluateOnNewDocument", identifier=failures["identifier"]
        )
        auth = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const retry = await wait(() => heading('无法检查登录状态') && button('重试'), '认证状态重试');
const error = measure('main [role=alert] button.ui-btn:enabled');
retry.click();
await wait(() => heading('登录 Aureus') && button('登录'), '恢复登录表单');
return { error, login: measure('main form button.ui-btn[type=submit]:enabled') };
""",
            ),
        )
        _assert_depth(auth["error"], "认证状态重试")
        _assert_depth(auth["login"], "登录")
        _form(browser, GOOD)
        overview = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const status = () => document.querySelector('[aria-labelledby="console-overview-title"] [role=group][aria-label="运行状态"]');
const retry = await wait(() => heading('总览') && status()?.dataset.phase === 'error' &&
  status().querySelector('button[aria-label="重试运行状态"]:enabled'), '总览读取失败');
await document.fonts.ready;
const slot = status();
const height = slot.closest('article').offsetHeight;
const shadow = getComputedStyle(retry).boxShadow;
retry.click();
await wait(() => !retry.isConnected && document.querySelector('article[aria-label="精力"]') &&
  document.querySelector('button[aria-label="刷新最近动态"]:enabled'), '总览重试成功');
if (document.querySelector('button[aria-label="刷新运行状态"], button[aria-label="重试运行状态"]'))
  throw Error('运行状态恢复后仍有手动操作');
if (status() !== slot || slot.dataset.phase !== 'idle' || slot.closest('article').offsetHeight !== height)
  throw Error('运行状态重试导致反馈位丢失或卡片高度变化');
return {
  retry: shadow,
  controls: measure('[aria-labelledby="console-overview-title"] button[aria-label="深色主题"]'),
  refresh: refreshShadow('[aria-labelledby="console-overview-title"] button[aria-label="刷新最近动态"]'),
  shellItem: measure('.shell-item'),
};
""",
            ),
        )
        for key in ("retry", "controls"):
            _assert_depth(overview[key], key)
        _assert_flat(overview["shellItem"], "侧栏导航")

        # Timeline refresh and filter chips are flat.
        _navigate(browser, "/timeline")
        _evaluate(
            browser,
            "await wait(() => document.querySelector('.ui-event-filters'), '时间线工具栏');",
        )
        timeline = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  refresh: refreshShadow('button[aria-label=刷新时间线]'),
  filter: measure('.ui-event-filters [aria-pressed]'),
};
""",
            ),
        )
        _assert_flat(timeline["refresh"], "时间线刷新")
        _assert_flat(timeline["filter"], "时间线筛选")
        _evaluate(
            browser,
            "await wait(() => !document.querySelector('button[aria-label=刷新时间线]').disabled, '刷新按钮可用');",
        )
        browser.command("DOM.enable")
        browser.command("CSS.enable")
        document = browser.command("DOM.getDocument")["root"]
        refresh = browser.command(
            "DOM.querySelector",
            nodeId=document["nodeId"],
            selector="button[aria-label=刷新时间线]",
        )
        browser.command(
            "CSS.forcePseudoState",
            nodeId=refresh["nodeId"],
            forcedPseudoClasses=["hover", "active"],
        )
        _evaluate(
            browser,
            PROBE
            + """
refreshShadow('button[aria-label=刷新时间线]');
""",
        )
        browser.command("CSS.forcePseudoState", nodeId=refresh["nodeId"], forcedPseudoClasses=[])

        # Monitor refresh and tabs are flat.
        _navigate(browser, "/monitor")
        _evaluate(browser, "await wait(() => heading('观察'), '观察页');")
        monitor = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  status: refreshShadow('[aria-labelledby="monitor-heading"] .ui-page-header-actions > button'),
  tab: measure('[aria-label="观察视图"] [role=tab]'),
};
""",
            ),
        )
        _assert_flat(monitor["status"], "观察状态刷新")
        _assert_flat(monitor["tab"], "观察页签")

        # 密钥：重新读取和行内操作有立体感。
        _navigate(browser, "/keys")
        _evaluate(
            browser,
            """
await wait(() => heading('密钥库') && button('重新读取') &&
  [...document.querySelectorAll('[aria-labelledby=keys-title] header button:disabled')]
    .some(node => node.ariaLabel === '添加密钥' && node.getClientRects().length),
  '不可用密钥库保留禁用的添加操作和可用的重新读取操作');
""",
        )
        keys = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
return {
  reread: getComputedStyle(button('重新读取')).boxShadow,
  rename: probe('ui-template', '<div class="ui-inline"><button class="ui-btn ui-btn-icon" aria-label="改名"></button></div>', 'button'),
};
""",
            ),
        )
        _assert_depth(keys["reread"], "密钥重新读取")
        _assert_depth(keys["rename"], "密钥行内改名")

        # Exercise the actual directory and picker with a read-only provider catalog.
        catalog = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const fetchRead = window.fetch.bind(window);
window.fetch = (input, init) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/models') return Promise.resolve(Response.json({
    config:{providers:[{name:'合成厂商',protocol:'openai'}], models:[]}, defaults:{models:{}},
    choices:{kinds:['llm'],reasoning_levels:[],reasoning_off:{}}, warnings:[],
  }));
  if (path === '/api/models/catalog')
    return Promise.resolve(Response.json({models:['合成模型']}));
  return fetchRead(input, init);
};
""",
        )
        _navigate(browser, "/models")
        browser.command(
            "Page.removeScriptToEvaluateOnNewDocument", identifier=catalog["identifier"]
        )
        models = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
(await wait(() => button('添加模型'), '添加模型')).click();
(await wait(() => document.querySelector('button[aria-label="选择厂商模型"]:enabled'),
  '加载合成目录')).click();
await wait(() => document.querySelector('.ui-picker [role=option]'), '模型选项');
return {
  action: measure('dialog[open] button[type=submit]'),
  trigger: measure('dialog[open] .ui-picker > button'),
  option: measure('dialog[open] .ui-picker [role=option]'),
  provider: measure('[aria-label="模型厂商"] button[aria-pressed=false]'),
};
""",
            ),
        )
        _assert_depth(models["action"], "模型动作按钮")
        _assert_flat(models["trigger"], "模型选择触发器")
        _assert_flat(models["option"], "模型选择选项")
        _assert_flat(models["provider"], "模型厂商导航")

        # Render the real graph buttons and card openers with synthetic, read-only data.
        samples = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const person = {person_id:1, name:'合成人物', accounts:[], is_user:false, is_robot:false,
  first_seen:'2026-01-01', affinity:null, affinity_text:'尚无记录', profile_sections:[],
  clues:[], links:[], special:false};
const models = {exists:true, config:{providers:[{name:'合成厂商'}], organs:{},
  models:[{name:'合成模型', provider:'合成厂商', enabled:true}]}, defaults:{organs:{}},
  builtin_organs:['planner'], planner_organ:'planner', warnings:[], organ_connections:[],
  eligible_models:{planner:['合成模型']}};
const reads = new Map([['/api/models', models], ['/api/people/1', person],
  ['/api/people/overview', {enabled:true, can_change_special:true, special:[], robots:[], others:[person]}]]);
const firstFailure = new Set(['/api/models', '/api/people/1']);
const fetchData = window.fetch.bind(window);
window.fetch = (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (firstFailure.delete(url.pathname))
    return Promise.resolve(Response.json({detail:'合成读取失败'}, {status:500}));
  if (reads.has(url.pathname)) return Promise.resolve(Response.json(reads.get(url.pathname)));
  return fetchData(input, init);
};
""",
        )
        _navigate(browser, "/organs")
        organs = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const action = await wait(() => button('重新读取配置'), '器官重试');
const retry = getComputedStyle(action).boxShadow;
action.click();
const node = await wait(() => document.querySelector('.ui-flow-node[data-node=planner]'), '器官节点');
node.click();
(await wait(() => button('添加模型'), '模型选择器')).click();
await wait(() => button('合成模型'), '模型选项');
const pickerOption = measure('.ui-picker [role=option]');
button('工具列表').click();
const close = await wait(() => document.querySelector('dialog.ui-dialog[open] [aria-label="关闭详情"]'), '器官详情');
return {retry, pickerOption, close:getComputedStyle(close).boxShadow,
  openRefresh:measure('[aria-label="刷新器官"]'),
  node:measure('.ui-flow-node[aria-label=CORE]'),
  picker:measure('.ui-picker [aria-haspopup=listbox]')};
""",
            ),
        )
        _assert_depth(organs["retry"], "器官重试")
        _assert_depth(organs["close"], "器官弹窗关闭")
        for key in ("openRefresh", "node", "picker", "pickerOption"):
            _assert_flat(organs[key], key)

        # People detail actions retain depth while the header refresh and card title stay flat.
        _navigate(browser, "/people")
        browser.command(
            "Page.removeScriptToEvaluateOnNewDocument", identifier=samples["identifier"]
        )
        people = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const card = await wait(() => document.querySelector('.ui-preview-open[aria-label="合成人物"]'), '人物卡');
const title = getComputedStyle(card).boxShadow;
card.click();
const action = await wait(() => document.querySelector(
  '[aria-label=人物详情] button[aria-label=重试]'), '人物详情重试');
const retry = getComputedStyle(action).boxShadow;
action.click();
await wait(() => button('关联账号'), '关联账号');
return {title, retry, refresh:refreshShadow('[aria-label="刷新人物列表"]'),
  link:measure('.ui-edit-form button[type=submit]'),
  close:measure('.ui-dialog[open] [aria-label="关闭人物详情"]')};
""",
            ),
        )
        for key in ("retry", "link", "close"):
            _assert_depth(people[key], key)
        _assert_flat(people["title"], "人物卡标题")

        # Exercise the real history controls without writing a persona revision.
        script = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const personaFetch = window.fetch.bind(window);
let failFirst = true;
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname !== '/api/settings') return personaFetch(input, init);
  if (failFirst) {
    failFirst = false;
    return Response.json({detail:'合成读取失败'}, {status:500});
  }
  return Response.json({
    bot_pronoun:'Ta', locks:{mutable:false, behavior_style:false, expression_style:false},
    layers:{mutable:'合成正文', behavior_style:'', expression_style:'', immutable:'',
      facts:{facts:{name:'合成',alias_names:[],gender:'',birthday:''},user:{name:'合成',accounts:[]}}},
    history:{mutable:[{id:1,source:'合成来源',time:'2026-12-15T00:00:00Z',content:'合成历史'}],
      behavior_style:[],expression_style:[]},
  });
};
""",
        )
        _navigate(browser, "/persona")
        browser.command("Page.removeScriptToEvaluateOnNewDocument", identifier=script["identifier"])
        persona = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const retry = await wait(() => document.querySelector('button[aria-label="重新读取人设"]:enabled'), '人设页重试');
const before = retry.getBoundingClientRect();
const reload = refreshShadow('button[aria-label="重新读取人设"]');
retry.click();
const version = await wait(() => button('用这个版本'), '人设历史');
const refresh = document.querySelector('button[aria-label="刷新人设"]');
if (refresh !== retry ||
    !['x', 'y', 'width', 'height'].every(k => refresh.getBoundingClientRect()[k] === before[k]))
  throw Error('人设重读后刷新按钮被替换或移动');
const sample = { reload, version:getComputedStyle(version).boxShadow,
  refresh:refreshShadow('button[aria-label="刷新人设"]'),
  restore:measure('button[aria-label="锁定可变人格：恢复默认"]') };
version.click();
await wait(() => document.querySelector('dialog[open]') && button('取消'), '人设回退确认');
sample.cancel = getComputedStyle(button('取消')).boxShadow;
sample.confirm = getComputedStyle(button('确认')).boxShadow;
button('取消').click();
return sample;
""",
            ),
        )
        for key in ("version", "restore", "cancel", "confirm"):
            _assert_depth(persona[key], key)

        # Inspect a shipped declarative entry using only host controls.
        _navigate(browser, "/plugins")
        plugins = cast(
            dict[str, str],
            _evaluate(
                browser,
                """
(await wait(() => heading('插件') && button('已安装'), '插件页')).click();
const card = await wait(() => [...document.querySelectorAll('[aria-label=插件列表] > li')]
  .find(row => row.querySelector('h2')?.textContent === '官方只读示例'), '内置插件');
if (card.querySelector('iframe') || document.querySelector('[aria-label=观察记录]'))
  throw Error('内置贡献不应在明确打开前渲染');
const depth = label => getComputedStyle([...card.querySelectorAll('button')]
  .find(node => node.ariaLabel === label)).boxShadow;
return { detail: depth('详情'), open: depth('打开扩展') };
""",
            ),
        )
        _assert_depth(plugins["detail"], "插件详情")
        _assert_depth(plugins["open"], "打开扩展")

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

        # The shared settings header and dialogs use raised actions, unlike navigation.
        _navigate(browser, "/config")
        _evaluate(
            browser, "await wait(() => document.querySelector('.config-head-actions'), '设置页');"
        )
        settings = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const root = 'full-config-settings cfg-layout';
const dialog = '<dialog class="ui-dialog"><button class="ui-btn">取消</button>' +
  '<button class="ui-btn ui-btn-danger">确认恢复全部默认</button></dialog>';
const nav = '<button class="ui-btn ui-btn-ghost nav-item" data-motion-press="none">分区</button>';
return {
  action: measure('.config-head-actions .ui-btn:nth-last-child(2)'),
  save: measure('.config-head-actions .ui-btn-primary'),
  result: probe(root, '<div class="cfg-search-results">' + nav + '</div>', '.nav-item'),
  nav: probe(root, '<nav class="cfg-tabs">' + nav + '</nav>', '.nav-item'),
  dialogCancel: probe(root, dialog, 'dialog button.ui-btn'),
  dialogConfirm: probe(root, dialog, 'dialog button.ui-btn-danger'),
};
""",
            ),
        )
        for key in ("action", "save", "dialogCancel", "dialogConfirm"):
            _assert_depth(settings[key], key)
        for key in ("result", "nav"):
            _assert_flat(settings[key], key)


def test_inbox_depth_during_read_and_image_retries(tmp_path: Path) -> None:
    from tests.web.test_inbox_candidate_browser import app_fixture

    with (
        app_fixture(tmp_path) as (api_origin, _, _),
        source_console(api_origin, tmp_path / "vite-source") as origin,
        _console_browser(tmp_path / "chrome", origin, 390, 820) as browser,
    ):
        # The catalog retry occupies the page header. Thread and image retries retain depth.
        inbox_script = browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source="""
const originalFetch = window.fetch;
let catalogReady = false;
let messagesReady = false;
let previewReady = false;
const unavailable = () => Response.json({detail:'合成的暂时错误'}, {status:503});
window.fetch = async (...args) => {
  const url = new URL(args[0], location.origin);
  if (url.pathname === '/api/inbox/conversations') {
    if (!catalogReady) return unavailable();
  }
  if (url.pathname === '/api/inbox/messages') {
    if (!messagesReady) return unavailable();
    if (url.searchParams.has('page')) return Response.json({messages:[], next_before_id:100});
    if (url.searchParams.has('before_id')) return Response.json({messages:[], next_before_id:null});
  }
  if (url.pathname === '/api/inbox/messages/100/images/0' && !previewReady) return unavailable();
  return originalFetch(...args);
};
""",
        )
        _navigate(browser, "/inbox")
        browser.command(
            "Page.removeScriptToEvaluateOnNewDocument", identifier=inbox_script["identifier"]
        )
        _form(browser, GOOD)
        inbox = cast(
            dict[str, str],
            _evaluate(
                browser,
                PROBE
                + """
const retry = async name => await wait(() => {
  const control = document.querySelector('[aria-label="' + name + '"] button[aria-label=重试]');
  return control && control.getAttribute('aria-busy') !== 'true' && control;
}, name + '重试');
const catalogButton = await retry('平台会话');
const catalog = refreshShadow('.ui-page-header-actions [aria-label="平台会话"] button[aria-label=重试]');
catalogReady = true;
catalogButton.click();
(await wait(() => document.querySelector('[aria-label="进入 QQ 会话"]'), '收件箱')).click();
const messageButton = await retry('消息读取');
const messageShadow = getComputedStyle(messageButton).boxShadow;
messagesReady = true;
messageButton.click();
const imageButton = await wait(() => button('重试图片'), '重试图片');
const imageRetry = getComputedStyle(imageButton).boxShadow;
previewReady = true;
imageButton.click();
await wait(() => document.querySelector('.ui-media-thumbnail button img')?.naturalWidth, '图片预览');
const body = document.querySelector('[aria-label="会话消息"]');
body.scrollTop = 0;
const older = await wait(() => button('加载更早的消息'), '加载更早的消息');
return {
  catalog,
  back: measure('button[aria-label="返回会话列表"]'),
  retry: messageShadow,
  older: getComputedStyle(older).boxShadow,
  toggle: measure('.ui-media button[aria-expanded]'),
  imageRetry,
  imagePreview: measure('.ui-media-thumbnail button'),
};
""",
            ),
        )
        _assert_flat(inbox["catalog"], "平台会话重试")
        for key in ("back", "retry", "older", "toggle", "imageRetry"):
            _assert_depth(inbox[key], key)
        _assert_flat(inbox["imagePreview"], "图片预览")
