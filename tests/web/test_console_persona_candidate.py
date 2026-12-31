"""合成人设候选与真实设置接口的独立 Chromium 合同。"""

import asyncio
import base64
import json
import os
import socket
import subprocess
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from aureus.timeline import ActorType, VisibilityScope
from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    CONSOLE_ROOT,
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _set_motion_preference,
)
from tests.web.test_settings_api import GOOD, ORIGINAL, Rig

pytestmark = pytest.mark.browser
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
HTML_FILE = "src/routes/persona/browser-fixture.html"
FIELDS = r"""
const field = label => [...document.querySelectorAll('input,textarea,select')].find(node =>
  node.getAttribute('aria-label') === label ||
  [...node.labels].some(caption => caption.textContent.trim().startsWith(label)));
const change = (label, value) => {
  const box = field(label);
  const prototype = box instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype :
    box instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, 'value').set.call(box, value);
  box.dispatchEvent(new Event(box.tagName === 'SELECT' ? 'change' : 'input', {bubbles:true}));
};
const press = async label => (await wait(() => button(label), `按钮：${label}`)).click();
const prepare = async label => {
  await press(label);
  await wait(() => document.querySelector('dialog[open]'), '确认窗口');
};
const toggle = label => field(label).click();
"""


@pytest.fixture(scope="module")
def persona_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("persona-fixture-bundle")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:false, base:'/persona-fixture/',"
            "esbuild:{jsx:'automatic'}, build:{outDir:process.env.PERSONA_FIXTURE_OUT,"
            "rollupOptions:{input:'src/routes/persona/browser-fixture.html'}}});",
        ],
        env={**os.environ, "PERSONA_FIXTURE_OUT": str(output)},
        cwd=FRONTEND,
        check=True,
    )
    return output


@dataclass
class Faults:
    reads: int = 200
    writes: int = 200
    write_count: int = 0
    read_count: int = 0
    hold_receipt: bool = False
    revoke_at_logout: bool = False
    receipt_held: Event = field(default_factory=Event)
    release_receipt: Event = field(default_factory=Event)


@contextmanager
def _persona_service(
    tmp_path: Path, bundle: Path | None = None
) -> Iterator[tuple[str, Rig, Faults]]:
    identity = ORIGINAL.replace('gender = ""', 'gender = "合成旧设定"')
    rig = Rig(tmp_path, identity_text=identity)
    app = cast(FastAPI, rig.client.app)
    faults = Faults()

    @app.middleware("http")
    async def synthetic_faults(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/api/logout" and faults.revoke_at_logout:
            rig.sessions.revoke_all()
        if request.url.path.startswith("/api/settings"):
            if request.method == "GET":
                faults.read_count += 1
                status = faults.reads
            else:
                faults.write_count += 1
                status = faults.writes
            if status != 200:
                return JSONResponse({"detail": "合成请求失败"}, status_code=status)
        response = await call_next(request)
        if request.url.path == "/api/settings" and request.method == "PUT" and faults.hold_receipt:
            faults.receipt_held.set()
            assert await asyncio.to_thread(faults.release_receipt.wait, 10)
        return response

    if bundle is not None:
        html = bundle / HTML_FILE

        async def fixture() -> HTMLResponse:
            return HTMLResponse(html.read_text(encoding="utf-8"))

        app.add_api_route("/persona-candidate", fixture, methods=["GET"], include_in_schema=False)
        app.mount("/persona-fixture", StaticFiles(directory=bundle))
    try:
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield origin, rig, faults
            finally:
                faults.release_receipt.set()
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        rig.close()


def _authenticate(client: httpx.Client) -> str:
    assert client.post("/api/login", json={"password": GOOD}).status_code == 200
    return client.cookies[SESSION_COOKIE]


def test_persona_lock_switch_source_css_geometry(tmp_path: Path) -> None:
    source = FRONTEND / "src"
    styles = "\n".join(
        (source / filename).read_text(encoding="utf-8")
        for filename in ("ui/tokens.css", "ui/surfaces.css", "ui/motion/motion.css", "ui/ui.css")
    )
    html = f"""<!doctype html><meta charset="utf-8">
<style>* {{ box-sizing: border-box; }} {styles}</style>
<label class="ui-switch"><input type="checkbox">
<span class="ui-switch-track" aria-hidden="true"></span>锁定行为风格</label>"""
    with _console_browser(tmp_path / "chrome", "http://127.0.0.1", 1280, 800) as browser:
        _set_motion_preference(browser, reduced=False)
        frame_id = browser.command("Page.getFrameTree")["frameTree"]["frame"]["id"]
        browser.command("Page.setDocumentContent", frameId=frame_id, html=html)
        metrics = browser.evaluate("""
(() => {
  const input = document.querySelector('input');
  const track = document.querySelector('.ui-switch-track');
  const rect = track.getBoundingClientRect();
  return {track: [rect.width, rect.height], thumb: getComputedStyle(track,'::after').width,
    opacity: getComputedStyle(input).opacity, off: getComputedStyle(track).backgroundColor,
    duration: getComputedStyle(track,'::after').transitionDuration};
})()""")
        assert metrics == {
            "track": [38, 24],
            "thumb": "18px",
            "opacity": "0",
            "off": "rgb(241, 234, 216)",
            "duration": "0.2s, 0.2s",
        }
        _set_motion_preference(browser, reduced=True)
        assert browser.evaluate("""
(() => {
  const input = document.querySelector('input');
  const track = document.querySelector('.ui-switch-track');
  input.focus();
  document.querySelector('label').click();
  const thumb = getComputedStyle(track, '::after');
  return {checked: input.checked, on: getComputedStyle(track).backgroundColor,
    focus: getComputedStyle(track).outlineStyle,
    shift: new DOMMatrix(thumb.transform).m41, duration: thumb.transitionDuration};
})()""") == {
            "checked": True,
            "on": "rgb(134, 100, 0)",
            "focus": "solid",
            "shift": 14,
            "duration": "0s",
        }


@pytest.mark.parametrize("width", [390, 1280])
def test_published_persona_card_bookmark_and_cache(tmp_path: Path, width: int) -> None:
    assert list((CONSOLE_ROOT / "assets").glob("persona-*.js")), "先构建人设的发布产物"
    with (
        _persona_service(tmp_path) as (origin, _, faults),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=_authenticate(client)
        )
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览') && link('/persona'), '已登录总览');")
        assert faults.read_count == 0
        metrics = _evaluate(
            browser,
            FIELDS
            + """
const card = () => document.querySelector('nav[aria-label="常用页面"] a[href="/persona"]');
const ready = () => location.pathname === '/persona' && heading('人设') &&
  field('不变人格')?.value === '温和。';
const start = performance.now();
(await wait(card, '总览人设卡')).click();
await wait(ready, '完整人设首屏');
const first = performance.now() - start;
if (document.documentElement.scrollWidth > innerWidth) throw Error('人设横向溢出');
for (const entry of document.querySelectorAll('.console-native-nav a')) {
  const range = document.createRange(); range.selectNodeContents(entry);
  if (range.getClientRects().length !== 1) throw Error('导航标签被折成竖排');
}
const cached = [];
for (let index = 0; index < 20; index++) {
  link('/overview').click();
  await wait(() => heading('总览') && card(), '切回总览');
  const clicked = performance.now();
  card().click();
  await wait(ready, '恢复缓存人设');
  cached.push(performance.now() - clicked);
}
cached.sort((left, right) => left - right);
return {first, p95: cached[18]};
""",
        )
        assert isinstance(metrics, dict)
        assert metrics["first"] <= 1000 and metrics["p95"] <= 300, metrics
        assert faults.read_count == 1
        screenshot = tmp_path / f"published-persona-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))
        (tmp_path / "published-persona-metrics.json").write_text(
            json.dumps(metrics), encoding="utf-8"
        )
        print(
            f"人设 {width}px：首屏 {metrics['first']:.1f} ms，缓存 p95 {metrics['p95']:.1f} ms，"
            "20 次无额外设置读取"
        )
        _navigate(browser, "/#persona", location="/persona")
        _evaluate(
            browser,
            FIELDS + "await wait(() => field('不变人格')?.value === '温和。', '旧书签直达');",
        )
        assert faults.read_count == 2


def test_published_persona_pronoun_and_exact_401(tmp_path: Path) -> None:
    with (
        _persona_service(tmp_path) as (origin, rig, faults),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
    ):
        record = rig.timeline.append(
            "message", "合成称呼观察记录", ActorType.ME, visibility=VisibilityScope.USER_ONLY
        )
        _navigate(browser, "/persona")
        _evaluate(
            browser,
            """
await wait(() => heading('登录 Aureus') &&
  new URLSearchParams(location.search).get('next') === '/persona', '未登录精确回跳');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            FIELDS
            + f"const password = {json.dumps(GOOD)}; const recordId = {record.id};"
            + """
await wait(() => field('Ta怎么称呼你'), '保存前称呼');
link('/timeline').click();
const readActor = () => document.querySelector(
  `[data-record-id="${recordId}"] .ui-event-meta span`);
await wait(() => readActor()?.textContent === 'Ta', '保存前时间线称呼');
link('/persona').click();
await wait(() => field('性别'), '性别编辑');
change('性别', '女'); change('当前密码', password);
await prepare('保存设定'); await press('确认');
await wait(() => text('设定已保存。') && field('她怎么称呼你') &&
  !field('性别').matches(':disabled'), '保存回执及新称呼');
link('/timeline').click();
await wait(() => readActor()?.textContent === '她', '不重登同步同一条缓存记录的称呼');
link('/persona').click();
await wait(() => field('她怎么称呼你'), '切回人设');
""",
        )
        assert faults.read_count == 2 and faults.write_count == 1
        assert rig.heartbeat.identity.facts.pronoun == "她"
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            FIELDS
            + """
(await wait(() =>
  document.querySelector('button[aria-label=刷新人设]:enabled'), '刷新人设')).click();
await wait(() => heading('登录 Aureus') && text('登录已失效'), '真实 401');
if (new URLSearchParams(location.search).get('next') !== '/persona') throw Error('回跳位置不正确');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => location.pathname === '/persona' && field('她怎么称呼你'), '重登返回人设');
""",
        )


def test_published_persona_late_receipt_isolated_after_relogin(tmp_path: Path) -> None:
    with (
        _persona_service(tmp_path) as (origin, rig, faults),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
    ):
        _navigate(browser, "/auth")
        _form(browser, GOOD)
        faults.hold_receipt = True
        _evaluate(
            browser,
            FIELDS
            + """
(await wait(() => link('/persona'), '登录')).click();
await wait(() => field('可变人格'), '人设正文');
change('可变人格', '真实已保存，旧回执迟到');
await prepare('保存可变人格'); await press('确认');
""",
        )
        assert faults.receipt_held.wait(timeout=5)
        assert rig.heartbeat.identity.persona.mutable == "真实已保存，旧回执迟到"
        # Revoke at logout so a concurrent refresh cannot remove the navigation first.
        faults.revoke_at_logout = True
        _evaluate(
            browser,
            """
const logout = await wait(() => document.querySelector('nav button[aria-label="退出登录"]:enabled'),
  '主导航退出登录');
logout.click();
await wait(() => heading('登录 Aureus'), '退出已撤销会话');
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => field('可变人格')?.value === '真实已保存，旧回执迟到', '新会话正常读到已提交数据');
change('可变人格', '新会话自己的草稿');
""",
        )
        assert faults.read_count == 2
        faults.release_receipt.set()
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => performance.getEntriesByType('resource').filter(entry =>
  entry.name.endsWith('/api/settings')).length >= 3, '旧回执已到浏览器');
if (text('可变人格已保存') || field('可变人格')?.value !== '新会话自己的草稿' ||
    field('可变人格').matches(':disabled')) throw Error('旧会话回执污染新草稿');
""",
        )
        assert faults.read_count == 2 and faults.write_count == 1


@pytest.mark.parametrize(("label", "line"), [("可变人格", 0), ("不变人格", 14)])
def test_persona_multiline_edit_keeps_caret_and_scroll(
    tmp_path: Path, persona_bundle: Path, label: str, line: int
) -> None:
    with (
        _persona_service(tmp_path, persona_bundle) as (origin, _, faults),
        _console_browser(tmp_path / "chrome", origin, 1280, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        browser.command(
            "Network.setCookie", url=origin, name=SESSION_COOKIE, value=_authenticate(client)
        )
        _navigate(browser, "/persona-candidate")
        lines = [f"合成人设第 {number:02} 行" for number in range(1, 41)]
        original = "\n".join(lines)
        caret = sum(len(text) + 1 for text in lines[:line]) + 2
        data = json.dumps({"label": label, "line": line, "caret": caret, "original": original})
        before_scroll = _evaluate(
            browser,
            FIELDS
            + f"const {{label, line, caret, original}} = {data};"
            + """
const box = await wait(() => field(label), '多行输入框可编辑');
change(label, original);
await wait(() => box.value === original, '合成长文本');
box.focus();
box.setSelectionRange(caret, caret);
box.scrollTop = Math.max(0, line - 2) * parseFloat(getComputedStyle(box).lineHeight);
return box.scrollTop;
""",
        )

        def assert_edit(inserted: str) -> str:
            expected = original[:caret] + inserted + original[caret:]
            position = caret + len(inserted)
            expected_data = json.dumps({"label": label, "expected": expected})
            assert _evaluate(
                browser,
                FIELDS
                + f"const {{label, expected}} = {expected_data};"
                + """
const box = await wait(() => field(label).value === expected && field(label), '原生编辑后文本更新');
return [box.selectionStart, box.selectionEnd, box.scrollTop, box === document.activeElement];
""",
            ) == [position, position, before_scroll, True]
            return expected_data

        browser.command("Input.insertText", text="新增")
        assert_edit("新增")
        for event_type in ("rawKeyDown", "keyUp"):
            browser.command(
                "Input.dispatchKeyEvent",
                type=event_type,
                key="Backspace",
                code="Backspace",
                windowsVirtualKeyCode=8,
            )
        expected_data = assert_edit("新")
        _evaluate(
            browser,
            FIELDS
            + f"const {{label, expected}} = {expected_data};"
            + """
await press('离开人设'); await press('进入人设');
await wait(() => field(label)?.value === expected, '跨页回来保留编辑草稿');
""",
        )
        assert faults.write_count == 0


@pytest.mark.parametrize("width", [390, 1280])
def test_persona_confirmation_history_locks_and_readback(
    tmp_path: Path, persona_bundle: Path, width: int
) -> None:
    with (
        _persona_service(tmp_path, persona_bundle) as (origin, rig, faults),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        token = _authenticate(client)
        prefix = "相同" * 30
        older = f"{prefix}\n\n历史末尾甲"
        newer = f"{prefix}\n\n历史末尾乙"
        for content in ("生成后再清空的版本", "", older, newer):
            response = client.put("/api/settings", json={"text": {"mutable": content}})
            assert response.status_code == 200
        history = client.get("/api/settings").json()["history"]["mutable"]
        assert [version["content"] for version in history] == ["", older, newer]
        initial_count = faults.write_count
        browser.command("Network.setCookie", url=origin, name=SESSION_COOKIE, value=token)
        _navigate(browser, "/persona-candidate")
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => heading('人设') && field('不变人格')?.value === '温和。', '五层信息');
if (field('性别').value || !field('Ta怎么称呼你')) throw Error('旧性别未保留');
const mutableLayer = document.querySelector('#persona-mutable').closest('[role=region]');
if (text('暂无历史版本') || !mutableLayer.innerText.includes('最近的版本'))
  throw Error('可变人格应显示已有版本的回退区');
const history = [...mutableLayer.querySelectorAll('li')];
const read = history[1].querySelector('details');
if (history.length !== 3 || !history[0].innerText.includes('（空）')) {
  throw Error('历史条数或空历史');
}
if (read.querySelector('summary').textContent !== history[2].querySelector('summary').textContent) {
  throw Error('没有使用合成相同预览');
}
read.querySelector('summary').click();
if (!read.open || !read.querySelector('p').textContent.endsWith('历史末尾甲')) {
  throw Error('全文丢失');
}
history[1].querySelector('button').click();
await wait(() => document.querySelector('dialog[open]'), '回退确认');
await press('取消');
await wait(() => !document.querySelector('dialog[open]'), '取消关闭');
change('可变人格', '正文草稿');
change('行为风格', '保留另一层草稿');
if (button('保存锁定')) throw Error('锁定仍需手动保存');
""",
        )
        assert faults.write_count == initial_count
        _evaluate(
            browser,
            FIELDS
            + """
const mutableLayer = document.querySelector('#persona-mutable').closest('[role=region]');
toggle('锁定可变人格');
await wait(() => text('锁定已保存') && !field('锁定可变人格').matches(':disabled'), '锁定回读');
if (!field('锁定可变人格').checked || field('可变人格').value !== '正文草稿') {
  throw Error('锁未保存或覆盖草稿');
}
await prepare('保存可变人格'); await press('确认');
await wait(() => text('可变人格已保存') && !field('可变人格').matches(':disabled'), '正文回读');
if (field('行为风格').value !== '保留另一层草稿' || button('保存可变人格')) {
  throw Error('保存影响其他草稿');
}
await press('撤销锁定修改');
await wait(() => text('已撤销锁定修改') && !field('锁定可变人格').matches(':disabled'), '解锁回读');
if (field('锁定可变人格').checked) throw Error('未解锁');
toggle('锁定可变人格');
await wait(() => text('锁定已保存') && !field('锁定可变人格').matches(':disabled'), '重新锁定');
toggle('锁定行为风格');
await wait(() => button('撤销锁定修改')?.closest('.ui-setting-row')
  .contains(field('锁定行为风格')) &&
  !field('锁定行为风格').matches(':disabled'), '行为锁定回读');
""",
        )
        faults.writes = 500
        _evaluate(
            browser,
            FIELDS
            + """
document.querySelector('[aria-label="锁定可变人格：恢复默认"]').click();
await wait(() => text('合成请求失败') && button('重试保存'), '恢复失败保留草稿');
if (field('锁定可变人格').checked) throw Error('未保留默认值草稿');
""",
        )
        assert rig.heartbeat.identity.persona.locks.mutable
        faults.writes = 200
        _evaluate(
            browser,
            FIELDS
            + """
const mutableLayer = document.querySelector('#persona-mutable').closest('[role=region]');
await press('重试保存');
await wait(() => text('已恢复默认') && !field('锁定可变人格').matches(':disabled'), '恢复回读');
if (field('锁定可变人格').checked || !field('锁定行为风格').checked || !button('撤销锁定修改')) {
  throw Error('恢复影响其他锁');
}
const old = [...mutableLayer.querySelectorAll('li')]
  .find(row => row.querySelector('details p')?.textContent.endsWith('历史末尾乙'));
old.querySelector('button').click(); await press('确认');
await wait(() => text('已回退') && field('可变人格').value.endsWith('历史末尾乙') &&
  !field('可变人格').matches(':disabled'), '历史回退并重新读取');
await press('深色主题');
if (document.documentElement.scrollWidth > innerWidth) throw Error('人设横向溢出');
""",
        )
        assert faults.write_count == initial_count + 8
        assert rig.heartbeat.identity.persona.mutable.endswith("历史末尾乙")
        assert not rig.heartbeat.identity.persona.locks.mutable
        assert rig.heartbeat.identity.persona.locks.behavior_style
        assert "mutable" not in tomllib.loads(rig.file_text())["persona"]["locks"]
        screenshot = tmp_path / f"persona-{width}.png"
        screenshot.write_bytes(base64.b64decode(browser.command("Page.captureScreenshot")["data"]))


def test_persona_password_failure_receipt_retry_and_session_isolation(
    tmp_path: Path, persona_bundle: Path
) -> None:
    with (
        _persona_service(tmp_path, persona_bundle) as (origin, rig, faults),
        _console_browser(tmp_path / "chrome", origin, 390, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        token = _authenticate(client)
        browser.command("Network.setCookie", url=origin, name=SESSION_COOKIE, value=token)
        _navigate(browser, "/persona-candidate")
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => field('名字'), '加载设定');
change('名字', '新版合成名字');
change('昵称', '合成甲，合成乙, 合成丙');
change('生日', '2021-01-03');
change('Ta怎么称呼你', '新合成称呼');
change('你的账号', '合成平台:编号:1');
change('不变人格', '新版合成底线');
change('表达风格', '未交表达草稿');
await press('保存设定');
if (!text('需要输入当前密码') || document.querySelector('dialog[open]')) throw Error('跳过密码');
change('当前密码', 'wrong fixture credential');
await prepare('保存设定'); await press('确认');
await wait(() => text('密码不对'), '错误密码403');
if (field('名字').value !== '新版合成名字' || field('当前密码').value || !heading('人设')) {
  throw Error('丢草稿或错误登出');
}
await press('离开人设'); await press('进入人设');
await wait(() => field('表达风格')?.value === '未交表达草稿', '同会话跨页草稿');
""",
        )
        assert faults.write_count == 1
        assert rig.heartbeat.identity.facts.name == "小测"

        faults.reads = 500
        _evaluate(
            browser,
            FIELDS
            + f"change('当前密码', {json.dumps(GOOD)});"
            + """
await prepare('保存设定'); await press('确认');
await wait(() => text('设定已保存。重新读取失败：合成请求失败'), '回执后读取失败');
if (!text('设定已保存') || !field('名字').matches(':disabled') ||
    field('名字').value !== '新版合成名字') {
  throw Error('回执未与失败重读分开');
}
""",
        )
        assert faults.write_count == 2
        assert rig.heartbeat.identity.facts.name == "新版合成名字"
        assert rig.heartbeat.identity.facts.gender == "合成旧设定"
        assert rig.heartbeat.identity.facts.alias_names == ["合成甲", "合成乙", "合成丙"]
        assert rig.heartbeat.identity.user.accounts[0].id == "编号:1"
        assert rig.heartbeat.identity.persona.immutable.strip() == "新版合成底线"

        faults.reads = 200
        _evaluate(
            browser,
            FIELDS
            + """
await press('重新读取人设');
await wait(() => !field('名字').matches(':disabled') && !text('重新读取失败'), '只重读不重复写');
if (field('表达风格').value !== '未交表达草稿' || button('保存设定')) throw Error('回读草稿错位');
""",
        )
        assert faults.write_count == 2

        faults.writes = 500
        _evaluate(
            browser,
            FIELDS
            + """
await prepare('保存表达风格'); await press('确认');
await wait(() => text('合成请求失败'), '写入失败');
if (field('表达风格').value !== '未交表达草稿' || !button('保存表达风格')) {
  throw Error('写入失败丢草稿');
}
""",
        )
        assert faults.write_count == 3
        faults.reads = 403
        _evaluate(
            browser,
            FIELDS
            + """
(await wait(() =>
  document.querySelector('button[aria-label=刷新人设]:enabled'), '刷新人设')).click();
await wait(() => text('合成请求失败') && !field('名字'), '读取撤权清屏');
if (!heading('人设') || heading('登录候选')) throw Error('403错误登出');
""",
        )
        faults.reads = 200
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            FIELDS
            + "await press('重新读取人设'); await wait(() => heading('登录候选'), '401换会话');",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            FIELDS
            + """
await wait(() => field('表达风格')?.value === '句子短。', '新会话读到服务端正文');
if (field('名字').value !== '新版合成名字' || button('保存表达风格')) throw Error('新会话继承草稿');
""",
        )
