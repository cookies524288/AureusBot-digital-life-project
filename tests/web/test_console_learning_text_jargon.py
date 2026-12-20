"""正式静态包中文本学习和黑话管理的关键交互。"""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import (
    _console_browser,
    _console_service,
    _evaluate,
    _navigate,
)
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

LEARNING_FIXTURE = """
const baseFetch = window.fetch;
const calls = window.learningCalls = [];
let marked = false;
const jargon = () => ({id: 44, entry_key: 'fixture-jargon',
  content: '合成冰桥', meaning: '穿越冰面',
  chat_name: '合成会话', chat_names: ['合成会话'],
  session_id: 'fixture-chat', session_ids: ['fixture-chat'],
  count: 2, is_global: true, is_jargon: marked, jargon_status: marked ? 'confirmed' : 'candidate',
  is_complete: true, created_by: 'AI', created_timestamp: 1,
  updated_timestamp: null, is_enabled: true});
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  const path = url.pathname;
  if (!path.startsWith('/api/webui/') && path !== '/api/resources/learning')
    return baseFetch(input, options);
  const body = options?.body ? JSON.parse(options.body) : undefined;
  calls.push({path, body, search: Object.fromEntries(url.searchParams)});
  switch (path) {
    case '/api/webui/workbench-ids/status':
      return Response.json({done: 5, total: 5, finished: true, error: null});
    case '/api/webui/learning/text/prepare':
      return Response.json({chunks: ['合成文段甲', '合成文段乙']});
    case '/api/webui/learning/text/extract':
      if (body.text === '合成文段甲') await new Promise(resolve => window.finishFirst = resolve);
      if (body.text === '合成文段乙' && !calls.some(call => call.retried)) {
        calls.at(-1).retried = true;
        return Response.json({detail: '合成段落错误'}, {status: 502});
      }
      return Response.json({candidates: [{title: '合成候选', description: '合成候选义',
        evidence: body.text}]});
    case '/api/webui/jargon/import':
      return Response.json({success: true, imported_count: 1, skipped_count: 0, failed_count: 0});
    case '/api/webui/jargon/list':
      return Response.json({success: true, data: [jargon()], total: 1, page: 1, page_size: 20});
    case '/api/webui/jargon/chats':
      return Response.json({success: true, data: [{session_id: 'fixture-chat',
        chat_name: '合成会话', jargon_count: 1}]});
    case '/api/webui/jargon/stats/summary':
      return Response.json({success: true, data: {total: 1, pending: marked ? 0 : 1,
        confirmed_jargon: Number(marked)}});
    case '/api/webui/jargon/44':
      return Response.json({success: true, data: jargon()});
    case '/api/resources/learning':
      return Response.json({items: [{entry_key: 'fixture-jargon', example: '合成证据上下文',
        evidence_ids: [11, 12], source_refs: [], package_source: null}], next_offset: null});
    case '/api/webui/jargon/batch/set-jargon':
      marked = body.is_jargon;
      return Response.json({success: true, changed: 1});
    default:
      return Response.json({detail: `测试没有提供 ${path}`}, {status: 404});
  }
};
"""


def test_learning_text_and_jargon_actions(tmp_path: Path, built_console: None) -> None:
    with (
        _console_service(tmp_path, ready_password=True) as service,
        _console_browser(tmp_path / "chrome", service.origin, 1280, 800) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).is_success
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=LEARNING_FIXTURE)
        _navigate(browser, "/learning?tab=overview&learningKind=jargon", location="/learning")
        _evaluate(
            browser,
            """
await wait(() => text('工作台 ID 整理完成（5 / 5）'), '工作台 ID 进度');
const textarea = await wait(() => [...document.querySelectorAll('textarea')]
  .find(node => node.getClientRects().length), '学习文段输入');
const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
setValue.call(textarea, '合成长文');
textarea.dispatchEvent(new Event('input', {bubbles: true}));
(await wait(() => button('预览分段'), '本地预览')).click();
const start = await wait(() => button('调用模型提取'), '完成预览');
if (learningCalls.some(call => call.path.endsWith('/extract')) || !text('产生费用'))
  throw Error('Preview must precede extraction and disclose cost');
button('更换文段').click();
(await wait(() => button('预览分段'), '取消后可返回文段')).click();
(await wait(() => button('调用模型提取'), '再次预览')).click();
await wait(() => window.finishFirst, '正在提取首段');
const switchKind = name => document.querySelector('[aria-label="学习类型"]')
  .querySelectorAll('button')[name === 'expression' ? 0 : 1].click();
switchKind('expression');
(await wait(() => button('当前段完成后暂停'), '另一学习类型可控制任务')).click();
await wait(() => text('即将暂停'), '确认暂停请求');
window.finishFirst();
await wait(() => text('已处理 1 / 2 段') && text('已保留进度'), '未启动下一段');
if (learningCalls.filter(call => call.path.endsWith('/extract')).length !== 1 ||
    learningCalls.some(call => call.path.endsWith('/import'))) throw Error('未执行的操作发生写入');
switchKind('jargon');
(await wait(() => button('继续学习'), '保留进度')).click();
const retry = await wait(() => button('重试第 2 段'), '失败段可以重试');
if (!text('合成段落错误')) throw Error('未显示该段的后端错误');
retry.click();
await wait(() => text('学习完成') && text('2 / 2 段'), '重试后任务完成');
button('不标注来源').click();
(await wait(() => button('导入所选（1）'), '跨段去重后只导入一条候选')).click();
await wait(() => text('成功导入 1 条'), '导入候选结果');
const prepare = learningCalls.find(call => call.path.endsWith('/text/prepare'));
const extracts = learningCalls.filter(call => call.path.endsWith('/text/extract'));
const receipt = learningCalls.find(call => call.path.endsWith('/jargon/import'));
if (prepare.body.text !== '合成长文' || extracts.length !== 3 || extracts[0].body.kind !== 'jargon'
  || extracts[1].body.text !== '合成文段乙' || extracts[2].body.text !== '合成文段乙')
  throw Error('分段学习请求序列错误');
if (!receipt.body.is_global || receipt.body.target_session_ids.length
    || receipt.body.jargons.length !== 1
    || receipt.body.jargons[0].content !== '合成候选')
  throw Error('候选导入请求不正确');
const tabs = [...document.querySelectorAll('[role=tab]')];
tabs.find(tab => tab.textContent.trim() === '黑话').click();
await wait(() => text('合成冰桥') && text('穿越冰面'), '黑话列表');
document.querySelector('button[aria-label="详情与编辑黑话 44"]').click();
const summary = await wait(() => [...document.querySelectorAll('dialog[open] summary')]
  .find(node => node.textContent === '证据与上下文'), '黑话证据入口');
summary.click();
await wait(() => text('合成证据上下文') && text('消息编号：11、12'), '显示匹配条目的证据');
button('关闭').click();
document.querySelector('[aria-label="选择 合成冰桥"]').click();
button('批量设为黑话').click();
const markedBadge = () =>
  document.querySelector('[aria-label="黑话列表"] .ui-badge[data-tone="ok"]');
await wait(() => text('已更新 1 条黑话的定性。') && markedBadge()?.textContent === '黑话',
  '批量标记后刷新黑话列表');
document.querySelector('[aria-label="选择 合成冰桥"]').click();
button('批量取消黑话').click();
await wait(() => text('已更新 1 条黑话的定性。') && !markedBadge(),
  '取消标记后刷新');
const assignments = learningCalls.filter(call => call.path.endsWith('/batch/set-jargon'))
  .map(call => call.body);
const expected = [{ids:[44],is_jargon:true},{ids:[44],is_jargon:false}];
if (JSON.stringify(assignments) !== JSON.stringify(expected))
  throw Error('批量定性请求不正确');
""",
        )
