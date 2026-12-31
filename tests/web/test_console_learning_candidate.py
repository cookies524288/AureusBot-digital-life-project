"""Learning routes, authentication redirects and session isolation in the release console."""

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
if (learningFixture.reads.length) throw Error('总览不应读取学习数据');
document.documentElement.dataset.theme = 'dark';
link('/learning').click();
await wait(() => heading('学习'), '学习页面标题');
const tabs = [...document.querySelectorAll('[role=tab]')];
if (tabs.map(tab => tab.textContent.trim()).join('|') !== '文本学习|表情包|表达方式|黑话')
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
await wait(() => heading('学习') && text('旧会话合成表达'), '刷新后恢复表达页签');
link('/overview').click();
await wait(() => heading('总览') && !heading('学习'), '离开学习');
""",
        )


SCOPE_FIXTURE = (
    WORKBENCH_FIXTURE
    + """
const original = window.fetch;
const web = '["web","local"]';
const settings = '["web","","local","local",""]';
const qq = '["qq","bot","group","room",""]';
Object.assign(fixture, {web, qq, settings, paths:[], writes:[], allowed:false, directoryReads:0});
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  const path = url.pathname;
  if (path.startsWith('/api/sessions/')) {
    fixture.writes.push([decodeURIComponent(path), options.method, JSON.parse(options.body)]);
    if (fixture.reject) return Response.json({detail:'合成保存失败'}, {status:422});
    if (fixture.delay) await new Promise(resolve => { fixture.resume = resolve });
    fixture.allowed = JSON.parse(options.body).learning_enabled;
    return Response.json({learning_enabled:fixture.allowed});
  }
  if (path.startsWith('/api/webui/')) fixture.paths.push(url);
  if (path.endsWith('/chats')) {
    fixture.directoryReads++;
    if (fixture.failRead) return Response.json({detail:'会话读取失败'}, {status:503});
    return Response.json({success:true,data:[
      {chat_id:web,session_id:web,chat_name:'合成网页',settings_scope:settings,
        learning_enabled:fixture.allowed,enable_learning:false,use_expression:true,
        expression_count:3,jargon_count:7},
      {chat_id:qq,session_id:qq,chat_name:'合成群聊',settings_scope:qq,
        learning_enabled:false,enable_learning:false,use_expression:true},
      {chat_id:'old',session_id:'old',chat_name:'历史聊天',is_legacy:true},
    ]});
  }
  if (path.endsWith('/jargon/list')) {
    return Response.json({success:true,total:1,data:[{
      id:2,content:'合成黑话',meaning:'合成含义',count:1,is_enabled:true,is_jargon:true,
    }]});
  }
  return original(input, options);
};
"""
)


@pytest.mark.parametrize("width", [390, 1280])
def test_learning_shared_directory_and_session_switch(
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
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=SCOPE_FIXTURE)
        _navigate(
            browser,
            "/learning?tab=expression&expressionBrowse=group&expressionScope=group%3A1"
            "&expressionPage=2&expressionSearch=abc&expressionSort=created",
            location="/learning",
        )
        _evaluate(
            browser,
            """
const f = learningFixture;
const control = () => document.querySelector('.ui-collection-content input[role=switch]');
const items = () => [...document.querySelectorAll('.ui-collection-sidebar .ui-directory-choice')];
const current = index => items()[index]?.getAttribute('aria-current') === 'true';
const list = name => f.paths.findLast(url =>
  url.pathname.endsWith('/' + name + '/list'))?.searchParams;
const directory = async (label, count) => {
  const scope = '[role=navigation][aria-label="' + label + '浏览范围"]';
  await wait(() => document.querySelector(scope) && items().length === 4, label + '来源');
  const summary = document.querySelector('.ui-collection-sidebar summary');
  if (innerWidth < 820) {
    if (!summary?.textContent.includes('全部聊天')) throw Error('Missing collapsed scope');
    const details = summary.closest('details');
    summary.click();
    // 目录展开时会推移下方的授权开关，等原生内容区域停止裁切再操作。
    await wait(() => details.open &&
      getComputedStyle(details, '::details-content').overflow === 'visible',
      label + '来源目录展开');
  }
  if (!current(0) || control() || !items()[0].textContent.includes('全部聊天') ||
      items()[1].querySelector(':scope > .ui-badge').textContent !== count)
    throw Error('Unexpected directory state');
};
await directory('表达方式', '3');
await wait(() => text(f.expression), '表达列表');
if (list('expression').has('chat_id') || list('expression').has('chat_ids') || text('共享组'))
  throw Error('Obsolete group source survived');
document.querySelector('ul[aria-label="表达方式列表"] input').click();
await wait(() => button('取消选择'), '选择表达');
items()[1].click();
await wait(() => current(1) && control() &&
  list('expression').get('chat_id') === f.web, '网页表达');
const params = list('expression');
if (params.get('page') !== '1' || params.get('search') !== 'abc' ||
    params.get('sort_by') !== 'created' || button('取消选择') || control().checked ||
    !text('允许学习表达与黑话')) throw Error('Expression scope');
f.delay = true;
control().click();
await wait(() => f.resume && control().disabled, '写入时禁用开关');
items()[2].click();
await wait(() => current(2) && control() && !control().disabled, '切换至群聊');
const reads = f.directoryReads;
f.resume();
await wait(() => f.directoryReads > reads, '更新会话目录');
if (control().checked) throw Error('A late save changed a different chat');
items()[1].click();
await wait(() => current(1) && control()?.checked && text('当前来源受限'), '学习授权和来源限制');
items()[3].click();
await wait(() => current(3) && !control(), '历史来源只读');
button('黑话').click();
await directory('黑话', '7');
await wait(() => text('合成黑话'), '黑话列表');
document.querySelector('ul[aria-label="黑话列表"] input').click();
await wait(() => button('清除选择'), '选择黑话');
items()[1].click();
await wait(() => current(1) && control()?.checked && list('jargon').get('session_id') === f.web &&
  !button('清除选择'), '黑话沿用学习授权');
f.delay = false;
control().click();
await wait(() => !control()?.checked && button('撤销学习授权变更'), '关闭并提供撤销');
button('撤销学习授权变更').click();
await wait(() => control()?.checked && !control().disabled && text('当前来源受限'),
  '撤销恢复授权，不放开来源');
f.reject = true;
// 窄屏目录展开后，卡片仍会向下移动。等开关及其祖先动画结束再比较失败前后的位置。
control().scrollIntoView({block:'center', behavior:'instant'});
await new Promise(requestAnimationFrame);
await wait(() => {
  for (let node = control(); node; node = node.parentElement)
    if (node.getAnimations().length) return false;
  return true;
}, '学习授权开关位置稳定');
const beforeFailure = control().getBoundingClientRect();
control().click();
await wait(() => findCornerNotice('bottom', '合成保存失败') && control().checked &&
  !control().disabled, '保留原值');
const afterFailure = control().getBoundingClientRect();
if (beforeFailure.x !== afterFailure.x || beforeFailure.y !== afterFailure.y ||
    document.querySelector('.ui-region-feedback[aria-label=学习授权]'))
  throw Error('授权失败提示占位或开关跳动');
f.reject = false;
f.failRead = true;
control().click();
await wait(() => !control() && text('会话读取失败') && button('重新读取会话'), '隐藏过期授权');
f.failRead = false;
button('重新读取会话').click();
await wait(() => control() && !control().checked && !control().disabled &&
  !findCornerNotice('bottom', '合成保存失败') && !text('会话读取失败'), '重新读取已关闭的学习授权');
if (!text('召回：开启')) throw Error('Recall changed');
items()[0].click();
await wait(() => current(0) && !control() && !list('jargon').has('session_id'), '恢复全部聊天');
if (f.paths.some(url => /groups|disable-language/.test(url.pathname)))
  throw Error('Obsolete request');
const expected = [true,false,true,false,false].map(value =>
  ['/api/sessions/' + f.settings + '/settings', 'PATCH', {learning_enabled:value,expected:!value}]);
if (JSON.stringify(f.writes) !== JSON.stringify(expected))
  throw Error('Unexpected permission writes');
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
