"""Exercise the image memory directory in both desktop and narrow authenticated consoles."""

from pathlib import Path
from time import monotonic, sleep

import httpx
import pytest

from aureus.heartbeat.live import LiveEvent
from aureus.web.server import SESSION_COOKIE
from tests.web.test_console_browser import _console_browser, _evaluate, _navigate
from tests.web.test_console_memory_pictures import FIXTURE, _picture_service
from tests.web.test_console_memory_pictures import picture_assets as picture_assets
from tests.web.test_timeline_api import GOOD

pytestmark = pytest.mark.browser

# 保留真实认证、WebSocket、原图目录、路由和查询客户端。
# 仅模拟图片记忆接口，以控制冲突和响应乱序。
CONTROL = """
const nativeFetch = window.fetch;
const base = '/api/resources/image-memory/';
const counts = {occurrences:1, observations:2, links:1, work:1, pending_links:0, history:0,
  reinforcement:0, vectors:1, exclusions:1, surviving_occurrences:10, surviving_owners:3,
  shared_files:1, independent_targets:1};
const details = {dependencies:['work'],owner_kinds:['package','inbox'],target_kinds:['fact']};
const state = window.example = {version:1, calls:[], edits:[], applies:[]};
window.fetch = async (input, init) => {
  const url = new URL(input instanceof Request ? input.url : input, location.href);
  if (!url.pathname.startsWith(base) || state.recheckSession) return nativeFetch(input, init);
  const path = url.pathname.slice(base.length);
  const args = Object.fromEntries(url.searchParams);
  state.calls.push([path, args]);
  if (state.hold) await state.hold;
  if (state.denied) return Response.json({detail:'演示撤权'}, {status:403});
  const revision = 'version-' + state.version;
  const row = {handle:'occurrence-one', occurrence:'occurrence-one',
    revision, occurrence_state:'active',
    kind:'sticker', conversation:'合成会话之非常长的中文群组名称'.repeat(4), sender:'演示用户',
    source:'forward', state:'active', observed_at:null, text:'合成来源', confirmation:null,
    thumbnail:null, score:null, superseded_by:null, target:null};
  const item = {type:'asset', handle:'asset-example', revision, kind:row.kind,
    conversation:row.conversation, sender:row.sender, source:row.source,
    text:'合成图片详情', thumbnail:null, available:false, state:'active',
    last_seen:null, index_status:'ready', occurrences:11, observations:2, links:1};
  if (path === 'items') {
    if (state.readFailure) return Response.json({detail:'目录读回失败'}, {status:500});
    const items = args.q === '空结果' ? [] : [args.view === 'assets' ? item :
      {...item, handle:row.handle, type:'occurrence', occurrences:1}];
    return Response.json({items, total:items.length, next_offset:null, revision,
      write_enabled:false, recall_enabled:true,
      counts:{assets:items.length, occurrences:11, observations:2, links:1},
      conversations:[{key:'conversation-key',label:row.conversation}],senders:[{key:'user-key',label:'演示用户'}]});
  }
  if (path.startsWith('items/')) {
    const ref = path.slice(6);
    const section = args.section;
    const target = ref === 'target-example';
    const group = ref === item.handle;
    const offset = +args.offset;
    const total = section === 'occurrences' && group ? 11 : section === 'similar' ? 2 : 1;
    const own = target || group ? row.handle : ref;
    const items = Array.from({length:Math.min(10, total-offset)}, (_, i) => {
      const occurrence = offset + i ? 'row-' + (offset + i) : own;
      if (section === 'observations') return {
        ...row, kind:'model_description', handle:'note-example',
        text:'合成观察' + state.version, confirmation:'unconfirmed'};
      if (section === 'similar') return {
        ...row, handle:'similar-example-' + i, occurrence:'similar-example-' + i,
        text:'不同画面', score:i ? 0.756 : 0.814};
      if (section === 'links') return {
        ...row, kind:'fact', handle:'link-example', target:'target-example',
        text:target ? '重验后的文字目标' : '未复核正文'};
      return {...row, handle:occurrence, occurrence, text:'合成来源' + (offset + i)};
    });
    if (state.slow && section === 'observations') await new Promise(done => setTimeout(done, 300));
    return Response.json({section, total, items, revision,
      next_offset:total > offset+10 ? offset+10 : null,
      item:group ? item : {...item, type:'occurrence',handle:own,occurrences:1}});
  }
  const body = JSON.parse(init.body);
  if (path === 'observations') {
    state.edits.push(body);
    state.version++;
    if (state.edits.length === 1) return Response.json({detail:'版本变化'}, {status:409});
    return Response.json({handle:'saved', revision:'new-revision',status:'active'});
  }
  if (path === 'changes/preview') {
    state.preview = body;
    return Response.json({reference:'private-plan',revision:'plan-'+state.version,counts,details});
  }
  if (path === 'changes/apply') {
    state.applies.push(body);
    state.version++;
    if (state.applies.length === 1) return Response.json({detail:'确认已过期'}, {status:409});
    return Response.json({revision:'done',counts,details});
  }
  throw Error('Unexpected path');
};
"""

HELPERS = r"""
const query = selector => document.querySelector(selector);
const card = () => query('.ui-media-card');
const drawer = () => query('dialog.ui-drawer[open]');
const dialog = () => query('dialog.ui-dialog[open]');
const click = async title => { (await wait(() => button(title),title)).click(); await sleep(24); };
const fill = (field, value) => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value').set.call(field, value);
  field.dispatchEvent(new Event('input', {bubbles:true}));
};
const assertFits = () => {
  const nodes = [document.documentElement, ...document.querySelectorAll(
    '.ui-media-card,#image-memory-fields,.ui-drawer .ui-card,dialog[open],.ui-dialog-body')];
  for (const node of nodes) if (node.scrollWidth > node.clientWidth + 1)
    throw Error('内容超出 ' + node.className + ': ' + node.scrollWidth + ' / ' + node.clientWidth);
};
const assertContrast = node => {
  const luminance = color => {
    const [r,g,b] = color.match(/[\d.]+/g).map(value => Number(value) / 255)
      .map(x => x <= .04045 ? x/12.92 : ((x+.055)/1.055)**2.4);
    return .2126*r + .7152*g + .0722*b;
  };
  const ink = luminance(getComputedStyle(node).color);
  while (getComputedStyle(node).backgroundColor === 'rgba(0, 0, 0, 0)') node = node.parentNode;
  const paper = luminance(getComputedStyle(node).backgroundColor);
  if ((Math.max(ink,paper)+.05)/(Math.min(ink,paper)+.05) < 4.5) throw Error('对比度不足');
};
const open = async () => {
  const tile = await wait(card, '读取分组');
  tile.focus(); tile.click(); await wait(() => text('合成来源0'), '打开详情');
};
const choose = async () => {
  await wait(() => text('选择第 1 次出现'), '显示分组');
  query('.ui-drawer .ui-card input').click(); await sleep(20);
  await click('下一页');
  await wait(() => text('选择第 11 次出现'), '详情分页');
  await click('永久移除所选');
  await wait(() => dialog()?.innerText.includes('独立记忆'), '预览所有者');
  const control = dialog().querySelector('input[type=checkbox]');
  if (control.checked || button('确认永久移除')
      || example.preview.handles.join() !== 'occurrence-one'
      || example.preview.target !== 'asset_selection' || !dialog().innerText.includes('合成来源0'))
    throw Error('选择泄漏或危险操作已预选');
  assertFits(); control.click(); await click('确认永久移除');
};
"""


@pytest.mark.parametrize(("width", "dark"), [(1280, False), (390, True)])
def test_image_memory_review_and_authorization(
    tmp_path: Path, picture_assets: Path, width: int, dark: bool
) -> None:
    with (
        _picture_service(tmp_path, picture_assets) as service,
        _console_browser(tmp_path / "chrome", service.origin, width, 844) as browser,
        httpx.Client(base_url=service.origin, trust_env=False) as client,
    ):
        assert client.post("/api/login", json={"password": GOOD}).status_code == 200
        browser.command(
            "Network.setCookie",
            url=service.origin,
            name=SESSION_COOKIE,
            value=client.cookies[SESSION_COOKIE],
        )
        browser.command("Page.addScriptToEvaluateOnNewDocument", source=CONTROL)
        _navigate(browser, FIXTURE)
        _evaluate(
            browser,
            HELPERS
            + ("await click('切换主题');" if dark else "")
            + """
await wait(() => card() && text('自动写入已关闭') && text('缺少原图'), '按图片浏览');
if (!query('[aria-label="筛选结果"][role="status"]')
    || !button('按图片').matches('[aria-pressed=true]'))
  throw Error('缺少筛选计数或选择状态');
assertFits();
for (const selector of ['.ui-media-description','.ui-media-frame','strong'])
  assertContrast(card().querySelector(selector));
await click('筛选'); assertFits();
const field = query('#image-memory-fields select');
field.value='forward';field.dispatchEvent(new Event('change',{bubbles:true}));
await sleep(30);await click('应用筛选');
await wait(() => card() && example.calls.at(-1)[1].source === 'forward','来源筛选');
await click('按出现记录');
await wait(() => card() && example.calls.at(-1)[1].view === 'occurrences','切换为出现记录');
await click('按图片');
await open(); assertFits();
if (!drawer().contains(document.activeElement) || !drawer().getAttribute('aria-labelledby'))
  throw Error('焦点不在命名抽屉内');
await Promise.all(drawer().getAnimations({subtree:true}).filter(a =>
  a.effect.getTiming().iterations !== Infinity).map(a => a.finished.catch(() => {})));
example.tile = card();
example.tab = button('观察');
example.boxes = [example.tile, example.tab].map(node => node.getBoundingClientRect());
example.hold = new Promise(done => {example.release = done});
""",
        )
        # 模拟接口可在 WebSocket 订阅前返回，实时事件不会重放。
        deadline = monotonic() + 5
        while not service.live.subscriber_count:
            assert monotonic() < deadline, "图片记忆页没有订阅实时事件"
            sleep(0.01)
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            HELPERS
            + """
await wait(() => card()?.disabled && text('正在核对图片记录'), '挂起目录和详情复核');
const checkPositions = () => {
  if (example.tile !== card() || button('观察') !== example.tab) throw Error('权限复核重建控件');
  [card(), example.tab].forEach((node, i) => {
    const box = node.getBoundingClientRect();
    for (const field of ['x','y','width','height']) {
      const initial = example.boxes[i][field];
      if (Math.abs(box[field] - initial) > 1)
        throw Error('控件位移 ' + i + ' ' + field + ' ' + initial + ' -> ' + box[field]);
    }
  });
};
checkPositions();
const leaked = ['合成来源0', '合成图片详情', '演示用户']
  .some(s => document.body.textContent.includes(s));
if (leaked || button('添加观察')) throw Error('复核期间泄漏记录或允许写入');
example.release();
await wait(() => !card()?.disabled && text('合成来源0'), '复核后恢复授权详情');
checkPositions();
""",
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyDown",
            key="Escape",
            code="Escape",
            windowsVirtualKeyCode=27,
        )
        browser.command(
            "Input.dispatchKeyEvent",
            type="keyUp",
            key="Escape",
            code="Escape",
            windowsVirtualKeyCode=27,
        )
        _evaluate(
            browser,
            HELPERS
            + """
await wait(() => !drawer() && document.activeElement === card(), '关闭后焦点回到原图');
await open();
await click('查看来源'); await wait(() => text('单次出现'), '来源详情');
await click('返回上一级图片'); await wait(() => text('合成来源0'), '返回分组');
example.slow = true; await click('观察'); await click('相似图片');
await wait(() => text('画面相似度 0.814') && text('画面相似度 0.756'), '相似图片');
const similar = drawer().innerText;
if (similar.split('不能据此认定为同一张图').length !== 2 ||
    similar.indexOf('不能据此认定为同一张图') > similar.indexOf('画面相似度'))
  throw Error('相似度说明应仅在列表上方出现一次');
await sleep(400); if (text('合成观察1')) throw Error('迟到响应覆盖新选择');
example.slow = false;
await click('查看相似图片'); await wait(() => text('单次出现'), '相似图片来源');
await click('返回上一级图片');
await click('关联记忆'); await click('查看记忆正文');
await wait(() => text('重验后的文字目标') && button('在图谱中查找'), '文字目标复核');
if (text('未复核正文') || text('target-example')) throw Error('目标凭证或旧正文泄露');
await click('返回上一级图片'); await click('观察');
await wait(() => text('未经确认') && text('合成观察1'), '观察署名');
await click('更正观察');
const area = await wait(() => dialog()?.querySelector('textarea'), '输入观察');
fill(area, '  草稿只属于这次出现  ');await sleep(25);
await click('保存观察');
await wait(() => text('草稿已保留'), '冲突保留草稿');
await click('重新读取');
await wait(() => text('合成观察2') && button('已核对当前版本'), '核对最新版本');
if (area.value !== '  草稿只属于这次出现  ' || button('保存观察') || example.edits.length !== 1)
  throw Error('冲突后自动保存或丢失草稿');
await click('已核对当前版本'); example.readFailure=true; await click('保存观察');
await wait(() => !drawer() && text('观察已更正'), '保存并刷新列表');
await wait(() => text('目录读回失败') && text('观察已更正') && !card(), '写入与读回分开');
example.readFailure=false; await click('重试图片记忆');
await wait(() => card() && example.edits.length === 2, '重试只读取目录');
const edit = example.edits.at(-1);
if (edit.text !== '草稿只属于这次出现' || edit.expected_revision !== 'version-2'
    || edit.occurrence !== 'occurrence-one' || edit.observation !== 'note-example')
  throw Error('更正范围错误');
await open(); await choose();
await wait(() => text('这次确认已失效'), '确认冲突');
if (button('确认永久移除') || example.applies.length !== 1) throw Error('重复使用过期确认');
await click('刷新并重新选择');
await wait(() => !dialog(), '取消旧确认');
if (button('永久移除所选')) throw Error('旧选择未清空');
await click('出现记录'); await choose();
await wait(() => !drawer() && text('已永久移除所选出现记录'), '重新选择并确认');
const change = example.applies.at(-1);
if (!change.destructive || change.expected_revision !== 'plan-4'
    || change.counts.surviving_owners !== 3
    || change.handles.join() !== 'occurrence-one') throw Error('实际应用范围错误');
await open(); await click('添加观察');
fill(await wait(() => dialog()?.querySelector('textarea'),'新观察'),'撤权后清空');
await sleep(50); example.denied = true;
""",
        )
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            HELPERS
            + """
await wait(() => text('演示撤权') && !drawer() && !dialog() && !card(), '即时撤权');
if (text('合成来源') || query('textarea')) throw Error('残留详情或草稿');
window.requests = example.calls.length;
""",
        )
        service.live.publish(LiveEvent("resync"))
        _evaluate(
            browser,
            HELPERS
            + """
await sleep(450);
if (example.calls.length !== window.requests) throw Error('撤权后自动重试');
example.denied=false; await click('重试图片记忆'); await open();
await click('添加观察'); await wait(() => dialog()?.querySelector('textarea'), '重新进入');
if (dialog().querySelector('textarea').value) throw Error('旧草稿越权恢复');
fill(dialog().querySelector('textarea'), '登录失效后清除');
example.recheckSession=true;
""",
        )
        service.sessions.revoke_all()
        service.live.publish(LiveEvent("resources", {"resource": "memory"}))
        _evaluate(
            browser,
            """
await wait(() => text('需要登录'), '401 后结束会话');
if (document.querySelector('dialog,textarea,.ui-media-card')) throw Error('登录失效后仍有内容');
""",
        )
