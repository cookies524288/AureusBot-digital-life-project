"""正式静态包中的学习工作台路由、认证回跳与会话隔离。"""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _form,
    _navigate,
    _wait_for_reload,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

WORKBENCH_FIXTURE = """
const baseFetch = window.fetch;
const fixture = window.learningFixture = {
  expression: '旧会话合成表达', reads: [], pending: null, hold: false,
};
window.fetch = (input, options) => {
  const path = new URL(input instanceof Request ? input.url : input, location.origin).pathname;
  if (!path.startsWith('/api/webui/')) return baseFetch(input, options);
  if (fixture.unauthorized) {
    return Promise.resolve(Response.json({detail:'合成会话失效'}, {status:401}));
  }
  if (path.endsWith('/workbench-ids/status')) {
    return Promise.resolve(Response.json({done:0,total:0,finished:true,error:null}));
  }
  if (path.endsWith('/expression/list')) {
    fixture.reads.push(fixture.expression);
    const item = {id:1,situation:'合成情境',style:fixture.expression,chat_id:'synthetic',
      last_active_time:1,create_date:1,checked:false,modified_by:null};
    const respond = () => Response.json({success:true,data:[item],total:1,page:1,page_size:20});
    if (fixture.hold) return new Promise(resolve => {
      fixture.pending = () => resolve(respond());
      fixture.signal = options?.signal;
    });
    return Promise.resolve(respond());
  }
  const data = path.endsWith('/stats/summary')
    ? {total:1,recent_7days:1,chat_count:1,top_chats:{}} : [];
  return Promise.resolve(Response.json({success:true,data}));
};
"""


@pytest.mark.parametrize("width", [390, 1280])
def test_learning_renders_native_tabs_and_preserves_deep_link(
    tmp_path: Path, built_console: None, width: int
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_FIXTURE)
        _navigate(browser, "/overview")
        _evaluate(browser, "await wait(() => heading('总览'), '总览');")
        _evaluate(
            browser,
            """
if (learningFixture.reads.length) throw Error('总览不应读取学习工作台数据');
document.documentElement.dataset.theme = 'dark';
link('/learning').click();
await wait(() => heading('学习工作台'), '原生工作台标题');
const tabs = [...document.querySelectorAll('[role=tab]')];
if (tabs.map(tab => tab.textContent.trim()).join('|') !== '总览与文本学习|表情包|表达方式|黑话')
  throw Error('学习子域导航不全');
if (learningFixture.reads.length) throw Error('未打开表达页时提前读取表达列表');
tabs[2].click();
await wait(() => text('旧会话合成表达'), '原生表达列表');
if (new URLSearchParams(location.search).get('tab') !== 'expression')
  throw Error('表达页签未写入 URL');
if (document.documentElement.dataset.theme !== 'dark') throw Error('暗色主题丢失');
const oldAssets = performance.getEntriesByType('resource')
  .filter(entry => entry.name.includes('/learning-workbench/'));
if (oldAssets.length)
  throw Error('工作台仍请求旧静态资产');
""",
        )
        browser.command("Page.reload")
        _wait_for_reload(browser)
        _evaluate(
            browser,
            """
await wait(() => heading('学习工作台') && text('旧会话合成表达'), '刷新后恢复表达页签');
link('/overview').click();
await wait(() => heading('总览') && !heading('学习工作台'), '离开学习');
""",
        )


def test_learning_401_preserves_tab_in_login_destination(
    tmp_path: Path, built_console: None
) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 390, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=WORKBENCH_FIXTURE + "window.learningFixture.unauthorized = true;",
        )
        _navigate(browser, "/learning?tab=expression", location="/auth")
        assert browser.evaluate("new URLSearchParams(location.search).get('next')") == (
            "/learning?tab=expression"
        )


def test_learning_logout_clears_workbench_queries(tmp_path: Path, built_console: None) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
    ):
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=WORKBENCH_FIXTURE)
        _navigate(browser, "/auth?next=%2Flearning%3Ftab%3Dexpression", location="/auth")
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
const fixture = learningFixture;
await wait(() => text(fixture.expression), '旧会话表达已经显示');
button('退出登录').click();
await wait(() => heading('登录 Aureus') && text('已退出登录'), '服务端成功退出');
if (text(fixture.expression)) throw Error('退出后旧表达仍然显示');
if ((await fetch('/api/status')).status !== 401) throw Error('服务器仍接受已退出的会话');
""",
        )
        _navigate(browser, "/auth?next=%2Flearning%3Ftab%3Dexpression", location="/auth")
        browser.evaluate("learningFixture.hold = true")
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
const fixture = learningFixture;
await wait(() => fixture.pending, '旧会话请求等待返回');
button('退出登录').click();
await wait(() => heading('登录 Aureus') && text('已退出登录'), '等待请求时退出');
if (fixture.signal?.aborted !== true) throw Error('退出时未取消查询');
fixture.hold = false;
fixture.expression = '新会话合成表达';
""",
        )
        _form(browser, GOOD)
        _evaluate(
            browser,
            """
await wait(() => text('新会话合成表达'), '新会话读取自己的表达');
learningFixture.pending();
await sleep(50);
if (!text('新会话合成表达') || text('旧会话合成表达'))
  throw Error('迟到的旧会话请求覆盖了新会话');
""",
        )
