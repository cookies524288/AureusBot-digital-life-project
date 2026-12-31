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
const status = document.querySelector('.ui-asset-toolbar select[aria-label="表情包状态"]');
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
const metric = (label, value) => [...document.querySelectorAll('dialog[open] .ui-metrics dt')]
  .some(term => term.textContent === label && term.nextElementSibling.textContent === value);
await wait(() => metric('已缓存', '1 / 1 张'), '缓存统计');
button('清理孤立缓存').click();
await wait(() => metric('清理', '1 张') && metric('保留', '0 张'), '缓存清理回执');
if (!emojiFixture.calls.some(call => call.path.endsWith('/cleanup') && call.method === 'POST'))
  throw Error('缓存清理请求错误');
button('关闭').click();
await wait(() => !document.querySelector('dialog[open]'), '缓存对话框关闭');
document.querySelector('button[aria-label="新增表情包"]').click();
await wait(() => document.querySelector('dialog[open] [type=file]'), '上传对话框打开');
emojiFixture.setUpload();
const upload = await wait(() => [...document.querySelectorAll('dialog[open] button')]
  .find(item => item.ariaLabel === '上传'), '上传按钮');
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
        _console_browser(tmp_path / "chrome", service.origin, 1560, 990) as browser,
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
  if (url.pathname.endsWith('/thumbnail')) {
    const canvas = document.createElement('canvas');
    const wide = Number(url.pathname.split('/').at(-2)) % 2;
    canvas.width = wide ? 640 : 48;
    canvas.height = wide ? 48 : 640;
    canvas.getContext('2d').fillRect(0, 0, canvas.width, canvas.height);
    return new Promise(resolve => canvas.toBlob(blob => resolve(new Response(blob))));
  }
  return originalFetch(input,options);
};
""",
        )
        _navigate(browser, "/learning?tab=emoji&emojiReview=unreviewed", location="/learning")
        geometry = """
const cards = () => [...document.querySelectorAll('.ui-asset-card')];
const measured = () => cards().length && cards().every(el => el.querySelector('img')?.naturalWidth);
const hit = el => {
  const r = el.getBoundingClientRect();
  if (el.disabled || el.ariaDisabled === 'true' ||
      !el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)))
    throw Error(`Unreachable ${el.ariaLabel || el.innerText} at ${innerWidth}x${innerHeight}`);
  return el;
};
const inspect = async () => {
  const route = document.querySelector('.console-route');
  await document.fonts.ready;
  await Promise.allSettled(route.getAnimations({subtree:true})
    .filter(a => Number.isFinite(a.effect.getComputedTiming().endTime)).map(a => a.finished));
  const pager = document.querySelector('form[aria-label="表情包分页"]');
  const grid = document.querySelector('.ui-asset-grid');
  await wait(() => !grid.closest('[inert]'), 'Interactive page');
  const tabs = grid.closest('.ui-tabs[data-card-viewport]');
  const gutter = parseFloat(getComputedStyle(route).paddingBottom);
  for (let el = grid; el; el = el.parentElement) {
    // 页签面板向下借用页面留白绘制阴影，只有允许阴影透出的外层才包含这段高度。
    const style = getComputedStyle(el);
    const check = el === grid || el === route || el.matches('.ui-asset-workspace');
    const shadow = !check && style.overflowY === 'visible' && el.contains(tabs) ? gutter : 0;
    if (el.scrollHeight - shadow > el.clientHeight + 1 ||
        ((check || style.overflowX !== 'visible') && el.scrollWidth > el.clientWidth + 1))
      throw Error(`Overflow in ${el.className} at ${innerWidth}x${innerHeight}: ` +
        `${el.scrollWidth}x${el.scrollHeight} in ${el.clientWidth}x${el.clientHeight}`);
    if (el === route) break;
  }
  const footer = pager.getBoundingClientRect();
  if (!footer.height || footer.bottom > Math.min(innerHeight, route.getBoundingClientRect().bottom))
    throw Error('Paging requires scrolling');
  for (const name of ['搜索表情包', '筛选与布局', '表情包状态'])
    hit(document.querySelector(`[aria-label="${name}"]`));
  const first = cards()[0].getBoundingClientRect();
  for (const card of cards()) {
    const rect = card.getBoundingClientRect();
    const frame = card.querySelector('figure').getBoundingClientRect();
    const image = card.querySelector('img');
    const box = image.getBoundingClientRect();
    if (Math.abs(first.width - rect.width) > 1 || Math.abs(first.height - rect.height) > 1 ||
        rect.bottom > footer.top || rect.top < grid.getBoundingClientRect().top - 1 ||
        Math.min(box.width, box.height) < 44 || box.top < frame.top || box.bottom > frame.bottom ||
        box.left < frame.left || box.right > frame.right ||
        getComputedStyle(image).objectFit !== 'contain')
      throw Error('Card or image bounds');
    for (const el of card.querySelectorAll('.ui-asset-actions, .ui-asset-pick, .ui-asset-info')) {
      const r = el.getBoundingClientRect();
      if (r.top < frame.bottom && r.left < frame.right) throw Error('Action covers preview');
    }
    hit(card.querySelector('.ui-asset-open'));
    hit(card.querySelector('.ui-asset-info'));
    hit(card.querySelector('.ui-asset-check'));
    const actions = [...card.querySelectorAll('.ui-asset-actions button')]
      .map(button => hit(button).getBoundingClientRect());
    if (actions.length !== 3) throw Error('Missing review actions');
    const end = rect.right - actions.at(-1).right;
    if (end < 0 || end > 12 || actions.some(action =>
      !action.width || !action.height || action.width > 32 || action.height > 32 ||
      Math.abs(rect.bottom - action.bottom - end) > 1))
      throw Error(`Expected compact actions inset by ${end}px at ${innerWidth}: ` +
        actions.map(a => `${a.width}x${a.height} bottom=${rect.bottom-a.bottom}`));
  }
};
"""
        _evaluate(
            browser,
            geometry
            + """
await wait(measured, 'Desktop images');
await inspect();
const fixture = emojiFixture;
fixture.desktop = fixture.pages.at(-1).size;
if (fixture.desktop !== cards().length || fixture.desktop <= 1)
  throw Error('Result count does not match requested page size');
if (cards().at(-1).getBoundingClientRect().top < cards()[0].getBoundingClientRect().bottom - 1)
  throw Error('Expected multiple complete desktop rows');
const images = cards().map(card => card.querySelector('img'));
if (!images.some(img => img.naturalWidth > img.naturalHeight) ||
    !images.some(img => img.naturalWidth < img.naturalHeight)) throw Error('Missing aspect ratio');
const nextPage = button('下一页').getBoundingClientRect();
cards()[0].querySelector('.ui-asset-info').click();
await wait(() => document.querySelector('dialog[open]')?.innerText
  .includes('合成表情说明'.repeat(40)),
  'Full text');
button('通过').click();
await wait(() => findCornerNotice('top', '已审核、待登记：登记容量已满。') &&
  text('40 项'), 'Review feedback');
const call = fixture.calls.find(call => call.path.endsWith('/review'));
if (call?.method !== 'PATCH' || call.body.verdict !== 'approved') throw Error('Wrong review');
button('关闭').click();
await wait(() => !document.querySelector('dialog[open]'), 'Detail closed');
await wait(() => !document.querySelector('[aria-label="表情包 #17"]') &&
  text('40 项'), 'Filtered review readback');
const afterReview = button('下一页').getBoundingClientRect();
if (nextPage.x !== afterReview.x || nextPage.y !== afterReview.y ||
    document.querySelector('.ui-collection-feedback')) throw Error('Review changed pager layout');
button('下一页').click();
await wait(() => fixture.pages.at(-1).page === 2 && measured() &&
  !document.querySelector('.ui-asset-grid').inert, 'Second page');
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
await inspect();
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
await inspect();
""",
        )
        for width, height in ((1280, 800), (1280, 720), (1024, 640), (360, 740), (640, 480)):
            browser.command(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                mobile=width < 500,
                deviceScaleFactor=1,
            )
            _navigate(
                browser,
                "/learning?tab=emoji&emojiReview=unreviewed&emojiSize=96",
                location="/learning",
            )
            _evaluate(
                browser,
                geometry
                + """
await wait(measured, 'Thumbnails with explicit page size');
const size = emojiFixture.pages.at(-1).size;
if (size >= 96 || size !== cards().length) throw Error('Page size exceeded visible capacity');
if (innerHeight === 800 && cards()[0].querySelector('figure').clientHeight < 158)
  throw Error('Preview too small');
await inspect();
if (innerWidth === 640 && innerHeight === 480) {
  const first = cards()[0].ariaLabel;
  hit(button('下一页')).click();
  await wait(() => emojiFixture.pages.at(-1).page === 2 && measured() &&
    cards()[0].ariaLabel !== first, 'Short window next page');
  await inspect();
  hit(button('上一页')).click();
  await wait(() => measured() && cards()[0].ariaLabel === first, 'Short window previous page');
  await inspect();
}
""",
            )
