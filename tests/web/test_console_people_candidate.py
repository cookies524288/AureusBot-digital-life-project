"""通过独立人际页夹具验证分类切换与真实编辑回执。"""

import os
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from fastapi.staticfiles import StaticFiles

from aureus.heartbeat.inbox_attention import InboxAttention
from aureus.heartbeat.inbox_store import InboxStore
from aureus.people import HistoricalKind, HistoricalRecord, PeopleDirectory
from aureus.web.server import SESSION_COOKIE
from tests.web.browser_harness import start_browser_server_thread
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _navigate,
)
from tests.web.test_people_api import people_app
from tests.web.test_server import GOOD, Rig, set_password

pytestmark = pytest.mark.browser

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "aureus-console"
FIXTURE = "/people-fixture/src/routes/people/browser-fixture.html"


@pytest.fixture(scope="module")
def people_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("people-fixture-bundle")
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {build} from 'vite'; await build({configFile:false, base:'/people-fixture/', "
            "esbuild:{jsx:'automatic'}, build:{outDir:process.env.PEOPLE_FIXTURE_OUT, "
            "rollupOptions:{input:'src/routes/people/browser-fixture.html'}}});",
        ],
        env={**os.environ, "PEOPLE_FIXTURE_OUT": str(output)},
        cwd=FRONTEND,
        check=True,
    )
    return output


@contextmanager
def _people_service(tmp_path: Path, bundle: Path) -> Iterator[tuple[str, Rig]]:
    rig = Rig(tmp_path)
    path = tmp_path / "aureus.db"
    people = PeopleDirectory(path, rig.clock)
    inbox = InboxStore(path, rig.clock)
    people.open()
    attention = InboxAttention(
        inbox,
        rig.timeline,
        people,
        [],
        enabled=True,
        read_limit=20,
        clock=rig.clock,
        residence_seconds=0,
        mention_pull_enabled=True,
    )
    try:
        owner = people.ensure_user("合成主人", [("test", "local")])
        visitor = people.meet("qq", "visitor", "visitor")
        robot = people.meet("qq", "robot", "robot")
        people.meet("qq", "friend", "friend")
        people.publish_history(
            [
                HistoricalRecord(
                    instance="test",
                    kind=HistoricalKind.PROFILE,
                    source_key="friend",
                    subject_key="friend",
                    account=("qq", "friend"),
                    impression="合成联系人档案",
                )
            ]
        )
        assert owner.is_user
        people.robots.mark_robot(visitor.id, by="planner", verified=False, reason="合成标记")
        people.robots.mark_robot(robot.id, by="maintainer", verified=True, reason="合成标记")
        set_password(rig)
        people_app(rig, people, attention)
        rig.app.mount("/people-fixture", StaticFiles(directory=bundle))
        with socket.socket() as listener:
            _bind_browser_listener(listener)
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            server = uvicorn.Server(uvicorn.Config(rig.app, access_log=False, log_level="warning"))
            thread = start_browser_server_thread(server, listener)
            try:
                deadline = monotonic() + 5
                while not server.started:
                    assert thread.is_alive() and monotonic() < deadline
                    sleep(0.01)
                yield origin, rig
            finally:
                server.should_exit = True
                thread.join(timeout=5)
                assert not thread.is_alive()
    finally:
        people.close()
        rig.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_people_candidate_with_ready_cookie_and_real_edit_receipts(
    tmp_path: Path, people_bundle: Path, width: int
) -> None:
    with (
        _people_service(tmp_path, people_bundle) as (origin, rig),
        _console_browser(tmp_path / "chrome", origin, width, 800) as browser,
        httpx.Client(base_url=origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            """
const dialog = () => document.querySelector('dialog[open]');
const click = async label => (await wait(() => button(label), `按钮：${label}`)).click();
const groupTab = name => [...document.querySelectorAll('[role="tab"]')]
  .find(tab => tab.innerText.startsWith(`${name} · `));
const selectGroup = async name => {
  (await wait(() => groupTab(name), `分类：${name}`)).click();
  await wait(() => groupTab(name)?.getAttribute('aria-selected') === 'true' &&
    document.querySelector(`section[aria-label="${name}"]`), `显示分类：${name}`);
};
const person = label => [...document.querySelectorAll('.people-card-open:enabled')]
  .find(node => node.ariaLabel === label && node.getClientRects().length);
const cardText = label => person(label)?.closest('li').innerText;
const open = async title => {
  (await wait(() => person(title), title)).click();
  await wait(() => {
    const current = dialog();
    const failure = current?.querySelector('[role="alert"]');
    if (failure) throw Error(`${title}：${failure.innerText}`);
    return current?.querySelector('h2').innerText === title &&
      current.innerText.includes('首次记录');
  }, title);
};
const fill = (field, value) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
await wait(() => person('合成主人') && groupTab('机器人'), '概览');
const readDetails = entry => /\\/api\\/people\\/\\d+$/.test(entry.name);
if (performance.getEntriesByType('resource').some(readDetails)) throw Error('预读了人物详情');
await open('合成主人');
if (!dialog().innerText.includes('主人账号可手动授权或通过 QQ 私聊验证') ||
    dialog().querySelector('form')) {
  throw Error('主人权限不对');
}
document.querySelector('button[aria-label=关闭人物详情]:enabled').click();
await wait(() => !dialog(), '关闭主人详情');
await selectGroup('机器人');
await open('visitor');
const form = dialog().querySelector('form');
fill(form.querySelector('[aria-label="关联平台"]'), 'test');
fill(form.querySelector('[aria-label="关联账号"]'), 'local');
form.requestSubmit();
await wait(() => dialog()?.querySelector('[role="alert"]'), '拒绝绑定主人');
if (form.querySelector('[aria-label="关联账号"]').value !== 'local') throw Error('失败丢草稿');
fill(form.querySelector('[aria-label="关联平台"]'), 'web');
fill(form.querySelector('[aria-label="关联账号"]'), 'linked-fixture');
form.requestSubmit();
await wait(() => dialog()?.innerText.includes('web:linked-fixture'), '关联回执后重新读取详情');
await click('拆分');
await wait(() => dialog() && !dialog().innerText.includes('web:linked-fixture'), '拆分回执');
await click('锁定机器人标记');
const verifiedMark = '维护者标记 · 已锁定';
await wait(() => !dialog() && cardText('visitor')?.includes(verifiedMark), '验证机器人回执');
await selectGroup('其他用户');
await open('friend');
await click('加入特别关心');
await wait(() => !dialog() && !person('friend'), '移出其他用户');
await selectGroup('特别关心');
await open('friend');
await click('标记为机器人');
await wait(() => button('确认标记') && text('手动加回特别关心'), '标记前提示');
await click('取消');
await wait(() => !button('确认标记') && button('移出特别关心'), '取消保留特别关心');
await click('移出特别关心');
await wait(() => !dialog() && !person('friend'), '移出特别关心回执');
await selectGroup('其他用户');
await wait(() => person('friend'), '重新显示在其他用户');
await click('深色主题');
await selectGroup('机器人');
await click('登记并锁定机器人');
const registration = await wait(() => dialog()?.querySelector('form'), '登记表单');
const [platform, account] = registration.querySelectorAll('input');
if (platform.value !== 'qq') throw Error('登记平台默认值不符');
fill(account, 'registered-fixture');
if (dialog().scrollWidth > dialog().clientWidth) throw Error('登记弹窗横向溢出');
await click('确认登记');
const registered = () => [...document.querySelectorAll('.people-card-open')]
  .find(card => !['visitor', 'robot'].includes(card.ariaLabel) &&
    card.innerText.includes(verifiedMark));
const added = await wait(() => !dialog() && registered(), '登记回执');
added.click();
await wait(() => dialog()?.innerText.includes('qq:registered-fixture'), 'Registered account');
dialog().querySelector('[aria-label=关闭人物详情]').click();
await wait(() => !dialog(), 'Close registration details');
if (document.documentElement.scrollWidth > innerWidth) throw Error('横向溢出');
const search = document.querySelector('input[type=search]');
fill(search, 'visitor');
await wait(() => person('visitor') && !registered() && !person('robot') &&
  groupTab('特别关心').innerText === '特别关心 · 0', '客户端搜索');
await click('离开人际');
await click('进入人际');
await wait(() => document.querySelector('input[type=search]')?.value === 'visitor', '重入保留搜索');
""",
        )
        rig.sessions.revoke_all()
        _evaluate(
            browser,
            """
(await wait(() =>
  document.querySelector('button[aria-label=刷新人物列表]:enabled'), '刷新按钮')).click();
await wait(() => text('没有活动会话'), '失效');
if (text('visitor') || document.querySelector('input[type=search]')) {
  throw Error('会话失效后残留人际信息');
}
""",
        )
