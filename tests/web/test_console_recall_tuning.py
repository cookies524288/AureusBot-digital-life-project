"""用真实目录、配置和浏览器验证检修调优；不调用模型。"""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aureus.channels import WebChannel
from aureus.common import AureusPaths, MemoryConfig, RuntimeConfig, WebConfig
from aureus.heartbeat.inbox_store import ConversationKey
from aureus.memory import HistoricalMemory, MemorySource, parse_delta
from aureus.timeline import TimelineDatabase
from aureus.web import LoginLimiter, PasswordStore, SessionStore, WebAuth, create_app
from aureus.web.config_files import ConfigService
from tests.heartbeat.test_memory_summary import Rig, _answer
from tests.heartbeat.test_memory_summary import rig as rig
from tests.web.test_console_browser import (
    _bind_browser_listener,
    _console_browser,
    _evaluate,
    _form,
    _navigate,
    _wait_head,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import FAST_HASHER, GOOD, FakeHeartbeat

ENDPOINT = "/api/resources/memory/recall-tuning"


@dataclass
class TuningService:
    app: FastAPI
    config: ConfigService
    allowed: set[ConversationKey]
    first: str
    second: str


@pytest.fixture
def tuning(tmp_path: Path, rig: Rig) -> Iterator[TuningService]:
    allowed: set[ConversationKey] = set()
    rig.source.allows = allowed.__contains__
    rig.index.summary_scope_allowed = rig.source.allows_scope
    sources: list[str] = []
    for number, area in enumerate(("东", "西", "无权", "撤回"), start=301):
        recipient = str(number)
        key = ConversationKey("qq", "100", "group", recipient)
        message = f"tune-{recipient}"
        allowed.add(key)
        value = f"晴桂巷{area}段"
        original = f"不要展示合成原始对话：我住在{value}。"
        rig.add(message, original, recipient=recipient)
        rig.add(f"context-{recipient}", "合成上下文", recipient=recipient)
        window = rig.window()
        delta = parse_delta(_answer(value, original, message=message), window)
        assert rig.index.commit_summary(window, delta, rig.source.check_window)
        [hit] = rig.index.search(["晴桂巷"], (), 1, summary_scope=window.scope)
        assert hit.source is not None
        sources.append(hit.source.encode())
        if area == "无权":
            allowed.remove(key)
        elif area == "撤回":
            rig.inbox.mark_recalled(key, message)
        rig.clock.advance(timedelta(seconds=1))
    assert (
        rig.index.publish(
            [
                HistoricalMemory(
                    MemorySource("imported", "memory", "fact_claims", (1,)), "迁入晴桂巷"
                )
            ]
        )
        == 1
    )

    paths = AureusPaths(tmp_path / "home")
    paths.ensure_directories()
    config = ConfigService(paths, RuntimeConfig(memory=MemoryConfig(query_default_limit=1)))
    web = WebConfig()
    sessions = SessionStore(rig.path, rig.clock, web.session_days)
    timeline = TimelineDatabase(rig.path, rig.clock)
    sessions.open()
    timeline.open()
    passwords = PasswordStore(paths.web_password_file, FAST_HASHER)
    passwords.set_password(GOOD)
    try:
        app = create_app(
            config=web,
            auth=WebAuth(passwords, sessions, LoginLimiter(web, rig.clock)),
            sessions=sessions,
            channel=WebChannel(FakeHeartbeat()),
            timeline=timeline,
            inbox_store=rig.inbox,
            allows_inbox_conversation=allowed.__contains__,
            resource_memory=rig.index,
            config_files=config,
        )
        yield TuningService(app, config, allowed, sources[0], sources[1])
    finally:
        sessions.close()
        timeline.close()


def test_recall_tuning_catalog_counts_only_current_authorized_summary_facts(
    tuning: TuningService,
) -> None:
    with TestClient(tuning.app, client=("127.0.0.1", 50000)) as client:
        endpoint = ENDPOINT + "/samples"
        assert client.get(endpoint).status_code == 401
        assert client.post("/api/login", json={"password": GOOD}).is_success
        for offset, key, area in ((0, tuning.second, "西"), (1, tuning.first, "东")):
            response = client.get(endpoint, params={"q": "晴桂巷", "offset": offset, "limit": 1})
            assert response.is_success and response.headers["cache-control"] == "no-store"
            assert response.json() == {
                "items": [{"key": key, "text": f"阿青：居住地点是晴桂巷{area}段。"}],
                "total": 2,
            }
        tuning.allowed.remove(ConversationKey("qq", "100", "group", "301"))
        assert client.get(endpoint, params={"q": "晴桂巷", "offset": 1}).json() == {
            "items": [],
            "total": 1,
        }
        empty = client.get(endpoint, params={"q": "无权"})
        assert empty.json() == {"items": [], "total": 0}
        assert not tuning.config.paths.runtime_config_file.exists()


@contextmanager
def _serve(app: FastAPI) -> Iterator[str]:
    with socket.socket() as listener:
        _bind_browser_listener(listener)
        listener.listen()
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 5
            while not server.started:
                assert thread.is_alive() and monotonic() < deadline
                sleep(0.01)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


_BROWSER_MONITOR = """
const upstream = window.fetch;
window.tuningRequests = [];
window.fetch = async (input, options) => {
  const endpoint = new URL(input, location.origin).pathname;
  if (!endpoint.includes('/recall-tuning/')) return upstream(input, options);
  const entry = {endpoint, body: options.body && JSON.parse(options.body)};
  tuningRequests.push(entry);
  const response = await upstream(input, options);
  entry.response = await response.clone().json();
  if (endpoint.endsWith('/compare') && window.holdTuning) {
    window.holdTuning = false;
    await new Promise(resolve => { window.releaseTuning = resolve; });
  }
  return response;
};
window.tuningInput = (name, value) => {
  const field = [...document.querySelectorAll('input')].find(input =>
    [...input.labels].some(label => label.textContent.trim() === name));
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
window.candidateRadio = limit => [...document.querySelectorAll('input[type=radio]')]
  .find(input => input.labels[0].textContent === `选用 ${limit} 条`);
window.pickWestFact = async (button, wait) => {
  button('查找可用资料').click();
  const next = await wait(() => [...document.querySelectorAll('input[type=checkbox]')].find(input =>
    input.labels[0].textContent.includes('晴桂巷西段')), 'remaining authorized sample');
  next.click();
};
"""


@pytest.mark.browser
def test_console_recall_tuning_requires_bound_confirmation_and_reads_saved_value(
    tuning: TuningService, tmp_path: Path, built_console: None
) -> None:
    with (
        _serve(tuning.app) as origin,
        _console_browser(tmp_path / "chrome", origin, 390, 844) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=_BROWSER_MONITOR)
        _navigate(browser, "/auth?next=/memory/inspection", location="/auth")
        _form(browser, GOOD)
        _wait_head(browser, "记忆检修")
        _evaluate(
            browser,
            """
await wait(() => button('检索调优') && !button('检索调优').closest('[inert]'), '调优入口可交互');
button('检索调优').click();
await wait(() => document.activeElement.id === 'tuning-title', 'focus tuning');
if (tuningRequests.length) throw Error('automatic request');
button('比较候选').click();
await wait(() => text('需要 1–3 个关键词'), 'empty sample validation');
tuningInput('样本 1 的关键词', '晴桂巷');
tuningInput('样本资料搜索', '无权');
button('查找可用资料').click();
await wait(() => text('没有可选的获准资料'), 'authorized catalog empty');
tuningInput('样本资料搜索', '晴桂巷');
button('查找可用资料').click();
const check = term => [...document.querySelectorAll('input[type=checkbox]')].find(input =>
  input.labels[0].textContent.includes(term));
(await wait(() => check('晴桂巷东段'), 'authorized sample')).click();
const result = tuningRequests.filter(item => item.endpoint.endsWith('/samples')).at(-1).response;
if (result.total !== 2 ||
    result.items.some(item => Object.keys(item).sort().join() !== 'key,text') ||
    text('不要展示') || text('撤回段') || text('迁入')) throw Error('catalog overshared');
tuningInput('候选 1', '2');
tuningInput('候选 2', '3');
window.holdTuning = true;
button('比较候选').click();
await wait(() => window.releaseTuning, 'controlled delayed response');
tuningInput('样本 1 的关键词', '无结果词');
button('比较候选').click();
await wait(() => text('没有结果') && text('当前运行值：1 条') &&
  text('下次启动的已保存值：8 条'), 'true empty result');
window.releaseTuning();
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
if (!text('没有结果') || text('第 2 名')) throw Error('old comparison replaced current one');
tuningInput('样本 1 的关键词', '晴桂巷');
if (button('确认应用 2 条') || text('本次比较结果')) throw Error('inputs kept old comparison');
button('比较候选').click();
await wait(() => text('第 2 名') && text('未多命中期望资料') === false, 'real rank');
candidateRadio(2).click();
await wait(() => button('确认应用 2 条'), 'explicit confirmation');
if (tuningRequests.some(item => item.endpoint.endsWith('/apply'))) throw Error('automatic apply');
""",
        )
        assert not tuning.config.paths.runtime_config_file.exists()
        tuning.allowed.remove(ConversationKey("qq", "100", "group", "301"))
        _evaluate(
            browser,
            """
button('确认应用 2 条').click();
await wait(() => text('未应用：') && text('找不到本次样本的可用资料'), 'revoked sample');
if (text('已保存下次启动值') || text('晴桂巷东段') || button('确认应用 2 条'))
  throw Error('revocation kept old results');
if (tuningRequests.filter(item => item.endpoint.endsWith('/apply')).length !== 1)
  throw Error('automatic retry');
""",
        )
        assert not tuning.config.paths.runtime_config_file.exists()
        _evaluate(
            browser,
            """
await pickWestFact(button, wait);
button('比较候选').click();
await wait(() => text('未多命中期望资料'), 'equal hits remain selectable');
candidateRadio(2).click();
await wait(() => button('确认应用 2 条'), 'confirmation before settings change');
""",
        )
        tuning.config.write_runtime({"memory": {"max_results": 7}})
        _evaluate(
            browser,
            """
button('确认应用 2 条').click();
await wait(() => text('未应用：') && text('本次比较已失效'), 'settings version rejection');
if (text('已保存下次启动值') || button('确认应用 2 条')) throw Error('old settings comparison');
if (tuningRequests.filter(item => item.endpoint.endsWith('/apply')).length !== 2)
  throw Error('automatic retry');
""",
        )
        assert tuning.config.read_runtime()[1].memory == MemoryConfig(max_results=7)
        _evaluate(
            browser,
            """
await pickWestFact(button, wait);
button('比较候选').click();
await wait(() => text('未多命中期望资料'), 'recompared with current settings');
candidateRadio(2).click();
(await wait(() => button('确认应用 2 条'), 'confirmation after comparison')).click();
await wait(() => text('已保存下次启动值：2 条') && text('当前运行值仍为 1 条') &&
  text('请重启 Aureus'), 'real saved receipt');
const applies = tuningRequests.filter(item => item.endpoint.endsWith('/apply'));
const comparison = tuningRequests.filter(item => item.endpoint.endsWith('/compare')).at(-1);
if (applies.length !== 3 || applies[2].body.revision !== comparison.response.revision ||
    JSON.stringify(applies[2].body.sample) !== JSON.stringify(comparison.body))
  throw Error('apply binding');
window.holdTuning = true;
window.releaseTuning = undefined;
button('比较候选').click();
await wait(() => window.releaseTuning, 'controlled response before leaving panel');
button('返回记忆检修').click();
await wait(() => document.activeElement === button('检索调优'), 'focus returned');
await wait(() => button('检索调优') && !button('检索调优').closest('[inert]'), '调优入口可交互');
button('检索调优').click();
await wait(() => document.activeElement.id === 'tuning-title', 'focus tuning');
window.releaseTuning();
await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
if (text('已保存下次启动值') || text('晴桂巷西段')) throw Error('session history on reopen');
""",
        )
        assert tuning.config.read_runtime()[1].memory == MemoryConfig(
            query_default_limit=2, max_results=7
        )
        assert tuning.config.runtime.memory.query_default_limit == 1
