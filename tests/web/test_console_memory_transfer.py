"""在临时资料库验证新壳文件交换、真实回执和迟到响应。"""

import base64
import json
from io import BytesIO
from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest

from aureus.common import ManualClock
from aureus.memory import HistoricalMemory, MemorySource
from aureus.web.server import SESSION_COOKIE
from tests.web.memory_transfer_target import transfer_target
from tests.web.test_console_browser import _console_browser, _evaluate, _form, _navigate
from tests.web.test_memory_transfer_api import BUNDLES, TRANSFER, _maibot_bundle, _open_memory
from tests.web.test_timeline_api import GOOD, NOW

pytestmark = pytest.mark.browser
ROUTE = "/memory/transfer"
UPLOAD = """
const select = (selector, name, payload) => {
  const input = document.querySelector(selector);
  const data = new DataTransfer();
  data.items.add(new File([Uint8Array.from(atob(payload), value => value.charCodeAt(0))], name));
  input.files = data.files;
  input.dispatchEvent(new Event('change', {bubbles:true}));
};
const archive = 'input[accept*=jsonl]';
const bundle = 'input[accept=".amembundle"]';
const cancel = selector => [...document.querySelector(selector).closest('section')
  .querySelectorAll('button')].find(node => node.textContent === '取消');
"""
MONITOR = r"""
const upstreamTransfer = window.fetch;
window.transferCalls = [];
window.transferHold = null;
window.transferRelease = null;
window.failBundleList = false;
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  const path = url.pathname.replace('/api/resources/memory/', '');
  if (!/^(transfer|bundles)(\/|$)/.test(path)) return upstreamTransfer(input, init);
  const call = {path, method:init?.method ?? 'GET', mode:url.searchParams.get('mode'),
    file:init?.body instanceof File ? init.body.name : null,
    selection:typeof init?.body === 'string' ? JSON.parse(init.body) : null};
  transferCalls.push(call);
  if (failBundleList && path === 'bundles' && call.method === 'GET') {
    return Response.json({detail:'合成安装记录读回失败'}, {status:503});
  }
  const response = await upstreamTransfer(input, init);
  if (transferHold === (call.file ?? path)) {
    transferHold = null;
    await new Promise(resolve => { transferRelease = resolve; });
  }
  return response;
};
const writes = () => transferCalls.filter(call => call.method === 'POST' &&
  ['transfer', 'bundles'].includes(call.path));
"""


def _payload(data: bytes) -> str:
    return json.dumps(base64.b64encode(data).decode("ascii"))


def _archive(tmp_path: Path, original: HistoricalMemory) -> bytes:
    timeline, index = _open_memory(tmp_path / "source.sqlite", ManualClock(NOW))
    try:
        index.publish([original])
        output = BytesIO()
        index.export_archive(output)
        return output.getvalue()
    finally:
        index.close()
        timeline.close()


def _download(path: Path) -> bytes:
    deadline = monotonic() + 5
    while not path.is_file():
        assert monotonic() < deadline, path
        sleep(0.02)
    return path.read_bytes()


def test_console_transfer_archive_cancels_reads_and_imports_only_current_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = MemorySource("合成交换", "memory", "episodes", (1,))
    original = HistoricalMemory(source, "不可在预检显示的合成原件")
    package = _archive(tmp_path, original)
    empty = b'{"format":"aureus-memory","version":1}\n{"records":0}\n'
    with (
        transfer_target(tmp_path, monkeypatch) as (service, origin),
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, 375, 844) as browser,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, ROUTE)
        _evaluate(
            browser,
            UPLOAD
            + f"const valid = {_payload(package)}; const empty = {_payload(empty)};"
            + """
await wait(() => heading('导入导出'),
  '直接进入新页');
if (!link('/memory') || document.documentElement.scrollWidth > innerWidth)
  throw Error('缺少旧入口或手机溢出');
window.transferHold = '旧.jsonl';
select(archive, '旧.jsonl', empty);
await wait(() => transferRelease && text('正在检视'), '旧包真实预检延迟');
if (document.querySelector(archive).disabled || cancel(archive).disabled) throw Error('不能取消');
const old = transferRelease; transferRelease = null;
window.transferHold = '新.jsonl';
select(archive, '新.jsonl', valid);
await wait(() => transferRelease, '新包真实预检延迟');
old(); await sleep(80);
if (button('确认追加导入') || text('文字包共 0 条')) throw Error('旧报告解锁新文件');
cancel(archive).click(); transferRelease(); transferRelease = null;
await wait(() => text('已取消，未导入。'), '取消');
if (button('确认追加导入') || document.querySelector(archive).files.length || writes().length)
  throw Error('取消后仍可确认');
select(archive, '损坏.jsonl', btoa('bad archive'));
await wait(() => text('未通过预检'), '坏文件真实失败');
select(archive, '确认.jsonl', valid);
await wait(() => text('情景记忆 1 条') && button('确认追加导入'), '真实预检与摘要');
if (text('不可在预检显示的合成原件') || writes().length) throw Error('预检泄露正文或写入');
""",
        )
        assert service.memory.get_history(source) is None
        _evaluate(
            browser,
            """
button('确认追加导入').click();
await wait(() => text('新增 1 条，跳过相同记录 0 条'), '实际写入回执');
if (writes().length !== 1 || writes()[0].file !== '确认.jsonl') throw Error('提交错误文件');
""",
        )
        assert service.memory.get_history(source) == original
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        browser.command(
            "Browser.setDownloadBehavior", behavior="allow", downloadPath=str(downloads)
        )
        _evaluate(browser, f"document.querySelector('a[download][href=\"{TRANSFER}\"]').click();")
        assert original.text.encode() in _download(downloads / "aureus-memory.jsonl")
        service.sessions.revoke_all()
        _evaluate(
            browser,
            UPLOAD
            + f"select(archive, '失效.jsonl', {_payload(package)});"
            + """
await wait(() => heading('登录 Aureus'), '预检 401');
if (new URLSearchParams(location.search).get('next') !== '/memory/transfer') throw Error('回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            UPLOAD
            + """
await wait(() => location.pathname === '/memory/transfer' &&
  heading('导入导出'), '原页恢复');
if (document.querySelector(archive).files.length || button('确认追加导入'))
  throw Error('文件跨会话');
""",
        )


def test_console_transfer_bundles_preview_merge_uninstall_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = HistoricalMemory(
        MemorySource("可信合成来源", "memory", "paragraphs", ("p",)), "明确选择后导出的合成段落"
    )
    package = _maibot_bundle("synthetic-install")
    broken = _maibot_bundle("malformed-vector", unsupported_member=True)
    second = _maibot_bundle("synthetic-leave")
    with (
        transfer_target(tmp_path, monkeypatch) as (service, origin),
        httpx.Client(base_url=service.origin, trust_env=False) as client,
        _console_browser(tmp_path / "chrome", origin, 1280, 844) as browser,
    ):
        service.memory.publish([original], snapshot=("可信合成来源", "合成指纹"))
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=MONITOR)
        _navigate(browser, ROUTE)
        _evaluate(
            browser,
            UPLOAD
            + f"const payload = {_payload(package)};"
            + f"const malformed = {_payload(broken)};"
            + f"const second = {_payload(second)};"
            + """
await wait(() => text('可信合成来源'), '真实可信来源');
const choice = [...document.querySelectorAll('label')].find(node =>
  node.innerText === '可信合成来源').querySelector('input');
choice.click();
window.transferHold = 'bundles/export-preview';
button('预检生成范围').click();
await wait(() => transferRelease, '首份生成预检延迟');
const old = transferRelease; transferRelease = null;
const level = document.querySelector('select');
if (level.offsetWidth !== level.parentElement.clientWidth) throw Error('Select arrow detached');
level.value = 'full'; level.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => button('预检生成范围'), '改范围不锁死预检');
old(); await sleep(70);
if (button('确认生成并下载')) throw Error('过期范围解锁确认');
button('预检生成范围').click();
await wait(() => button('确认生成并下载') && text('段落 1 条'), '新范围实际预检');
select(bundle, '损坏.amembundle', malformed);
await wait(() => text('未通过预检'), '不合法向量包真实 422');
if (button('确认合并')) throw Error('坏包可确认');
select(bundle, '待安装.amembundle', payload);
await wait(() => button('确认合并') && text('合成记忆包 · 知识包'), '真实 MaiBot 预检');
if (writes().length || button('确认空库恢复')) throw Error('预检写入或非空库允许恢复');
cancel(bundle).click();
if (document.querySelector(bundle).files.length || writes().length) throw Error('取消写入');
window.transferHold = '不同的旧包.amembundle';
select(bundle, '不同的旧包.amembundle', second);
await wait(() => transferRelease, '旧包真实预检已到网络层');
const oldBundle = transferRelease; transferRelease = null;
window.transferHold = '实际安装.amembundle';
select(bundle, '实际安装.amembundle', payload);
await wait(() => transferRelease, '新包真实预检已到网络层');
oldBundle(); await sleep(70);
if (button('确认合并') || writes().length) throw Error('旧报告解锁新包');
transferRelease(); transferRelease = null;
await wait(() => button('确认合并'), '重新预检');
window.transferHold = '实际安装.amembundle'; window.failBundleList = true;
button('确认合并').click();
await wait(() => transferRelease && text('正在安装'), '等待真实写入回执');
document.querySelector(bundle).dispatchEvent(new Event('cancel'));
if (!cancel(bundle).disabled || text('已取消，未安装。') || text('安装成功'))
  throw Error('写入已发出时不能伪造取消/成功');
transferRelease(); transferRelease = null;
await wait(() => text('安装成功') && text('安装记录读回失败'), '已收回执但读回失败');
window.failBundleList = false;
document.querySelector('button[aria-label=刷新安装记录]:enabled').click();
await wait(() => button('卸载'), '只刷新');
if (writes().length !== 1 || writes()[0].mode !== 'merge' ||
    writes()[0].file !== '实际安装.amembundle')
  throw Error('补发或写入旧文件');
button('卸载').click();
await wait(() => document.querySelector('dialog[open]')?.innerText.includes('确认卸载记忆包'),
  '卸载确认框');
(await wait(() => button('取消'), '取消卸载')).click();
await wait(() => !document.querySelector('dialog[open]'), '关闭卸载确认框');
if (transferCalls.some(call => call.path.endsWith('/uninstall'))) throw Error('取消后仍卸载');
""",
        )
        assert service.memory.search(["海岛旅行"], set(), 10)
        downloads = tmp_path / "downloads"
        downloads.mkdir()
        browser.command(
            "Browser.setDownloadBehavior", behavior="allow", downloadPath=str(downloads)
        )
        _evaluate(
            browser,
            """
button('卸载').click();
await wait(() => document.querySelector('dialog[open]')?.innerText.includes('确认卸载记忆包'),
  '卸载确认框');
(await wait(() => button('确认'), '确认卸载')).click();
await wait(() => text('卸载完成。') && button('恢复'), '真实撤回');
button('确认生成并下载').click();
await wait(() => text('交给浏览器下载'), '实际导出');
const generated = transferCalls.find(call => call.path === 'bundles/export');
if (generated.selection.content_level !== 'full' || !generated.selection.preview_digest)
  throw Error('导出未沿用确认范围和摘要');
""",
        )
        assert not service.memory.search(["海岛旅行"], set(), 10)
        assert service.memory.get_history(original.source) == original
        exported = _download(downloads / "aureus-memory.amembundle")
        preview = client.post(
            BUNDLES + "/preview",
            content=exported,
            headers={
                "Origin": service.origin,
                "Content-Type": "application/zip",
            },
        )
        assert preview.is_success, preview.text
        assert preview.json()["counts"]["paragraphs"] == 1
        _evaluate(
            browser,
            """
button('恢复').click();
await wait(() => document.querySelector('dialog[open]')?.innerText.includes('确认恢复记忆包'),
  '恢复确认框');
(await wait(() => button('确认'), '确认恢复')).click();
await wait(() => text('恢复完成。') && button('卸载'), '真实恢复');
""",
        )
        assert service.memory.search(["海岛旅行"], set(), 10)
        _evaluate(
            browser,
            UPLOAD
            + f"const second = {_payload(second)};"
            + """
select(bundle, '离页确认.amembundle', second);
await wait(() => button('确认合并'), '第二包预检');
window.transferHold = '离页确认.amembundle';
button('确认合并').click();
await wait(() => transferRelease && text('正在安装'), '离页前写入在途');
link('/overview').click(); await wait(() => heading('总览'), '离开交换页');
transferRelease(); transferRelease = null;
link('/memory').click();
(await wait(() => link('/memory/transfer'), '长期记忆导入导出入口')).click();
await wait(() => heading('导入导出'), '重新进入');
if (text('安装成功') || text('已取消，未安装。') || document.querySelector(bundle).files.length)
  throw Error('上一页回执污染新页面');
(await wait(() => document.querySelector('button[aria-label=刷新安装记录]:enabled'),
  '可手动读实际结果')).click();
await wait(() => document.querySelectorAll('.console-transfer-installation').length === 2,
  '真实写入状态由服务器读回');
if (writes().length !== 2 || writes()[1].file !== '离页确认.amembundle') throw Error('离页补发');
""",
        )
