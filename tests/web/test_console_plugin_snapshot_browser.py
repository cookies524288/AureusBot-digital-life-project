"""Exercise host-rendered extensions against a separate console build and synthetic packages."""

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image

import aureus.web.server as web_server
from tests.web.test_console_browser import (
    GOOD,
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
    _wait_head,
)
from tests.web.test_console_button_depth import FACE

pytestmark = pytest.mark.browser

_CHECK_INSTALLED = (
    FACE
    + """
await wait(() => heading('插件') && !heading('插件').closest('[inert]'), '插件页可以交互');
const checkDepth = node => {
  const shadow = faceStyle(node).boxShadow;
  if (!shadow.includes('0px 1px 3px') || !shadow.includes('inset'))
    throw Error(node.ariaLabel + '缺少共享按钮柔和阴影或内高光 ' + shadow);
};
// 清单与市场并行刷新。处理中的按钮保留键盘焦点，但会忽略点击。
const refreshListing = async (label = '刷新列表') => {
  const ready = await wait(() => document.querySelector(
    `header button[aria-label="${label}"]:enabled:not([aria-disabled=true])`), label + '可用');
  ready.click();
};
const installed = name => [...document.querySelectorAll('[aria-label=插件列表] > li')]
  .find(node => node.querySelector('.ui-preview-name')?.textContent === name);
const rowAction = (name, label) => [...(installed(name)?.querySelectorAll(
  'button:enabled, input[role=switch]:enabled') ?? [])]
  .find(item => item.ariaLabel === label);
const subtab = label => [...document.querySelectorAll('[aria-label=插件子页] [role=tab]')]
  .find(tab => tab.textContent === label);
const samplePanel = () => document.querySelector('section[aria-label=观察记录]');
const sampleVisible = () =>
  samplePanel()?.innerText.includes('示例观察记录：今天整理了 3 条样例笔记。');
const noOverflow = root => {
  // 设置正文的滚动条在底卡外，只允许其外移量，正文和页面仍须完整可见。
  const details = root.closest('.cfg-details');
  const rail = details ? -parseFloat(getComputedStyle(details).marginInlineEnd) : 0;
  for (let node = root; node; node = node.parentElement) {
    const outside = details && node !== details && node.contains(details) &&
      getComputedStyle(node).overflowX === 'visible'
      ? Math.min(rail, Math.max(0, details.getBoundingClientRect().right -
          node.getBoundingClientRect().left - node.clientLeft - node.clientWidth)) : 0;
    if (node.scrollWidth > node.clientWidth + outside + 1)
      throw Error('横向溢出 ' + node.tagName + '.' + node.className);
  }
};
const rightAligned = control => {
  const row = control.parentElement;
  const box = control.getBoundingClientRect();
  const region = row.getBoundingClientRect();
  const right = region.right - parseFloat(getComputedStyle(row).paddingRight);
  if (!box.width || Math.abs(box.right - right) > 1 ||
      [...row.querySelectorAll('button')].some(item =>
        Math.abs(item.getBoundingClientRect().top - box.top) > 1))
    throw Error('Misaligned actions for ' + control.ariaLabel);
};
const checkDigest = (root, digest) => {
  const value = [...root.querySelectorAll('.ui-facts dd')]
    .find(node => node.innerText.trim() === digest);
  if (!value || !/^[a-f0-9]{64}$/.test(digest) ||
      value.scrollHeight > value.clientHeight + 1 || !value.clientHeight)
    throw Error('整包摘要缺失、截断或不可见');
  noOverflow(value);
};
const item = async id => (await (await fetch('/api/plugins')).json()).plugins
  .find(current => current.manifest.id === id);
const click = async (id, label) =>
  (await wait(() => rowAction(id, label), id + ' ' + label)).click();
const destination = path => document.querySelector('a[href="' + path + '"]');
const section = title => [...document.querySelectorAll('[aria-label=设置分区] button')]
  .find(node => node.textContent === title);
const body = title => document.querySelector('section[aria-label="' + title + '"]');
const selectSection = async title => {
  const nav = await wait(() => section(title), title + '分区');
  nav.click();
  return wait(() => nav.ariaCurrent === 'true' && body(title), title + '正文');
};
const openSettings = async name => {
  await click(name, name + ' 设置');
  await wait(() => subtab('设置')?.ariaSelected === 'true', name + ' 设置');
};
const backToList = async name => {
  button('返回已安装').click();
  await wait(() => installed(name) && !subtab('设置') &&
    document.activeElement === rowAction(name, name + ' 设置'), '返回并恢复焦点 ' + name);
};
const confirmPlugin = async name => {
  await click(name, '确认并启用');
  await wait(() => rowAction(name, '停用')?.checked, name + ' 已启用');
};
const page = async title => wait(() => heading(title) && !heading(title).closest('[inert]') &&
  heading(title), title);
if (!window.pluginAudit) {
  performance.setResourceTimingBufferSize(3000);
  const audit = window.pluginAudit = { inserts:[], activations:[], writes:[] };
  const inspect = element => {
    if (element.matches('iframe,style,script,synthetic-element') ||
        (element.matches('link[rel=stylesheet]') &&
         !new URL(element.href).pathname.startsWith('/console/assets/')))
      audit.inserts.push(element.localName);
  };
  new MutationObserver(records => {
    for (const {addedNodes} of records) for (const node of addedNodes) {
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      inspect(node);
      node.querySelectorAll('iframe,style,script,synthetic-element,link').forEach(inspect);
    }
  }).observe(document, { childList:true, subtree:true });
  const define = customElements.define.bind(customElements);
  customElements.define = (...args) => {
    audit.inserts.push('custom-element');
    return define(...args);
  };
  const original = window.fetch;
  window.fetch = async (input, options) => {
    const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
    const response = await original(input, options);
    if (path.startsWith('/api/plugins/') && path.endsWith('/activate')) {
      const body = await response.clone().json();
      const record = {path, status:response.status, keys:Object.keys(body).sort().join(),
        digest:body.package_sha256, cache:response.headers.get('Cache-Control')};
      audit.activations.push(record);
    } else if (path.startsWith('/api/plugins/')) {
      audit.writes.push(path);
    }
    return response;
  };
}
const audit = window.pluginAudit;
const noPayload = () => {
  const requests = performance.getEntriesByType('resource')
    .filter(entry => new URL(entry.name).pathname.startsWith('/plugins/'));
  if (requests.length || audit.inserts.length)
    throw Error('加载插件资源或插入自定义节点 ' + requests.length + ' ' + audit.inserts.join());
  for (const result of audit.activations) if (result.status === 200 &&
      (result.keys !== 'description,package_sha256' || result.cache !== 'no-store' ||
       !/^[a-f0-9]{64}$/.test(result.digest)))
    throw Error('激活接口返回了描述与整包摘要以外的数据或可缓存');
};
"""
)


def _panel(name: str) -> dict[str, object]:
    return {
        "id": "panel",
        "slot": "plugins",
        "title": f"{name} 观察",
        "sections": [{"type": "text", "text": f"{name} 面板"}],
    }


def _contributions(name: str) -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "panels": [_panel(name)],
        "routes": [
            {
                "id": "home",
                "path": f"/extensions/{name}/home",
                "template": "status",
                "title": f"{name} 扩展页",
                "sections": [
                    {"type": "text", "text": f"{name} 扩展内容"},
                    {
                        "type": "actions",
                        "items": [{"label": "管理扩展", "action": {"kind": "open_plugins"}}],
                    },
                ],
            }
        ],
        "navigation": [{"id": "home", "label": f"{name} 导航", "route": "home"}],
        "settings": [
            {
                "id": "settings",
                "label": f"{name} 设置",
                "sections": [{"type": "text", "text": f"{name} 设置内容"}],
            }
        ],
        "commands": [
            {
                "id": "command",
                "label": f"{name} 命令",
                "action": {"kind": "open_route", "route": "home"},
            }
        ],
    }


def _fingerprint(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def plugin_console_build(monkeypatch: pytest.MonkeyPatch) -> None:
    build = os.environ.get("AUREUS_PLUGIN_TEST_CONSOLE")
    if not build:
        pytest.skip("需要设置独立前端构建目录 AUREUS_PLUGIN_TEST_CONSOLE")
    console_root = Path(build)
    assert (console_root / "index.html").is_file()
    register_console_assets = web_server.register_console_assets

    def register_build(app: FastAPI, _root: Path) -> None:
        register_console_assets(app, console_root)

    monkeypatch.setattr(web_server, "register_console_assets", register_build)


def _write_package(
    plugins: Path,
    plugin_id: str,
    description: dict[str, object],
    *,
    allow_read: bool = False,
    legacy: str | None = None,
) -> Path:
    package = plugins / plugin_id
    package.mkdir(parents=True, exist_ok=True)
    entry = "entry.js" if legacy else "entry.json"
    (package / "manifest.json").write_text(
        json.dumps(
            {
                "id": plugin_id,
                "name": plugin_id,
                "version": "1.0.0",
                "apiVersion": "1",
                "compatibility": {"aureus": "*"},
                "ui": {
                    "entry": entry,
                    "host": legacy or "declarative",
                    "permissions": ["console.read"] if allow_read else [],
                },
            }
        ),
        encoding="utf-8",
    )
    (package / entry).write_text(
        "throw Error('legacy-payload')" if legacy else json.dumps(description, ensure_ascii=False),
        encoding="utf-8",
    )
    return package


@pytest.mark.parametrize("width", [375, 1440])
def test_builtin_distribution_example_opens_explicitly_in_browser(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    plugins = tmp_path / "plugins"
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fextensions%2Fwelcome-panel%2Fhome", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "总览")
        _evaluate(
            browser,
            """
if (location.pathname !== '/overview' || text('示例观察记录'))
  throw Error('登录不应回跳到已移除的独立扩展页或加载插件');
link('/plugins').click();
""",
        )
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
await wait(() => button('已安装')?.ariaSelected === 'true', '默认打开已安装列表');
const card = await wait(() => installed('官方只读示例'), '缺少官方插件');
noOverflow(card);
const toggle = card.querySelector('input[role=switch]');
if (!toggle?.disabled || !toggle.checked) throw Error('内置插件应启用且不可手动停用');
rightAligned(toggle.closest('label'));
if (!card.textContent.includes('内置只读') || samplePanel()) throw Error('内置状态不符');
const controls = [...card.querySelectorAll('button,input')].map(control => control.ariaLabel);
if (controls.sort().join() !== ['官方只读示例 设置','详情','停用'].sort().join())
  throw Error('内置插件使用了用户授权控制');
const listing = await (await fetch('/api/plugins')).json();
const builtin = listing.plugins.find(item => item.manifest.id === 'welcome-panel');
if (builtin?.source !== 'builtin' || !builtin.ui_compatible || audit.activations.length)
  throw Error('内置来源不符或提前启用');
await openSettings('官方只读示例');
await wait(sampleVisible, '官方发行描述未渲染');
if (audit.activations.length !== 1 || audit.activations[0].digest !== builtin.package_sha256)
  throw Error('未按一次明确打开激活内置描述');
noPayload();
await backToList('官方只读示例');
await wait(() => !samplePanel(), '官方插件未关闭');
const wiki = await wait(() => installed('梗百科'), '未列出梗百科');
noOverflow(wiki);
const manifest = listing.plugins.find(item => item.manifest.id === 'meme-wiki');
if (manifest?.backend_permissions?.join() !== 'schedule,meme-catalog' ||
    manifest.manifest.backend || !manifest.ui_compatible)
  throw Error('后端权限与入口未分离');
const originalFetch = window.fetch;
let release, releaseAfterDenial, attempts = 0, writes = 0;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname !== '/api/memes/catalog') return originalFetch(input, options);
  if (options?.method === 'PUT') {
    writes++;
    return Response.json({detail:'合成词库权限撤回'}, {status:403});
  }
  if (++attempts === 1) {
    const response = await originalFetch(input, options);
    if (response.status !== 404) throw Error('未复现独立合成服务的词库缺失');
    await new Promise(resolve => { release = resolve; });
    return response;
  }
  if (attempts === 3) return Response.json({detail:'词库访问已撤销'}, {status:403});
  if (attempts === 5) await new Promise(resolve => { releaseAfterDenial = resolve; });
  return Response.json({enabled:true, auto_update:false, source:'合成词库',
    count:7, version:'test-v1', updated_at:null, error:attempts === 2 ? '上游超时' : null});
};
rowAction('梗百科', '详情').click();
const ready = await wait(() => subtab('详情')?.ariaSelected === 'true' && button('返回已安装'),
  '直接打开详情');
if (!text('schedule') || !text('meme-catalog') || text('后端权限未知') || text('backend.py'))
  throw Error('未显示声明权限或泄漏后端入口');
const details = ready.closest('[role=tabpanel]');
checkDigest(details, manifest.package_sha256);
const wikiReadme = () => details.querySelector('.ui-markdown h4')?.innerText === '梗百科' &&
  details.querySelector('.ui-markdown p')?.innerText.includes('在聊天中查询网络梗的含义和出处。');
if (attempts || !wikiReadme() || !text('市场反馈')) throw Error('说明缺失或提前读取设置');
const links = details.querySelectorAll('[aria-label=已安装详情] a');
if (links.length !== 1 || links[0].href !== manifest.manifest.repository ||
    links[0].target !== '_blank' || !links[0].relList.contains('noopener') ||
    !links[0].relList.contains('noreferrer')) throw Error('仓库链接错误或未隔离');
subtab('设置').click();
await wait(() => release && subtab('设置')?.ariaSelected === 'true', '设置页开始读取词库');
const href = '/config?focus=heartbeat.chat_meme_lookup_enabled';
const settings = details.querySelector('a[href="' + href + '"]');
if (settings?.innerText !== '查询通用梗') throw Error('通用梗设置目的地有误');
await document.fonts.ready;
await Promise.all(details.getAnimations({subtree:true}).filter(animation =>
  animation.effect.getTiming().iterations === 1).map(a => a.finished.catch(() => {})));
const top = node => node.getBoundingClientRect().top;
const anchors = [ready, settings, details.querySelector('[aria-label=词库状态]')];
const offsets = anchors.map(top);
release();
const retry = await wait(() => findCornerNotice('bottom', '词库状态不可用') &&
  details.querySelector('button[aria-label=重试词库]'),
  '词库失败应在原位保留设置和重试入口');
if (details.innerText.includes('词库状态不可用')) throw Error('词库失败提示重复占位');
if (anchors.some((node, index) => !node.isConnected || Math.abs(top(node) - offsets[index]) > 1))
  throw Error('局部失败挤动了设置');
const reason = details.querySelector('button[aria-label=词库状态详情]');
if (!reason || text('Not Found')) throw Error('原始错误应收在详情中');
reason.click();
await wait(() => reason.popoverTargetElement?.matches(':popover-open') &&
  reason.popoverTargetElement.innerText.includes('Not Found'), '可查看原始词库错误');
reason.click();
retry.click();
await wait(() => text('合成词库') && !findCornerNotice('bottom', '词库状态不可用') &&
  findCornerNotice('bottom', '上游超时') && !reason.isConnected && !retry.isConnected &&
  button('立即更新'), '恢复词库后应清除旧错误详情和重试入口，单独显示上游更新错误');
rightAligned(button('立即更新'));
if (attempts !== 2 || !document.querySelector('#meme-catalog-enabled')?.checked ||
    document.querySelector('#meme-catalog-auto')?.checked !== false)
  throw Error('重读次数或词库状态有误');
document.querySelector('#meme-catalog-enabled').click();
await wait(() => findCornerNotice('bottom', '合成词库权限撤回') &&
  ![...details.querySelectorAll('dd')].some(node => node.innerText === '合成词库') &&
  !document.querySelector('#meme-catalog-enabled'), '词库撤权应清除旧数据与开关');
if (writes !== 1 || attempts !== 2 || !settings.isConnected || !section('梗百科'))
  throw Error('词库权限撤回不应重读或阻断插件操作');
button('重试词库').click();
await wait(() => findCornerNotice('bottom', '词库访问已撤销') &&
  !document.querySelector('#meme-catalog-enabled'), '词库读取被拒后不应暴露过期数据');
button('重试词库').click();
await wait(() => document.querySelector('#meme-catalog-enabled')?.checked &&
  !findCornerNotice('bottom', '词库访问已撤销') && !button('重试词库'), '恢复授权后清除提示');
if (writes !== 1 || attempts !== 4) throw Error('重读词库不应再次写入');
document.querySelector('#meme-catalog-enabled').click();
await wait(() => writes === 2 && findCornerNotice('bottom', '合成词库权限撤回') &&
  !document.querySelector('#meme-catalog-enabled'), '再次撤权应关闭设置');
subtab('详情').click();
await wait(() => wikiReadme() && !text('合成词库'), '切回插件详情');
checkDigest(details, manifest.package_sha256);
subtab('设置').click();
await wait(() => releaseAfterDenial && subtab('设置')?.ariaSelected === 'true',
  '切回设置后重查权限');
if (text('合成词库') || document.querySelector('#meme-catalog-enabled'))
  throw Error('切回设置不应恢复撤权前的词库');
releaseAfterDenial();
await wait(() => document.querySelector('#meme-catalog-enabled')?.checked && text('合成词库'),
  '重新授权后恢复词库设置');
if (writes !== 2 || attempts !== 5) throw Error('切回设置只应读取一次');
window.fetch = originalFetch;
const dictionary = '/extensions/meme-wiki/dictionary';
const wrapper = await selectSection('梗百科');
if (destination(dictionary) || location.pathname !== '/plugins' ||
    !wrapper.innerText.includes('上游词库') || !button('返回已安装'))
  throw Error('梗百科应在当前插件设置中定位');
if (audit.activations.map(entry => entry.path).join() !==
    '/api/plugins/welcome-panel/activate,/api/plugins/meme-wiki/activate,/api/plugins/meme-wiki/activate')
  throw Error('每次进入设置只应激活一次');
noPayload();
window.fetch = (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname === '/api/plugins')
    return Promise.resolve(Response.json({detail:'合成插件撤权'}, {status:403}));
  return originalFetch(input, options);
};
await refreshListing();
await wait(() => findCornerNotice('bottom', '合成插件撤权') && !wrapper.isConnected &&
  !installed('梗百科'),
  '插件列表权限撤回未关闭活动界面或清除清单');
window.fetch = originalFetch;
await refreshListing('重新读取');
await wait(() => rowAction('梗百科', '梗百科 设置'), '恢复插件列表权限');
if (section('梗百科') || destination(dictionary) ||
    audit.activations.length !== 3 || audit.writes.length)
  throw Error('未主动打开就重新激活或修改了包');
noPayload();
""",
        )
    assert not (plugins / "plugin-state.json").exists()


_AUTHOR_ID = "indie-shelf"


def _reading_list(*, revised: bool = False) -> dict[str, object]:
    items = [{"label": "已读", "value": "3 篇"}, {"label": "待阅读", "value": "5 篇"}]
    sections: list[dict[str, object]] = [{"type": "facts", "title": "本周阅读", "items": items}]
    if revised:
        items.append({"label": "增量更新", "binding": "incremental_updates"})
        sections.extend(
            [
                {
                    "type": "text",
                    "text": "<synthetic-element><style>合成文本</style></synthetic-element>"
                    + "甲" * 320,
                },
                {
                    "type": "actions",
                    "items": [{"label": "刷新状态", "action": {"kind": "refresh_status"}}],
                },
            ]
        )
    return {
        "schemaVersion": 1,
        "routes": [
            {
                "id": "notes",
                "path": f"/extensions/{_AUTHOR_ID}/notes",
                "template": "resource",
                "title": "阅读清单",
                "sections": sections,
            }
        ],
        "navigation": [{"id": "notes", "label": "阅读清单", "route": "notes"}],
    }


@pytest.mark.parametrize("width", [375, 1440])
def test_plugin_package_confirmation_activation_and_disable_in_browser(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    console = Path(os.environ["AUREUS_PLUGIN_TEST_CONSOLE"])
    original = _fingerprint(console)
    assert "build-manifest.json" in original
    plugins = tmp_path / "plugins"
    package = _write_package(plugins, _AUTHOR_ID, _reading_list())
    first = _fingerprint(package)
    assert set(first) == {"manifest.json", "entry.json"}

    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
(await wait(() => button('已安装'), '缺少已安装标签')).click();
const card = await wait(() => installed('indie-shelf'), '未找到合成插件');
const pending = (await (await fetch('/api/plugins')).json()).plugins
  .find(item => item.manifest.id === 'indie-shelf');
checkDigest(card, pending.package_sha256);
rowAction('indie-shelf', '详情').click();
await wait(() => text('indie-shelf') && button('返回已安装'), '未进入合成插件详情');
checkDigest(document.querySelector('[role=tabpanel]:not([hidden])'), pending.package_sha256);
const uninstall = button('卸载');
uninstall.focus();
if (document.activeElement !== uninstall) throw Error('无法聚焦卸载');
uninstall.click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '卸载确认');
checkDigest(dialog, pending.package_sha256);
const pair = () => [...dialog.querySelectorAll('.ui-dialog-actions > button')];
const [cancel, remove] = pair();
if (button('确认卸载') || !remove.disabled || cancel.disabled ||
    cancel.innerText.trim() !== '取消' || remove.innerText.trim() !== '确认' ||
    remove.ariaLabel !== '确认卸载' || remove.dataset.tooltip !== '确认卸载')
  throw Error('未勾选前仅能取消，保留明确的卸载说明');
const layout = () => pair().flatMap(node =>
  [node.offsetLeft, node.offsetTop, node.offsetWidth, node.offsetHeight]).join();
const beforeConsent = layout();
if (cancel.offsetWidth !== remove.offsetWidth || cancel.offsetTop !== remove.offsetTop ||
    cancel.offsetLeft + cancel.offsetWidth >= remove.offsetLeft)
  throw Error('卸载决策应同排、等宽、左取消右确认');
dialog.querySelector('input[type=checkbox]').click();
await wait(() => button('确认卸载'), '勾选后无法确认卸载');
if (button('确认卸载') !== remove || beforeConsent !== layout())
  throw Error('授权前后决策按钮位置或大小发生变化');
button('取消').click();
await wait(() => !dialog.open && document.activeElement === uninstall, '取消后未恢复焦点');
const allow = await wait(() => button('确认并启用'), '未找到确认按钮');
checkDepth(allow);
allow.click();
const path = '/extensions/indie-shelf/notes';
await wait(() => document.querySelector('input[aria-label=停用]:checked:enabled'), '已确认并启用');
if (audit.activations.length || destination(path)) throw Error('仅确认就注册扩展');
subtab('设置').click();
const nav = await wait(() => section('阅读清单'), '缺少注册分区');
if (location.pathname !== '/plugins' || destination(path) ||
    audit.activations[0]?.digest !== pending.package_sha256)
  throw Error('分区、摘要不匹配或未经明确操作自动跳转');
const reference = () => {
  const header = document.querySelector('[data-embedded-settings] .cfg-section-head h3');
  const style = getComputedStyle(header);
  return [style.fontSize, style.lineHeight, style.fontWeight, style.color].join();
};
await selectSection('插件管理');
const expected = reference();
nav.focus();
if (document.activeElement !== nav) throw Error('不能聚焦插件导航');
const view = await selectSection('阅读清单');
const panel = view.closest('[aria-label=设置项]');
if (!panel.getAnimations({subtree:true}).some(a =>
    a.effect.getKeyframes().some(frame => frame.opacity === '0')))
  throw Error('扩展分区没有继承切换动效');
await Promise.all(panel.getAnimations({subtree:true}).filter(a =>
  a.effect.getTiming().iterations === 1).map(a => a.finished.catch(() => {})));
const facts = view.querySelector('.ui-facts');
noOverflow(facts);
if (location.pathname !== '/plugins' || reference() !== expected ||
    [...facts.querySelectorAll('dt,dd')].map(node => node.innerText).join() !==
      '已读,3 篇,待阅读,5 篇')
  throw Error('页面布局、样式或信息顺序不符');
window.dispatchEvent(new StorageEvent('storage', {key:'aureus-theme', newValue:'dark'}));
await wait(() => reference() !== expected, '扩展标题不随主题变化');
const dark = reference();
await selectSection('插件管理');
if (reference() !== dark) throw Error('深色主题下扩展标题与宿主不符');
const back = button('返回已安装');
back.focus();
if (document.activeElement !== back) throw Error('无法聚焦返回操作');
await backToList('indie-shelf');
if (nav.isConnected || destination(path)) throw Error('关闭未退出扩展界面');
const saved = await item('indie-shelf');
if (!saved?.enabled || !saved.trusted || audit.writes.join() !== '/api/plugins/indie-shelf/confirm')
  throw Error('关闭界面意外停用或撤销信任');
await openSettings('indie-shelf');
await selectSection('阅读清单');
await backToList('indie-shelf');
if (section('阅读清单') || destination(path)) throw Error('重新打开后未关闭');
if (audit.activations.length !== 2) throw Error('每次打开只激活一次');
noPayload();
""",
        )
        assert _fingerprint(package) == first
        _write_package(plugins, _AUTHOR_ID, _reading_list(revised=True), allow_read=True)
        second = _fingerprint(package)
        assert set(second) == set(first) and second != first
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
const path = '/extensions/indie-shelf/notes';
const id = 'indie-shelf';
const changed = await item(id);
if (changed.enabled || changed.trusted || !changed.package_changed ||
    audit.activations[0].digest === changed.package_sha256)
  throw Error('同版本替换包沿用旧信任或摘要');
const before = audit.activations.length;
await openSettings(id);
await wait(() => audit.activations.length > before, '未核验变更前的摘要');
if (section('阅读清单') || destination(path) || audit.activations[before].status !== 409)
  throw Error('旧摘要仍可激活');
await backToList(id);
await refreshListing();
await wait(() => rowAction(id, '确认并启用'), '变更后未要求重新确认');
const card = installed(id);
checkDigest(card, changed.package_sha256);
if (!card.innerText.includes('console.read') || rowAction(id, '停用')?.checked)
  throw Error('权限变化未在确认前展示');
await confirmPlugin(id);
if (audit.activations.length !== before + 1) throw Error('重新确认后自动激活');
const saved = await item(id);
if (!saved.enabled || !saved.trusted || saved.package_sha256 !== changed.package_sha256)
  throw Error('未绑定新版本的许可');
const originalFetch = window.fetch;
let reads = 0, release;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname !== '/api/status') return originalFetch(input, options);
  const attempt = ++reads;
  if (attempt === 1) await new Promise(resolve => { release = resolve; });
  if (attempt === 2) return Response.json({detail:'合成读取错误'}, {status:500});
  return Response.json({incremental_updates:attempt === 1 ? undefined : attempt === 3,
    extra:'不得投影的合成字段'});
};
await openSettings(id);
await wait(() => release && section('阅读清单'), '状态等待期间未显示分区');
const view = await selectSection('阅读清单');
const reading = () => [...view.querySelectorAll('dt')]
  .find(dt => dt.textContent === '增量更新')?.nextElementSibling.innerText;
const refreshStatus = view.querySelector('button[aria-label="刷新状态"]');
if (reading() !== '读取中…' || !refreshStatus?.disabled || button('刷新状态'))
  throw Error('读取时应保留禁用的刷新操作');
release();
await wait(() => reading() === '不可用' && button('刷新状态') === refreshStatus,
  '缺少字段应显示不可用');
checkDepth(refreshStatus);
button('刷新状态').click();
(await wait(() => reading().includes('读取失败') && button('重试'), '读取失败可重试')).click();
await wait(() => reading() === '开启', '重试后未恢复');
button('刷新状态').click();
await wait(() => reading() === '关闭', '刷新后未显示新值');
if (reads !== 4 || text('不得投影的合成字段') ||
    !text('<synthetic-element><style>合成文本</style></synthetic-element>' + '甲'.repeat(320)))
  throw Error('额外读取、泄漏无关字段或误处理字面量');
noOverflow(view);
noPayload();
window.fetch = originalFetch;
const manager = await selectSection('插件管理');
manager.querySelector('input[aria-label=停用]').click();
await wait(() => !destination(path) && !section('阅读清单') &&
  document.querySelector('input[aria-label=启用]:enabled'), '停用未移除导航');
const disabled = await item(id);
if (disabled.enabled || !disabled.trusted) throw Error('停用未保留信任或仍然启用');
await backToList(id);
await click(id, '启用');
await wait(() => rowAction(id, '停用')?.checked, '重新启用');
await openSettings(id);
await wait(() => section('阅读清单'), '启用后未恢复导航');
noPayload();
""",
        )
        assert _fingerprint(package) == second
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
await selectSection('插件管理');
button('卸载').click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '卸载确认');
dialog.querySelector('input[type=checkbox]').click();
(await wait(() => button('确认卸载'), '确认卸载按钮')).click();
await wait(() => !dialog.open && installed('官方只读示例') && !installed('indie-shelf') &&
  !section('阅读清单') &&
  !destination('/extensions/indie-shelf/notes'), '卸载后仍有插件或导航');
if (await item('indie-shelf')) throw Error('清单仍包含已卸载插件');
noPayload();
""",
        )
    assert not package.exists()
    assert _fingerprint(console) == original


_MARKET = """
const marketFetch = window.fetch;
const digest = 'abcdef01'.repeat(8);
const version = {version:'1.2.3', compatibility:{aureus:'*'},
  permissions:{ui:['console.read'], backend:['storage','schedule']}, package_sha256:digest,
  download_url:'/synthetic.zip', size:512, compatible:true};
const item = {id:'synthetic', name:'合成市场条目', source:'official',
  summary:'合成长说明'.repeat(30), versions:[version], installed:null, update_available:false,
  latest_version:version.version, latest_package_sha256:digest};
window.market = {reads:0, writes:[], fail:true};
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/marketplace') {
    market.reads++;
    if (market.fail) return Response.json({detail:'合成目录错误'}, {status:500});
    return Response.json({configured:true, plugins:[item]});
  }
  if (path === '/api/marketplace/synthetic/install') {
    market.writes.push(JSON.parse(options.body));
    return Response.json({detail:'合成整包不匹配'}, {status:409});
  }
  return marketFetch(input, options);
};
"""


@pytest.mark.parametrize("width", [375, 1440])
def test_market_permissions_failure_and_renewed_confirmation(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=_MARKET)
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
button('市场').click();
const firstRetry = await wait(() => findCornerNotice('bottom', '合成目录错误') &&
  button('重新读取'), '首次读取失败未提示');
market.fail = false;
firstRetry.click();
const entry = await wait(() => document.querySelector('[aria-label=插件市场] > li'),
  '市场未显示条目');
noOverflow(entry);
if (entry.innerText.includes('官方索引') || document.body.innerText.split('官方索引').length !== 2)
  throw Error('官方来源仅在市场列表标一次');
const permissions = root => {
  const rows = [...root.querySelectorAll('dd')].map(node => node.innerText);
  const backend = rows.find(value => value.includes('storage'));
  if (!rows.some(value => value.includes('console.read')) ||
      !backend?.includes('schedule') || backend.split('\\n').length !== 2 ||
      root.innerText.includes('后端权限未知'))
    throw Error('市场未按组列出界面和后端权限');
};
permissions(entry);
rightAligned(button('安装'));
button('详情').click();
const details = await wait(() => document.querySelector('[aria-label=市场详情]'), '市场详情');
checkDigest(details, 'abcdef01'.repeat(8));
if (!details.innerText.includes('官方索引')) throw Error('市场详情缺少官方来源');
permissions(details);
const install = button('安装 v1.2.3');
const open = async () => {
  install.focus();
  if (document.activeElement !== install) throw Error('无法聚焦安装');
  install.click();
  const dialog = await wait(() => document.querySelector('dialog[open]'), '安装确认');
  checkDigest(dialog, 'abcdef01'.repeat(8));
  if (!dialog.innerText.includes('官方索引')) throw Error('安装确认缺少官方来源');
  permissions(dialog);
  const consent = dialog.querySelector('input[type=checkbox]');
  if (consent.checked || button('确认安装') || findCornerNotice('bottom', '合成整包不匹配'))
    throw Error('未明确授权或沿用上次确认状态');
  return {dialog, consent};
};
const {dialog, consent} = await open();
if (market.writes.length) throw Error('查看权限时已写入');
consent.click();
const confirm = await wait(() => button('确认安装'), '勾选后无法确认');
await Promise.all(dialog.getAnimations().map(animation => animation.finished));
const position = () => [consent, confirm].flatMap(node => {
  const {x,y} = node.getBoundingClientRect();
  return [x,y];
}).join();
const beforeFailure = position();
confirm.click();
await wait(() => findCornerNotice('bottom', '合成整包不匹配'), '安装失败未在右下角提示');
if (position() !== beforeFailure || dialog.querySelector('.ui-region-feedback'))
  throw Error('安装失败后弹窗占位或按钮移动');
const request = market.writes[0];
if (!dialog.open || market.writes.length !== 1 || request.version !== '1.2.3' ||
    request.package_sha256 !== 'abcdef01'.repeat(8))
  throw Error('安装失败退出确认或提交版本与摘要不符');
button('取消').click();
await wait(() => !dialog.open && !install.disabled, '失败后取消返回详情');
await open(); button('取消').click();
await wait(() => document.activeElement === install, '取消后未恢复焦点');
const reads = market.reads;
market.fail = true;
document.querySelector('button[aria-label=刷新市场]').click();
const retry = await wait(() => findCornerNotice('bottom', '列表刷新失败') &&
  document.querySelector('button[aria-label=重新读取]'), '刷新失败未标记旧数据');
if (market.reads !== reads + 1 || !details.isConnected || !install.disabled)
  throw Error('失败后丢失详情或允许安装过期版本');
market.fail = false;
retry.click();
await wait(() => !install.disabled && !findCornerNotice('bottom', '列表刷新失败'),
  '恢复后无法继续核对');
if (market.writes.length !== 1) throw Error('重读意外重新安装');
""",
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_installed_filters_adapter_and_update_confirmation(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    plugins = tmp_path / "plugins"
    package = _write_package(plugins, "synthetic", _contributions("synthetic"))
    columns = 24
    Image.new("RGB", (640, 360), "#876b12").save(package / "cover.png")
    (package / "README.md").write_text(
        "# 使用说明\n\n请 **先阅读**。\n\n> 提示\n\n- 启用\n- 配置\n\n"
        "<synthetic-element>说明</synthetic-element>\n\n"
        "[项目说明](https://readme.invalid/page)\n\n![示意图](./cover.png)\n\n"
        "[危险链接](javascript:void(0)) ![危险图片](javascript:void(0))\n\n"
        f"```\n{'x' * 320}\n```\n\n"
        f"|{'标题|' * columns}\n|{'---|' * columns}\n|{'内容|' * columns}\n",
        encoding="utf-8",
    )
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=_MARKET
            + """
const original = window.fetch;
market.fail = false;
market.backend = 'starting';
market.switches = [];
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/snowluma') {
    if (options?.method === 'PUT') market.switches.push(JSON.parse(options.body).enabled);
    const enabled = market.switches.at(-1) ?? false;
    return Response.json({enabled, running:enabled, console_url:'https://example.org/',
      message:'合成适配器', restart_required:false});
  }
  if (path === '/api/plugins' || path === '/api/marketplace') {
    const listing = await (await marketFetch('/api/plugins')).json();
    const local = listing.plugins.find(entry => entry.manifest.id === 'synthetic');
    Object.assign(local, {enabled:true, trusted:true, backend_state:market.backend});
    if (path === '/api/plugins') return Response.json(listing);
    item.installed = {...local, error:null};
    item.update_available = true;
  }
  return original(input, options);
};
""",
        )
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
const summary = () => document.querySelector('[aria-label=插件状态概览]');
const count = () => summary()?.querySelectorAll('.ui-status-strip > *').length;
const id = 'synthetic';
const update = '更新到 v1.2.3';
await wait(() => count() === 4 && rowAction(id, update) &&
  rowAction('SnowLuma', '启用 SnowLuma'), '适配器与插件共用清单和概览');
if (!installed(id).innerText.includes('加载中') || !summary().innerText.includes('加载中 1'))
  throw Error('启用等同于加载成功');
noOverflow(summary());
for (const [status, label] of [['failed','启动失败'], ['running','加载成功']]) {
  market.backend = status;
  await refreshListing();
  await wait(() => installed(id)?.innerText.includes(label) && rowAction(id, update), label);
  if (status === 'failed' && !summary().innerText.includes('启动失败 1'))
    throw Error('未统计启动错误');
}
const filters = async () => {
  button('更多筛选').click();
  return wait(() => document.querySelector('dialog[open] select'), '更多筛选');
};
const filterBy = async (field, value) => {
  await filters();
  const select = [...document.querySelectorAll('dialog[open] select')]
    .find(node => node.labels[0]?.textContent === field);
  select.value = [...select.options].find(option => option.textContent === value).value;
  select.dispatchEvent(new Event('change', {bubbles:true}));
  button('完成').click();
  await wait(() => !document.querySelector('dialog[open]'), '关闭筛选对话框');
};
const clearFilters = async () => {
  await filters();
  button('清除筛选').click();
  await wait(() => count() === 4 && search().value === '' &&
    !document.querySelector('dialog[open]'), '清除全部筛选');
};
const search = () => document.querySelector('input[aria-label=搜索插件]');
await filterBy('状态', '加载成功');
await wait(() => count() === 1 && installed(id) && !installed('SnowLuma'), '仅显示加载成功的插件');
await filterBy('分类', '适配器');
await wait(() => !summary() && text('没有符合筛选条件的插件'), '未启用的适配器不符合状态条件');
await clearFilters();
Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(search(), 'SNOW');
search().dispatchEvent(new Event('input', {bubbles:true}));
await wait(() => count() === 1 && installed('SnowLuma') && !installed(id), '搜索适配器');
await click('SnowLuma', 'SnowLuma 设置');
await wait(() => subtab('设置')?.ariaSelected === 'true' && text('合成适配器'), '适配器设置');
if (button('卸载') || market.switches.length) throw Error('适配器被当作可卸载包或自动启动');
const toggle = document.querySelector('input[aria-label="启用 SnowLuma"]');
toggle.click();
await wait(() => toggle.checked && !toggle.disabled, '开启合成适配器');
if (market.switches.join() !== 'true' || text('打开 SnowLuma 控制台'))
  throw Error('重复写入或暴露非本机控制台');
button('返回已安装').click();
await wait(() => search()?.value === 'SNOW' && count() === 1 &&
  rowAction('SnowLuma','启用 SnowLuma')?.checked, '返回后保留筛选和适配器状态');
await filterBy('分类', '通用扩展');
await wait(() => text('没有符合筛选条件的插件'), '叠加分类后应无匹配项');
await clearFilters();
document.querySelector('input[aria-label=有更新]').click();
await wait(() => count() === 1 && rowAction(id, update) && !installed('SnowLuma'), '只看有更新');
if (audit.activations.length) throw Error('进入插件设置前自动激活');
await openSettings(id);
// 合成清单显示已启用，服务端保留未确认状态，设置页必须服从激活结果。
await wait(() => body('插件管理') && text('插件尚未由维护员确认') &&
  audit.activations.length === 1, '未显示服务端拒绝激活的原因');
subtab('设置').focus();
subtab('设置').dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight', bubbles:true}));
await wait(() => subtab('详情')?.ariaSelected === 'true' &&
  document.activeElement === subtab('详情') &&
  text('<synthetic-element>说明</synthetic-element>'), '键盘查看 README');
if (document.querySelector('synthetic-element') || text('打开 GitHub 仓库') ||
    audit.activations.length !== 1 || audit.activations[0].status !== 409 ||
    audit.writes.length) throw Error('重复激活、伪造链接或执行说明');
const readme = document.querySelector('.ui-markdown');
if (readme?.querySelector('h4')?.textContent !== '使用说明' ||
    readme.querySelector('strong')?.textContent !== '先阅读' ||
    !readme.querySelector('blockquote')?.innerText.includes('提示') ||
    readme.querySelectorAll('ul > li').length !== 2 ||
    !readme.querySelector('pre > code')?.textContent.includes('x'.repeat(320)) ||
    readme.querySelectorAll('table th').length !== 24 ||
    readme.querySelectorAll('table td').length !== 24)
  throw Error('README 缺少标题、强调、引用、列表、代码或表格');
const anchor = readme.querySelector('a');
if (anchor?.href !== 'https://readme.invalid/page' || anchor.innerText !== '项目说明' ||
    anchor.target !== '_blank' || !anchor.relList.contains('noopener') ||
    !anchor.relList.contains('noreferrer') || readme.querySelectorAll('[href]').length !== 1 ||
    readme.querySelectorAll('[src]').length !== 1 ||
    readme.querySelector('iframe, script, a button, button a, dialog') ||
    !readme.innerText.includes('危险链接') || !readme.innerText.includes('危险图片'))
  throw Error('README 链接、危险资源的说明文字或隔离方式错误');
const image = readme.querySelector('img[alt=示意图]');
const trigger = image?.closest('button');
if (!trigger || image.loading !== 'lazy' || image.referrerPolicy !== 'no-referrer' ||
    new URL(image.src).origin !== location.origin ||
    new URL(image.src).pathname !== '/api/plugins/synthetic/readme-image')
  throw Error('包内图片未通过本机图片接口延迟加载');
image.scrollIntoView({block:'center'});
await wait(() => image.naturalWidth === 640 && image.clientWidth > 0, '加载 README 缩略图');
await document.fonts.ready;
noOverflow(image);
trigger.focus();
trigger.click();
const preview = await wait(() => document.querySelector('dialog:modal .ui-media-canvas img'),
  '打开 README 图片预览');
await wait(() => preview.naturalWidth === 640 && preview.clientWidth > 0, '显示原图');
if (preview.src !== image.src || !button('关闭图片预览') || readme.contains(preview))
  throw Error('图片预览地址、关闭入口或弹窗位置错误');
noOverflow(preview);
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Escape",
                code="Escape",
                windowsVirtualKeyCode=27,
            )
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
const id = 'synthetic';
const update = '更新到 v1.2.3';
const readme = document.querySelector('.ui-markdown');
const image = () => readme.querySelector('img[alt=示意图]');
await wait(() => !document.querySelector('dialog[open]') &&
  document.activeElement === image()?.closest('button'),
  '关闭图片预览后焦点返回缩略图');
image().dispatchEvent(new Event('error'));
const retry = await wait(() => !image() && readme.innerText.includes('示意图') &&
  button('重试图片'), '加载失败后保留替代文字并允许重试');
retry.click();
await wait(() => image()?.naturalWidth === 640 && !button('重试图片'), '重试后恢复缩略图');
for (const region of [readme.querySelector('pre'), readme.querySelector('table').parentElement]) {
  region.focus({preventScroll:true});
  if (!region.ariaLabel || region.tabIndex !== 0 || document.activeElement !== region ||
      region.scrollWidth <= region.clientWidth ||
      !['auto','scroll'].includes(getComputedStyle(region).overflowX))
    throw Error('长代码或宽表格缺少可用键盘访问的局部滚动区');
}
noPayload();
button('返回已安装').click();
await click(id, update);
const dialog = await wait(() => document.querySelector('dialog[open]'), '更新权限确认');
checkDigest(dialog, 'abcdef01'.repeat(8));
if (button('确认更新') || market.writes.length || !dialog.innerText.includes('storage'))
  throw Error('更新未经权限核对');
dialog.querySelector('input[type=checkbox]').click();
(await wait(() => button('确认更新'), '明确授权后允许更新')).click();
await wait(() => findCornerNotice('bottom', '合成整包不匹配'), '更新失败提示');
if (!dialog.open || market.writes.length !== 1 || market.writes[0].version !== '1.2.3' ||
    market.writes[0].package_sha256 !== 'abcdef01'.repeat(8)) throw Error('更新提交内容错误');
if (performance.getEntriesByType('resource').some(entry =>
    new URL(entry.name).hostname === 'readme.invalid')) throw Error('README 发起外部请求');
""",
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_readme_directory_jumps_stay_in_plugin_details(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    plugins = tmp_path / "plugins"
    package = _write_package(plugins, "guide", _contributions("guide"))
    body = "合成正文。\n\n" * 40
    (package / "README.md").write_text(
        "[第一节](#目录标题) [第二节](./README.md#目录标题-1)\n\n"
        "[缺失章节](#未收录) [控制台标题](#plugins-title)\n\n"
        "[站外说明](https://readme.invalid/page#intro)\n\n"
        f"{body}## 目录标题\n\n{body}## 目录标题\n\n{body}",
        encoding="utf-8",
    )
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        point = _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
await click('guide', '详情');
const readme = await wait(() => document.querySelector('.ui-markdown'), '打开说明');
await document.fonts.ready;
const controls = [...readme.querySelectorAll('a, button, [role=link], [role=button]')];
const entry = label => controls.find(node => node.textContent.trim() === label);
const external = entry('站外说明');
if (external?.href !== 'https://readme.invalid/page#intro' || external.target !== '_blank' ||
    !external.relList.contains('noopener') || !external.relList.contains('noreferrer'))
  throw Error('带片段的站外地址未保留安全外链');
if (!document.getElementById('plugins-title') || !readme.innerText.includes('缺失章节') ||
    !readme.innerText.includes('控制台标题') || entry('缺失章节') || entry('控制台标题'))
  throw Error('未命中的目录项应保留文字，不能指向控制台元素');
const titles = [...readme.querySelectorAll('h1,h2,h3,h4,h5,h6')]
  .filter(node => node.textContent === '目录标题');
const first = entry('第一节'), second = entry('第二节');
if (!first || !second || titles.length !== 2) throw Error('重名标题或目录项缺失');
let reader = readme;
while (reader && !(reader.scrollHeight > reader.clientHeight &&
       ['auto', 'scroll'].includes(getComputedStyle(reader).overflowY)))
  reader = reader.parentElement;
if (!reader) throw Error('长说明没有可滚动的阅读区域');
const address = location.href, lengthBefore = history.length;
window.checkJump = async index => {
  const title = titles[index];
  let previous, stable = 0;
  await wait(() => {
    stable = previous === reader.scrollTop ? stable + 1 : 0;
    previous = reader.scrollTop;
    const area = reader.getBoundingClientRect(), box = title.getBoundingClientRect();
    return stable >= 3 && document.activeElement === title && box.top >= area.top + 28 &&
      box.bottom <= area.bottom && box.height > 0;
  }, '目录应滚动并聚焦第 ' + (index + 1) + ' 个标题，避开顶部渐隐');
  if (location.href !== address || history.length !== lengthBefore ||
      subtab('详情')?.ariaSelected !== 'true' || !readme.isConnected)
    throw Error('目录跳转改变了控制台地址、历史或者当前详情');
};
const prepareJump = (node, target) => {
  node.scrollIntoView({block:'center', behavior:'instant'});
  if (target.getBoundingClientRect().top <= reader.getBoundingClientRect().bottom)
    throw Error('目标已在视口中，未覆盖长距离定位');
  const box = node.getBoundingClientRect();
  return {x:box.left + box.width / 2, y:box.top + box.height / 2};
};
window.focusSecond = () => {
  prepareJump(second, titles[1]);
  second.focus();
  if (document.activeElement !== second || second.tabIndex < 0)
    throw Error('同文件目录无法通过键盘访问');
};
return prepareJump(first, titles[0]);
""",
        )
        assert isinstance(point, dict)
        for event in ("mousePressed", "mouseReleased"):
            browser.command(
                "Input.dispatchMouseEvent", type=event, button="left", clickCount=1, **point
            )
        _evaluate(browser, "await window.checkJump(0); window.focusSecond();")
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Enter",
                code="Enter",
                windowsVirtualKeyCode=13,
                **({"text": "\r"} if event == "keyDown" else {}),
            )
        _evaluate(
            browser,
            """
await window.checkJump(1);
if (performance.getEntriesByType('resource').some(entry =>
    new URL(entry.name).hostname === 'readme.invalid')) throw Error('请求了站外地址');
""",
        )
        pages = browser.command("Target.getTargets")["targetInfos"]
        assert sum(target["type"] == "page" for target in pages) == 1, "目录打开了新标签"


@pytest.mark.parametrize("failure", ["stale", "invalid"])
def test_failing_plugin_isolated_from_other_contributions(
    tmp_path: Path, plugin_console_build: None, failure: str
) -> None:
    plugins = tmp_path / "plugins"
    for name in ("good", "bad"):
        _write_package(plugins, name, _contributions(name))

    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + f"const fault = {json.dumps(failure)};"
            + """
button('已安装').click();
await confirmPlugin('good');
await openSettings('good');
await wait(() => text('good 设置内容') && section('插件命令'), '良好插件贡献');
await selectSection('good 观察');
if (!text('good 面板')) throw Error('良好插件面板缺失');
await backToList('good');
await confirmPlugin('bad');
const original = window.fetch;
window.fetch = async (input, options) => {
  const response = await original(input, options);
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path !== '/api/plugins/bad/activate') return response;
  const payload = await response.json();
  if (fault === 'stale') payload.entry_url = '/plugins/bad/' + payload.package_sha256 + '/entry.js';
  else payload.description.panels[0].style = 'forbidden-value';
  return Response.json(payload);
};
await openSettings('bad');
const expected = fault === 'stale' ? '激活响应' : 'panels';
await wait(() => body('插件管理')?.querySelector('[role=alert]')?.innerText.includes(expected) &&
  button('返回已安装'), '故障信息或返回入口缺失');
const failed = await item('bad');
if (!failed.enabled || !failed.trusted || audit.writes.some(path => path.endsWith('/enabled')) ||
    !document.querySelector('input[aria-label=停用]:checked'))
  throw Error('界面错误不应停用独立后端');
if (destination('/extensions/bad/home') || section('bad 观察') || section('插件命令') ||
    section('bad 设置') || section('good 观察') || text('forbidden-value'))
  throw Error('坏插件部分注册、跨包显示或回显错误内容');
await backToList('bad');
await openSettings('good');
await wait(() => text('good 设置内容') && section('good 扩展页'), '故障后无法重新加载良好插件');
if (section('bad 设置') || destination('/extensions/good/home'))
  throw Error('良好插件混入其他包或进入主导航');
const command = await selectSection('插件命令');
const invoke = button('good 命令');
if (!command.contains(invoke) || !invoke.matches('button.ui-btn'))
  throw Error('打开分区命令未使用共享按钮');
invoke.focus();
if (document.activeElement !== invoke) throw Error('命令焦点失效');
""",
        )
        for event in ("keyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event,
                key="Enter",
                code="Enter",
                windowsVirtualKeyCode=13,
                text="\r" if event == "keyDown" else "",
            )
        _evaluate(
            browser,
            """
await wait(() => location.pathname === '/plugins' &&
  document.querySelector('[aria-label=设置分区] [aria-current=true]')?.textContent ===
    'good 扩展页' &&
  text('good 扩展内容'), '命令没有在当前设置中打开本包分区');
button('管理扩展').click();
await wait(() => location.pathname === '/plugins' && heading('插件') &&
  document.querySelector('[aria-label="good 设置"]') && !text('good 扩展内容'), '操作返回插件页');
link('/config').click();
await wait(() => heading('设置'), '宿主设置页');
if (text('good 设置内容') || text('bad 设置内容')) throw Error('插件设置泄漏到宿主设置');
link('/overview').click();
await wait(() => heading('总览'), '核心原页面');
if ((await fetch('/api/status')).status !== 200) throw Error('登录状态损坏');
link('/plugins').click();
""",
        )
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
button('已安装').click();
await click('good', '停用');
await wait(() => rowAction('good', '启用'), '停用后恢复启用入口');
const count = audit.activations.length;
await openSettings('good');
if (section('good 扩展页') || section('插件命令') || section('good 观察') ||
    audit.activations.length !== count) throw Error('停用贡献未清除');
link('/config').click();
await page('设置');
if (text('good 设置内容')) throw Error('停用插件设置仍存在');
const removedRoute = await fetch('/extensions/good/home');
if (removedRoute.status !== 200) throw Error('扩展浏览器刷新入口未注册');
noPayload();
""",
        )
        _navigate(browser, "/extensions/good/home")
        _wait_head(browser, "找不到这个页面")


def test_changed_description_and_legacy_packages_never_register_or_read(
    tmp_path: Path, plugin_console_build: None
) -> None:
    plugins = tmp_path / "plugins"
    package = _write_package(plugins, _AUTHOR_ID, _reading_list())
    legacy = [
        _write_package(plugins, f"{host}-book", {}, legacy=host) for host in ("react", "iframe")
    ]
    conflict = _write_package(plugins, "welcome-panel", _contributions("welcome-panel"))
    expected = {path: _fingerprint(path) for path in [*legacy, conflict]}
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1120, 800) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
button('已安装').click();
await wait(() => text('内置只读插件冲突'), '未报告内置包身份冲突');
await openSettings('官方只读示例');
await wait(() => sampleVisible() && !text('welcome-panel 面板'), '冲突替换了官方面板');
await backToList('官方只读示例');
await confirmPlugin('indie-shelf');
await openSettings('indie-shelf');
await selectSection('阅读清单');
const original = window.fetch;
window.readCount = 0;
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/status') window.readCount++;
  return original(input, options);
};
window.verifyRejected = async (id, reason) => {
  const before = await item(id);
  if (before.ui_compatible || !before.compatible || !before.ui_error.includes(reason) ||
      before.trusted || before.enabled) throw Error(id + ' 兼容性或旧权限错误');
  const card = await wait(() => installed(id)?.innerText.includes(reason) &&
    rowAction(id, '确认并启用') && installed(id), '需要明确核对变更和兼容性 ' + id);
  checkDigest(card, before.package_sha256);
  if (rowAction(id, '停用')?.checked) throw Error('不兼容包错误启用');
  const count = audit.activations.length;
  await click(id, '确认并启用');
  await wait(() => installed(id)?.innerText.includes('已确认') &&
    !rowAction(id, '确认并启用'), '核实后端独立启用 ' + id);
  const current = await item(id);
  if (!current.enabled || !current.trusted || current.package_sha256 !== before.package_sha256 ||
      !installed(id).innerText.includes(reason) || !rowAction(id, '停用')?.checked ||
      audit.activations.length !== count) throw Error('授权后界面不兼容信息丢失或自动激活');
  await openSettings(id);
  if (!body('插件管理')?.innerText.includes(reason) || section('阅读清单') ||
      audit.activations.length !== count) throw Error('进入设置时激活不兼容界面');
  await backToList(id);
  const response = await fetch('/api/plugins/' + id + '/activate', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({
      manifest_version:current.manifest_version, source:current.source,
      package_sha256:current.package_sha256,
    }),
  });
  const {detail} = await response.json();
  if (response.status !== 409 || !detail.includes(id) || !detail.includes(reason) ||
      detail.includes('style-marker') || text('style-marker'))
    throw Error('接口冲突提示未定位包、字段或回显原值');
  await openSettings('官方只读示例');
  await wait(sampleVisible, '拒绝错误插件后正常面板不可用');
  if (window.readCount || section('阅读清单') || destination('/extensions/indie-shelf/notes'))
    throw Error('拒绝前读取了状态或干扰了其他扩展');
  await backToList('官方只读示例');
  noPayload();
};
""",
        )
        for entry, reason in [
            (_reading_list(revised=True), "console.read"),
            ({**_reading_list(), "style": "style-marker"}, "ui.entry"),
        ]:
            _write_package(plugins, _AUTHOR_ID, entry)
            before = _fingerprint(package)
            _evaluate(
                browser,
                _CHECK_INSTALLED
                + f"""
await refreshListing();
await wait(() => !section('阅读清单') && !destination('/extensions/indie-shelf/notes'),
  '更新清单后未撤回旧贡献');
if (subtab('设置')) await backToList('indie-shelf');
await window.verifyRejected('indie-shelf', {json.dumps(reason)});
""",
            )
            assert _fingerprint(package) == before
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
for (const host of ['react', 'iframe'])
  await window.verifyRejected(host + '-book', '此插件界面需要适配');
link('/overview').click();
await page('总览');
noPayload();
""",
        )
        _navigate(browser, "/plugins")
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
button('已安装').click();
for (const host of ['react', 'iframe']) {
  const id = host + '-book';
  const row = await wait(() => installed(id), '刷新后保留旧包');
  if (!row.innerText.includes('此插件界面需要适配') || !row.innerText.includes('已确认') ||
      !rowAction(id, '停用')?.checked) throw Error('刷新后旧包未保留确认');
  await openSettings(id);
  if (!body('插件管理')?.innerText.includes('此插件界面需要适配')) throw Error('适配提示缺失');
  await backToList(id);
}
if (audit.activations.length || samplePanel()) throw Error('刷新后自动激活');
noPayload();
""",
        )
    for path, contents in expected.items():
        assert _fingerprint(path) == contents


def test_permission_loss_and_logout_cancel_bound_status_read(
    tmp_path: Path, plugin_console_build: None
) -> None:
    plugins = tmp_path / "plugins"
    _write_package(plugins, _AUTHOR_ID, _reading_list(revised=True), allow_read=True)
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, 1280, 800) as browser,
    ):
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
const id = 'indie-shelf';
const path = '/extensions/indie-shelf/notes';
button('已安装').click();
await openSettings('官方只读示例');
await wait(sampleVisible, '正常面板');
await backToList('官方只读示例');
await confirmPlugin(id);
const original = window.fetch;
let signal, release, reads = 0;
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (url.pathname !== '/api/status') return original(input, options);
  if (++reads === 1) return Response.json({detail:'合成撤权'}, {status:403});
  signal = options.signal;
  await new Promise(resolve => { release = resolve; });
  return Response.json({incremental_updates:true});
};
await openSettings(id);
await wait(() => text('无权读取控制台运行状态') && body('插件管理') &&
  !section('阅读清单') && !destination(path), '状态撤权后应清除贡献');
if (!(await item(id)).enabled) throw Error('误停用包');
await backToList(id);
await openSettings('官方只读示例');
await wait(sampleVisible, '撤权不应影响其他面板');
await backToList('官方只读示例');
await openSettings(id);
await wait(() => release && section('阅读清单'), '等待中的读取');
window.fetch = original;
audit.beforeLogout = audit.activations.length;
button('退出登录').click();
await wait(() => heading('登录 Aureus') && signal?.aborted, '退出未取消读取');
release();
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
if (reads !== 2 || destination(path) || samplePanel() || text('阅读清单'))
  throw Error('旧会话在退出后重新发布');
noPayload();
""",
        )
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
button('已安装').click();
await wait(() => rowAction('indie-shelf', '停用')?.checked, '新会话保留授权且未自动打开');
if (samplePanel() || section('阅读清单') || audit.activations.length !== audit.beforeLogout ||
    destination('/extensions/indie-shelf/notes'))
  throw Error('新会话继承旧贡献');
noPayload();
""",
        )


@pytest.mark.parametrize("width", [375, 1280])
def test_plugin_write_and_reread_have_separate_receipts(
    tmp_path: Path, plugin_console_build: None, width: int
) -> None:
    plugins = tmp_path / "plugins"
    _write_package(plugins, "receipt-check", _contributions("receipt-check"))
    with (
        _console_service(tmp_path, ready_password=True, plugins_dir=plugins) as service,
        _console_browser(tmp_path / "browser", service.origin, width, 844) as browser,
    ):
        _set_motion_preference(browser, reduced=True)
        _navigate(browser, "/auth?next=%2Fplugins", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "插件")
        _evaluate(
            browser,
            _CHECK_INSTALLED
            + """
(await wait(() => button('已安装'), '缺少已安装标签')).click();
const name = 'receipt-check';
const confirm = await wait(() => rowAction(name, '确认并启用'), '未看到本地合成包');
const originalFetch = window.fetch;
let reads = 0;
const writes = [];
let removed = false;
window.fetch = async (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.href).pathname;
  if (path === '/api/plugins') {
    if (++reads % 2 === 1) return Response.json({detail:'清单暂时离线'}, {status:503});
    if (removed) return Response.json({plugins:[], errors:[]});
  }
  if (path === '/api/plugins/receipt-check/confirm') {
    writes.push('confirm');
    return Response.json({detail:'合成授权失败'}, {status:409});
  }
  if (path === '/api/marketplace/receipt-check/uninstall') {
    writes.push('uninstall');
    removed = true;
    return Response.json({ok:true});
  }
  return originalFetch(input, options);
};
await document.fonts.ready;
const title = heading('插件');
const header = title.closest('header');
const positions = () => [button('已安装'), button('刷新列表') || button('重新读取')]
  .flatMap(node => {
    const {x,y} = node.getBoundingClientRect();
    return [x,y];
  }).join();
const initial = positions();
if (header.querySelector('.ui-collection-feedback')) throw Error('空闲时不应有反馈占位');
const retry = async (corner, message) => {
  const change = await wait(() => findCornerNotice(corner, message), '操作结果未提示');
  const stale = await wait(() => findCornerNotice('bottom', '列表刷新失败'), '刷新失败未提示');
  if (stale === change || !change.isConnected || header.innerText.includes(message) ||
      header.innerText.includes('列表刷新失败')) throw Error('操作和刷新应独立通知且不占页头');
  for (const notice of [change, stale]) {
    const receipt = notice.querySelector('.notice-copy');
    noOverflow(receipt);
    if (!receipt.clientHeight || receipt.clientHeight + 1 < receipt.scrollHeight)
      throw Error('插件回执被裁切 ' + receipt.innerText);
  }
  if (positions() !== initial) throw Error('插件操作后目录或刷新按钮跳动');
  const listing = header.querySelector('[aria-label=插件清单]');
  const details = listing.querySelector('button[aria-label=插件清单详情]');
  details.click();
  const popover = await wait(() => listing.querySelector(':popover-open'), '打开清单错误详情');
  if (!popover.innerText.includes('清单暂时离线')) throw Error('清单错误不完整');
  popover.hidePopover();
  if (!installed(name) || rowAction(name, '确认并启用') || rowAction(name, '卸载'))
    throw Error('重读失败后没有保留旧清单或仍允许写入');
  await refreshListing('重新读取');
  await wait(() => button('刷新列表') && !findCornerNotice('bottom', '列表刷新失败'), '只重读清单');
  if (positions() !== initial) throw Error('插件重读后目录或刷新按钮跳动');
  if (findCornerNotice(corner, message) !== change) throw Error('重读清单覆盖写入结果');
};
confirm.click();
await retry('bottom', '合成授权失败');
if (reads !== 2 || writes.join() !== 'confirm') throw Error('重读重复提交授权');
rowAction(name, '卸载').click();
const dialog = await wait(() => document.querySelector('dialog[open]'), '卸载确认');
dialog.querySelector('input[type=checkbox]').click();
(await wait(() => button('确认卸载'), '确认卸载按钮')).click();
await retry('top', '已卸载插件「receipt-check」');
if (reads !== 4 || writes.join() !== 'confirm,uninstall' || installed(name) ||
    findCornerNotice('bottom', '合成授权失败') || dialog.open)
  throw Error('授权失败残留或卸载结果不符');
""",
        )
