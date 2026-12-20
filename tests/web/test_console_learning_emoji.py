"""正式学习工作台的表情筛选、审批、缩略图与上传交互。"""

from pathlib import Path

import httpx
import pytest

from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _console_service, _evaluate, _navigate
from tests.web.test_console_browser import built_console as built_console
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

EMOJI_FIXTURE = """
const baseFetch = window.fetch;
const revokeUrl = URL.revokeObjectURL.bind(URL);
const fixture = window.emojiFixture = { calls: [], thumbnailReads: 0, revoked: [] };
URL.revokeObjectURL = url => { fixture.revoked.push(url); revokeUrl(url); };
const gif = 'R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
const bytes = () => Uint8Array.from(atob(gif), value => value.charCodeAt(0));
const row = { id: 17, entry_key: `asset:${'a'.repeat(64)}`, emoji_hash: 'a'.repeat(64),
  format: 'gif', description: '合成表情示例', emotion: '笑', query_count: 7, usage_count: 2,
  record_time: 1, register_time: null, last_used_time: null, is_registered: false, is_banned: false,
  status: 'known', review: 'unreviewed', waiting_registration: false,
  registration_block_reason: null };
window.fetch = async (input, options) => {
  const url = new URL(input instanceof Request ? input.url : input, location.origin);
  const path = url.pathname;
  if (!path.startsWith('/api/webui/emoji/')) return baseFetch(input, options);
  const call = { path, params: Object.fromEntries(url.searchParams),
    method: options?.method ?? 'GET' };
  fixture.calls.push(call);
  if (path.endsWith('/list')) {
    const match = (!call.params.status || call.params.status === row.status)
      && (!call.params.review || call.params.review === row.review);
    return Response.json({ success: true, data: match ? [row] : [], total: Number(match) });
  }
  if (path.endsWith('/stats/summary')) return Response.json({ success: true, data: {
    total: 1, adopted: 0, known: 0, unknown: 0, discarded: 0, [row.status]: 1,
    candidate_count: Number(row.is_registered), formats: { gif: 1 },
    registration_limit: 1, review_auto_register: false,
  } });
  if (path.endsWith('/thumbnail')) {
    if (!url.searchParams.has('original') && ++fixture.thumbnailReads === 1)
      return new Response(null, { status: 202, headers: { 'Retry-After': '1' } });
    return new Response(bytes(), { headers: { 'Content-Type': 'image/gif' } });
  }
  if (path.endsWith('/review')) {
    call.body = JSON.parse(options.body);
    Object.assign(row, { review: call.body.verdict, waiting_registration: true });
    return Response.json({ success: true, data: row, message: '已审核、待登记：登记容量已满。' });
  }
  if (path.endsWith('/17/register')) {
    Object.assign(row, { review: 'approved', status: 'adopted', is_registered: true });
    return Response.json({ success: true, data: row, message: '表情包已登记。' });
  }
  if (path.endsWith('/17/ban')) {
    Object.assign(row, { is_banned: true, status: 'discarded', is_registered: false });
    return Response.json({ success: true, data: row, message: '表情包已封禁。' });
  }
  if (path.endsWith('/thumbnail-cache/stats')) return Response.json({ success: true, total_count: 1,
    total_size_mb: 0.02, emoji_count: 1, coverage_percent: 100 });
  if (path.endsWith('/thumbnail-cache/cleanup')) return Response.json({ success: true,
    message: '缓存清理完成。', cleaned_count: 1, kept_count: 0 });
  if (path.endsWith('/upload')) {
    const form = options.body;
    call.file = form.get('file')?.name;
    call.description = form.get('description');
    call.contentType = new Headers(options.headers).get('Content-Type');
    return Response.json({ success: true, digest: row.emoji_hash,
      created: true, registered: false });
  }
  throw Error(`意外的表情请求 ${path}`);
};
fixture.setUpload = () => {
  const field = document.querySelector('dialog[open] [type=file]');
  const data = new DataTransfer();
  data.items.add(new File([bytes()], '合成.gif', { type: 'image/gif' }));
  field.files = data.files;
  field.dispatchEvent(new Event('change', { bubbles: true }));
};
"""


def test_learning_emoji_native_approval_thumbnail_and_maintenance(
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
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=EMOJI_FIXTURE)
        _navigate(
            browser, "/learning?tab=emoji&emojiStatus=all&emojiFormat=gif", location="/learning"
        )
        _evaluate(
            browser,
            """
const card = await wait(() => [...document.querySelectorAll('[aria-label="表情包 #17"]')]
  .find(item => item.innerText.includes('合成表情示例')), '表情列表加载');
const tile = card.querySelector('button[aria-label="查看表情包 #17"]');
tile.scrollIntoView({block:'center'});
const image = await wait(() => tile.querySelector('img')?.naturalWidth && tile.querySelector('img'),
  '收到 202 后重新加载缩略图');
if (emojiFixture.thumbnailReads !== 2) throw Error('缩略图请求数量错误');
if (!image.src.startsWith('blob:')) throw Error('未使用缩略图预览地址');
const status = document.querySelector('.learning-emoji-toolbar select[aria-label="表情包状态"]');
if (!status?.offsetWidth || text('通过后自动登记') || text('封禁即停用'))
  throw Error('Expected compact toolbar with visible status');
const choose = async value => {
  status.value = value;
  status.dispatchEvent(new Event('change', {bubbles:true}));
  await wait(() => emojiFixture.calls.some(call => call.path.endsWith('/list')
    && call.params.status === value && call.params.format === 'gif' && call.params.page === '1')
    && new URLSearchParams(location.search).get('emojiStatus') === value, 'Switch status');
};
const action = name => document.querySelector(`button[aria-label="${name}表情包 #17"]`);
await choose('known');
await wait(() => action('通过')?.disabled === false, 'Recognized sticker');
for (const name of ['通过', '封禁'])
  if (action(name).textContent || !action(name).querySelector('svg')) throw Error('Expected icon');
action('通过').click();
await wait(() => !action('通过') && text('登记 1 / 1')
  && status.selectedOptions[0].textContent === '已识别 (0)', 'Register and leave recognized');
await choose('adopted');
await wait(() => action('通过')?.disabled && action('封禁')?.disabled === false,
  'Registered sticker');
action('封禁').click();
await wait(() => !action('封禁') && text('登记 0 / 1')
  && status.selectedOptions[0].textContent === '已登记 (0)', 'Ban and release slot');
await choose('discarded');
await wait(() => action('封禁')?.disabled && action('通过')?.disabled, 'No implicit unban');
const writes = emojiFixture.calls.filter(call => call.method !== 'GET');
if (writes.map(call => call.method + ' ' + call.path).join(',') !==
    'POST /api/webui/emoji/17/register,POST /api/webui/emoji/17/ban') throw Error('Wrong actions');
document.querySelector('button[aria-label="筛选与布局"]').click();
await wait(() => document.querySelector('dialog[open] select'), '打开表情包筛选');
if (document.querySelector('dialog[open] option[value="known"]')) throw Error('Duplicate status');
const select = [...document.querySelectorAll('label')]
  .find(label => label.textContent === '审批').control;
select.value = 'approved'; select.dispatchEvent(new Event('change', {bubbles:true}));
await wait(() => emojiFixture.calls.some(call =>
  call.path.endsWith('/list') && call.params.review === 'approved'),
  '列表请求采用审批筛选');
if (new URLSearchParams(location.search).get('emojiReview') !== 'approved')
  throw Error('审批筛选未写入 URL');
""",
        )
        _evaluate(
            browser,
            """
button('完成').click();
await wait(() => !document.querySelector('dialog[open]'), '完成筛选');
document.querySelector('button[aria-label="表情包工具"]').click();
(await wait(() => button('缩略图缓存'), '表情包维护入口')).click();
await wait(() => text('已缓存 1 / 1 张'), '缓存统计');
button('清理孤立缓存').click();
await wait(() => text('清理 1 张，保留 0 张。'), '缓存清理回执');
if (!emojiFixture.calls.some(call => call.path.endsWith('/cleanup') && call.method === 'POST'))
  throw Error('缓存清理请求错误');
button('关闭').click();
await wait(() => !document.querySelector('dialog[open]'), '缓存对话框关闭');
document.querySelector('button[aria-label="新增表情包"]').click();
await wait(() => document.querySelector('dialog[open] [type=file]'), '上传对话框打开');
emojiFixture.setUpload();
const upload = await wait(() => [...document.querySelectorAll('dialog[open] button')]
  .find(item => item.textContent === '上传'), '上传按钮');
if (!upload.disabled) throw Error('缺少情绪标签时仍可上传');
const preview = await wait(() => document.querySelector('dialog[open] img[alt="合成.gif"]'),
  '选图预览');
const previewUrl = preview.src;
const tags = [...document.querySelectorAll('dialog[open] label')]
  .find(label => label.textContent === '合成.gif').control;
const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
setValue.call(tags, ' 开心，友好 '); tags.dispatchEvent(new Event('input', {bubbles:true}));
await wait(() => !upload.disabled,
  '填写标签后可以上传');
upload.click();
await wait(() => text('上传完成 1 / 1 项'), '显示上传回执');
const call = emojiFixture.calls.find(call => call.path.endsWith('/upload'));
if (call?.file !== '合成.gif' || call.description !== '开心,友好' || call.contentType !== null)
  throw Error('表情表单字段或 multipart 边界错误');
button('关闭').click();
await wait(() => emojiFixture.revoked.includes(previewUrl), '关闭上传后释放预览');
const tile = document.querySelector('[aria-label="查看表情包 #17"]');
tile.scrollIntoView({block:'center'});
const image = await wait(() => tile.querySelector('img'), '上传后仍能查看缩略图');
const thumbnailUrl = image.src;
link('/overview').click();
await wait(() => emojiFixture.revoked.includes(thumbnailUrl), '离开工作台后释放缩略图');
""",
        )


def test_learning_emoji_viewport_paging_and_filtered_review(
    tmp_path: Path, built_console: None
) -> None:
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
        browser.command(
            "Page.addScriptToEvaluateOnNewDocument",
            source=EMOJI_FIXTURE
            + """
const originalFetch = window.fetch;
fixture.pages = [];
fixture.rows = [row, ...Array.from({length:40}, (_,i) => ({...row, id:i+18}))];
row.description = '合成表情说明'.repeat(40);
window.fetch = (input, options) => {
  const url = new URL(input, location.origin);
  if (url.pathname === '/api/webui/emoji/list') {
    const page = Number(url.searchParams.get('page'));
    const size = Number(url.searchParams.get('page_size'));
    fixture.pages.push({page, size});
    const rows = fixture.rows.filter(item => item.review === url.searchParams.get('review'));
    return Response.json({success:true, total:rows.length,
      data:rows.slice((page-1)*size,page*size)});
  }
  if (url.pathname === '/api/webui/emoji/17') return Response.json({success:true, data:row});
  if (url.pathname.endsWith('/thumbnail')) return baseFetch('/assets/organ-tile.png');
  return originalFetch(input,options);
};
""",
        )
        _navigate(browser, "/learning?tab=emoji&emojiReview=unreviewed", location="/learning")
        geometry = """
const cards = () => [...document.querySelectorAll('.learning-emoji-card')];
const measured = () => cards().length && cards().every(el => el.querySelector('img')?.naturalWidth);
const inspect = () => {
  const route = document.querySelector('.console-route');
  const pager = document.querySelector('form[aria-label="表情包分页"]');
  if (route.scrollHeight > route.clientHeight || route.scrollWidth > route.clientWidth ||
    pager.getBoundingClientRect().bottom > route.getBoundingClientRect().bottom)
    throw Error('Paging requires scrolling');
  const first = cards()[0].getBoundingClientRect();
  for (const card of cards()) {
    const rect = card.getBoundingClientRect();
    const frame = card.querySelector('figure').getBoundingClientRect();
    const image = card.querySelector('img');
    const box = image.getBoundingClientRect();
    if (Math.abs(first.width - rect.width) > 1 || Math.abs(first.height - rect.height) > 1 ||
        box.top < frame.top || box.bottom > frame.bottom ||
        getComputedStyle(image).objectFit !== 'contain')
      throw Error('Card or image bounds');
    for (const el of card.querySelectorAll('.learning-emoji-actions, .learning-emoji-pick'))
      if (el.getBoundingClientRect().top < frame.bottom) throw Error('Action covers preview');
  }
};
"""
        _evaluate(
            browser,
            geometry
            + """
await wait(measured, 'Desktop images');
inspect();
const fixture = emojiFixture;
fixture.desktop = fixture.pages.at(-1).size;
if (fixture.desktop !== cards().length || fixture.desktop <= 1)
  throw Error('Result count does not match requested page size');
if (cards()[0].querySelector('figure').clientHeight < 158) throw Error('Preview too small');
cards()[0].querySelector('.learning-emoji-body').click();
await wait(() => document.querySelector('dialog[open]')?.innerText
  .includes('合成表情说明'.repeat(40)),
  'Full text');
button('通过').click();
await wait(() => text('已审核、待登记：登记容量已满。') && text('40 项'), 'Review feedback');
const call = fixture.calls.find(call => call.path.endsWith('/review'));
if (call?.method !== 'PATCH' || call.body.verdict !== 'approved') throw Error('Wrong review');
button('关闭').click();
await wait(() => !document.querySelector('dialog[open]'), 'Detail closed');
await wait(() => !document.querySelector('[aria-label="表情包 #17"]') &&
  text('40 项'), 'Filtered review readback');
button('下一页').click();
await wait(() => fixture.pages.at(-1).page === 2 && measured(), 'Second page');
fixture.anchor = cards()[0].getAttribute('aria-label');
""",
        )
        browser.command(
            "Emulation.setDeviceMetricsOverride",
            width=390,
            height=844,
            mobile=True,
            deviceScaleFactor=1,
        )
        _evaluate(
            browser,
            geometry
            + """
const fixture = emojiFixture;
await wait(() => fixture.pages.at(-1).size < fixture.desktop &&
  cards().length === fixture.pages.at(-1).size && measured() &&
  cards().some(card => card.getAttribute('aria-label') === fixture.anchor), 'Resize anchor');
inspect();
const reads = fixture.pages.length;
await sleep(200);
if (reads !== fixture.pages.length) throw Error('Layout request loop');
const first = cards()[0].getBoundingClientRect();
fixture.rows.length = (fixture.pages.at(-1).page - 1) * cards().length + 2;
document.querySelector('[aria-label="刷新表情包"]').click();
await wait(() => cards().length === 1 && measured(), 'Sparse final page');
const last = cards()[0].getBoundingClientRect();
if (Math.abs(first.width - last.width) > 1 || Math.abs(first.height - last.height) > 1)
  throw Error('Sparse grid changed dimensions');
inspect();
""",
        )
