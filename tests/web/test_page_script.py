"""直接执行网页脚本，核对登录判断和异步重连；Node 只用于测试，不参与构建。"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const nodes = new Map();
function element(tag = 'div') {
  const classes = new Set();
  return {
    nodeType: 1, tagName: tag.toUpperCase(), dataset: {}, style: {}, value: '', textContent: '',
    checked: false, disabled: false, open: false,
    children: [], listeners: {}, attributes: {},
    validity: { valid: true, badInput: false },
    get className() { return [...classes].join(' '); },
    set className(value) {
      classes.clear();
      for (const name of value.split(/\s+/).filter(Boolean)) classes.add(name);
    },
    get lastChild() { return this.children.at(-1) ?? null; },
    get type() { return this.attributes.type ?? (this.tagName === 'INPUT' ? 'text' : undefined); },
    get firstElementChild() { return this.children.find(child => child.nodeType === 1) ?? null; },
    get nextElementSibling() {
      const siblings = this.parentElement?.children ?? [];
      return siblings.slice(siblings.indexOf(this) + 1).find(child => child.nodeType === 1) ?? null;
    },
    get elements() {
      if (this.tagName !== 'FORM') return undefined;
      const controls = {};
      function collect(parent) {
        for (const child of parent.children) {
          const name = child.attributes.name;
          if (name && ['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(child.tagName)) {
            controls[name] = child;
          }
          collect(child);
        }
      }
      collect(this);
      return controls;
    },
    classList: {
      add: name => classes.add(name), remove: name => classes.delete(name),
      contains: name => classes.has(name),
      toggle(name, force) {
        const enabled = force === undefined ? !classes.has(name) : force;
        if (enabled) classes.add(name); else classes.delete(name);
        return enabled;
      },
    },
    append(...children) { for (const child of children) this.insertBefore(child, null); },
    prepend(...children) {
      const first = this.children[0] ?? null;
      for (const child of children) this.insertBefore(child, first);
    },
    insertBefore(child, next) {
      if (child.parentElement) child.remove();
      const index = next === null ? this.children.length : this.children.indexOf(next);
      this.children.splice(index, 0, child);
      child.parentElement = this;
    },
    replaceChildren(...children) {
      for (const child of this.children.slice()) child.remove?.();
      this.children = [];
      this.append(...children);
    },
    replaceWith(node) {
      if (!this.parentElement) return;
      this.parentElement.insertBefore(node, this);
      this.remove();
    },
    setAttribute(key, value) {
      this.attributes[key] = value;
      if (key === 'id') nodes.set(value, this);
      if (key === 'disabled') this.disabled = true;
      if (key === 'checked') this.checked = true;
      if (key === 'value') this.value = value;
    },
    getAttribute(key) { return this.attributes[key] ?? null; },
    getBoundingClientRect() { return {top:0, bottom:0}; },
    removeAttribute(key) { delete this.attributes[key]; },
    addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); },
    removeEventListener() {},
    dispatchEvent(event) { for (const fn of this.listeners[event.type] || []) fn(event); },
    focus() { context.document.activeElement = this; },
    getAnimations() { return []; },
    setCustomValidity() {},
    click() { for (const callback of this.listeners.click || []) callback(); },
    closest(selector) {
      for (let node = this; node; node = node.parentElement) {
        if (node.className?.split(' ').includes(selector.slice(1))) return node;
      }
      return null;
    },
    contains(node) { return node === this || this.children.some(child => child.contains(node)); },
    scrollIntoView(options) { this.scrolled = options; },
    remove() {
      if (this.parentElement) {
        const siblings = this.parentElement.children;
        siblings.splice(siblings.indexOf(this), 1);
        this.parentElement = null;
      }
      this.removed = true;
    },
    querySelector() { return element(); },
    querySelectorAll() { return []; },
    showModal() { this.open = true; }, close() { this.open = false; },
  };
}
function attributes(text) {
  const result = {};
  for (const match of text.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) result[match[1]] = match[2] ?? '';
  return result;
}
function hydrateForms(html) {
  for (const match of html.matchAll(/<form\b([^>]*)>([\s\S]*?)<\/form>/gi)) {
    const formAttributes = attributes(match[1]);
    if (!formAttributes.id) continue;
    const form = element('form');
    for (const [key, value] of Object.entries(formAttributes)) form.setAttribute(key, value);
    for (const control of match[2].matchAll(/<(input|select|textarea|button)\b([^>]*)>/gi)) {
      const node = element(control[1]);
      for (const [key, value] of Object.entries(attributes(control[2]))) {
        node.setAttribute(key, value);
      }
      form.insertBefore(node, null);
    }
  }
}
const timers = [], sockets = [];
const reply = (status, data) => ({
  ok: status >= 200 && status < 300, status,
  json: async () => data, headers: { get: () => null },
});
const context = vm.createContext({
  assert, timers, sockets, reply, URLSearchParams, AbortController, Event, TextEncoder,
  setImmediate, requestAnimationFrame: callback => setImmediate(callback),
  performance: {now: () => Date.now()},
  URL: {
    count: 0,
    createObjectURL() { return 'blob:inbox-avatar-' + (++this.count); },
    revokeObjectURL() {},
  },
  document: {
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, element());
      return nodes.get(id);
    },
    querySelectorAll: () => [], createElement: element, addEventListener() {},
    createElementNS: (_, tag) => element(tag),
    createTextNode: text => Object.assign(element(), { nodeType: 3, textContent: text }),
    documentElement: { dataset: {} },
    hidden: false,
  },
  navigator: { onLine: true },
  window: {
    listeners: {},
    addEventListener(name, callback) {
      const previous = this.listeners[name];
      this.listeners[name] = previous
        ? event => { previous(event); callback(event); }
        : callback;
    },
  },
  localStorage: { getItem: () => null },
  location: { protocol: 'http:', host: 'localhost', hash: '' },
  history: { replaceState() {} },
  matchMedia: () => ({ matches: true, addEventListener() {} }),
  setTimeout: callback => { timers.push(callback); return callback; },
  clearTimeout: callback => {
    const i = timers.indexOf(callback); if (i >= 0) timers.splice(i, 1);
  },
  setInterval() {},
  fetch: async () => reply(401, { detail: '请先登录。' }),
  WebSocket: class { constructor() { sockets.push(this); } close() { this.closed = true; } },
});
async function main() {
  hydrateForms(input.html);
  for (const script of input.scripts) vm.runInContext(script, context);
  vm.runInContext(input.html.match(/<script>([\s\S]*?)<\/script>/)[1], context);
  await new Promise(resolve => setImmediate(resolve));
  await vm.runInContext('(async () => {' + input.test + '})()', context);
}
main().catch(error => { console.error(error); process.exitCode = 1; });
"""


def run_page_script(code: str, *, include_resource_pages: bool = True) -> None:
    """用模拟 DOM、请求和定时器执行真实页面；没有 Node 的环境明确跳过。"""
    node = shutil.which("node")
    if node is None:
        pytest.skip("网页脚本行为测试需要 Node，不影响运行或打包")
    static = ROOT / "aureus/web/static"
    html = (static / "index.html").read_text(encoding="utf-8")
    scripts = [
        (static / name).read_text(encoding="utf-8")
        if include_resource_pages or name != "resource-management.js"
        else "function installResourcePages() { return () => {}; }"
        for name in (
            "organ-graph.js",
            "memory-graph.js",
            "resource-management.js",
            "memory-flow-transfer.js",
            "inbox-retention.js",
            "timeline-live.js",
        )
    ]
    result = subprocess.run(
        [node, "-e", HARNESS],
        input=json.dumps({"html": html, "scripts": scripts, "test": code}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_platform_desktop_prefetches_by_cursor_and_loads_older_on_scroll() -> None:
    run_page_script(
        r"""
        const route = {
          platform:'qq', account_id:'14', kind:'group', recipient_id:'62', temporary_group_id:null,
        };
        const stamp = '2026-11-24T01:23:00Z';
        const message = (id, direction, content, extra = {}) => ({
          source:'inbox', id, conversation:route, direction, content, timestamp:stamp,
          sender_name:direction === 'outgoing' ? 'Aureus' : '访客',
          event_type:'message', attachments:[], ...extra,
        });
        const requests = [], fetched = [], imageRequests = [];
        let vlmConfigured = false;
        const imagePaths = [0, 1].map(position => `/api/inbox/messages/13/images/${position}?`
          + 'platform=qq&account_id=14&kind=group&recipient_id=62');
        URL.createObjectURL = blob => `blob:test-image-${blob.position}`;
        let olderFails = true;
        state.loggedIn = true;
        fetch = async (path, options) => {
          fetched.push(path);
          if (path === '/api/inbox/conversations') return reply(200, {
            enabled:true, conversations:[{key:route, name:'同名测试群', unread_count:120}],
            archives:[{archive:'imported', name:'迁入原件'}],
          });
          if (path.startsWith('/api/inbox/operations?')) {
            return reply(200, {enabled:false, reason:'未接入发送'});
          }
          if (path.includes('view=description')) {
            return reply(200, path.includes('/images/1?')
              ? {source:'emoji_catalog', description:'合成描述', reason:null}
              : {source:null, description:null, reason:'missing', vlm_available:vlmConfigured});
          }
          const position = imagePaths.indexOf(path);
          if (position !== -1) {
            imageRequests.push([path, options.credentials]);
            return {ok:true, blob:async () => ({size:1, position})};
          }
          if (path.startsWith('/api/inbox/history-cleanup?')) return reply(200, {preview:null});
          if (path.startsWith('/api/inbox/uncategorized?')) return reply(200,
            {messages:[{source:'imported', content:'原件', attachments:[]}], next_before_id:null});
          assert.match(path, /^\/api\/inbox\/messages\?/);
          const query = new URLSearchParams(path.split('?')[1]);
          requests.push(Object.fromEntries(query));
          if (query.get('page') === '2') return reply(200, {messages:[
            message(11, 'incoming', '来件 3'),
            message(9, 'outgoing', '发件 2'),
            message(7, 'incoming', '来件 2'),
          ], next_before_id:6});
          if (!query.has('before_id')) return reply(200, {messages:[
            message(13, 'outgoing', '发件 3', {attachments:[
              {kind:'image', file_id:'https://invalid.test/private'},
              {kind:'image', file_id:'C:/private.png', is_emoji:true},
            ]}),
            message(11, 'incoming', '来件 3'),
          ], next_before_id:10});
          if (query.get('before_id') === '6') {
            if (olderFails) { olderFails = false; return reply(500, {detail:'旧消息读取失败。'}); }
            return reply(200, {messages:[message(5, 'incoming', '来件 1')], next_before_id:null});
          }
          throw new Error('unexpected inbox request: ' + path);
        };
        const settle = async () => {
          for (let i = 0; i < 8; i++) await new Promise(setImmediate);
        };
        const click = id => $(id).listeners.click[0]({preventDefault(){}});
        await loadInbox();
        assert.equal($('inbox-heading').textContent, '平台桌面');
        assert.equal($('inbox-archive-tile').classList.contains('hidden'), false);
        const opening = click('inbox-open-qq');
        assert.equal($('inbox-heading').textContent, 'QQ 会话');
        assert.equal($('inbox-conversations').children[1].children[1].textContent, '99+');
        await opening;
        assert.deepEqual(requests, [
          {platform:'qq', account_id:'14', kind:'group', recipient_id:'62', limit:'50'},
          {platform:'qq', account_id:'14', kind:'group', recipient_id:'62',
            limit:'50', page:'2'},
        ]);
        const list = $('inbox-messages');
        assert.deepEqual(Array.from(list.children, node => node.className), [
          'msg inbox-msg person', 'msg inbox-msg user',
          'msg inbox-msg person', 'msg inbox-msg user',
        ]);
        assert.deepEqual(Array.from(list.children,
          node => node.children[1].children[1].children[0].textContent),
          ['来件 2', '发件 2', '来件 3', '发件 3']);
        const outgoing = list.children[3];
        const time = outgoing.children[0].children.find(node => node.tagName === 'TIME');
        assert.equal(time.textContent, fmtTime(stamp));
        const [body, first, second] = outgoing.children[1].children[1].children;
        assert.equal(body.textContent, '发件 3');
        await settle();
        assert.deepEqual(imageRequests, imagePaths.map(path => [path, 'same-origin']));
        assert.equal(first.children[0].children[0].attributes.src, 'blob:test-image-0');
        assert.equal(second.children[0].children[0].attributes.src, 'blob:test-image-1');
        await first.children[2].listeners.click[0]();
        assert.equal(first.children[1].textContent,
          '这张图片未取得说明。\n' + '当前看图器官：不可用。不会对旧图自动识别。');
        assert.equal(second.children[1].classList.contains('hidden'), true);
        await second.children[2].listeners.click[0]();
        assert.match(second.children[1].textContent, /来源：表情资料库.*\n合成描述/);
        await first.children[2].listeners.click[0]();
        assert.equal(second.children[1].classList.contains('hidden'), false);
        vlmConfigured = true;
        await first.children[2].listeners.click[0]();
        assert.equal(first.children[1].textContent,
          '这张图片未取得说明。\n' + '当前看图器官：可用。不会对旧图自动识别。');
        assert.deepEqual(fetched.filter(path => path.includes('view=description')),
          [imagePaths[0], imagePaths[1], imagePaths[0]].map(path => path + '&view=description'));
        assert.ok(fetched.every(path => !/invalid\.test|private\.png/.test(path)));

        list.scrollTop = 0;
        list.listeners.scroll[0]();
        await settle();
        assert.equal(requests.length, 3);
        assert.equal(requests[2].before_id, '6');
        assert.equal($('inbox-history-retry').classList.contains('hidden'), false);
        assert.match($('inbox-history-text').textContent, /旧消息读取失败/);
        const failedCount = requests.length;
        list.listeners.scroll[0]();
        await settle();
        assert.equal(requests.length, failedCount);
        click('inbox-history-retry');
        await settle();
        assert.equal(requests.length, failedCount + 1);
        assert.equal(list.children[0].children[1].children[1].children[0].textContent, '来件 1');
        assert.equal($('inbox-history-status').classList.contains('hidden'), true);

        click('inbox-home');
        await click('inbox-open-archive');
        assert.equal($('inbox-heading').textContent, '未归类历史');
        assert.equal($('inbox-messages').children[0].className, 'msg inbox-msg person');
        assert.ok($('inbox-messages').children[0].children[0].children
          .some(node => node.textContent === '方向未知'));
        """
    )


def test_page_script_api_timeout_and_abort_on_leave() -> None:
    run_page_script(
        r"""
        state.loggedIn = false;
        let signal = null, calls = 0;
        fetch = (path, options) => {
          calls++;
          signal = options.signal;
          return new Promise((resolve, reject) => {
            options.signal.addEventListener('abort', () => reject(new Error('aborted')));
          });
        };
        const before = timers.length;
        const slow = api('/api/slow');
        assert.equal(timers.length, before + 1);
        assert.equal(signal.aborted, false);
        timers.pop()();   // 默认 10 秒的超时
        const timedOut = await slow;
        assert.equal(timedOut.ok, false);
        assert.equal(timedOut.timeout, true);
        assert.equal(timedOut.aborted, false);
        assert.equal(signal.aborted, true);
        const toasts = $('toasts');
        assert.equal(toasts.children.length, 1);
        assert.equal(toasts.children[0].children[0].lastChild.textContent,
          '请求超时，请稍后再试。');

        state.loggedIn = true;
        state.page = 'chat';
        PAGES.overview = {load: async () => {}};
        const obsolete = api('/api/history');
        const leaving = showPage('overview');
        assert.equal(signal.aborted, true);
        const cancelled = await obsolete;
        assert.equal(cancelled.aborted, true);
        assert.equal(cancelled.timeout, false);
        assert.equal(errorText(cancelled), '');
        await leaving;
        assert.equal(toasts.children.length, 1);
        assert.equal(calls, 2);
        """
    )


def test_inbox_avatars_deduplicated_by_sender() -> None:
    run_page_script(
        r"""
        const route = {
          platform:'qq', account_id:'14', kind:'group', recipient_id:'62', temporary_group_id:null,
        };
        const senders = ['7','7','8','8','9','9','10','10','11','11'];
        const messages = senders.map((sender, index) => ({
          source:'inbox', id:100 + index, conversation:route, sender_id:sender,
          sender_name:'访客' + sender, direction:'incoming', content:'消息 ' + index,
          event_type:'message', attachments:[],
        }));
        const pending = [], avatarRequests = [];
        let inFlight = 0, peak = 0;
        state.loggedIn = true;
        inbox.selected = {key:route, name:'测试群'};
        fetch = (path, options) => {
          if (path.startsWith('/api/inbox/messages?')) {
            return Promise.resolve(reply(200, {messages, next_before_id:null}));
          }
          assert.match(path, /^\/api\/inbox\/messages\/\d+\/avatar\?/);
          avatarRequests.push(path);
          inFlight += 1;
          peak = Math.max(peak, inFlight);
          return new Promise(resolve => {
            pending.push(() => {
              inFlight -= 1;
              resolve({ok:true, status:200, blob: async () => ({type:'image/png'})});
            });
          });
        };
        const settle = async () => {
          for (let i = 0; i < 8; i++) await new Promise(setImmediate);
        };
        await loadInboxMessages();
        await settle();
        assert.equal(avatarRequests.length, 3);
        assert.deepEqual(avatarRequests.map(path =>
          new URLSearchParams(path.split('?')[1]).get('account_id')), ['14','14','14']);
        assert.equal(peak, 3);
        pending.shift()();
        await settle();
        assert.equal(avatarRequests.length, 4);
        assert.equal(peak, 3);
        while (pending.length) {
          pending.shift()();
          await settle();
        }
        await settle();
        assert.equal(avatarRequests.length, 5);
        assert.equal(peak, 3);
        assert.equal(URL.count, 5);
        const avatars = $('inbox-messages').children.map(node => node.children[1].children[0]);
        const sources = avatars.map(avatar => avatar.children[1]?.src);
        assert.equal(sources[0], sources[1]);
        assert.equal(sources[2], sources[3]);
        assert.equal(sources[4], sources[5]);
        assert.equal(new Set(sources).size, 5);
        """
    )


def test_inbox_cleanup_shows_current_scope_and_confirms_only_its_preview() -> None:
    run_page_script(r"""
      const first = {
        platform:'qq', account_id:'bot', kind:'group', recipient_id:'old', temporary_group_id:null,
      };
      const second = {...first, kind:'private', recipient_id:'new', temporary_group_id:'temp'};
      const candidates = key => ({
        id:key.recipient_id, conversation:key, cutoff:'2026-11-24T00:00:00+08:00',
        originals:3, timeline_only:1, image_vectors:2, read_water:44, inbox_water:47,
        timeline_water:59,
      });
      let finishOld, posted;
      state.loggedIn = true;
      fetch = async (path, options) => {
        const query = new URLSearchParams(path.split('?')[1]);
        if (path.startsWith('/api/inbox/messages?')) {
          return reply(200, {messages:[], next_before_id:null});
        }
        assert.match(path, /^\/api\/inbox\/history-cleanup\?/);
        if (options.method === 'POST') {
          assert.equal(query.get('recipient_id'), 'new');
          assert.equal(query.get('temporary_group_id'), 'temp');
          posted = JSON.parse(options.body);
          return reply(200, {completed:true});
        }
        if (query.get('recipient_id') === 'old') {
          return new Promise(resolve => {
            finishOld = () => resolve(reply(200, {preview:candidates(first)}));
          });
        }
        return reply(200, {preview:candidates(second)});
      };
      const old = showInboxRetention(first);
      await showInboxRetention(second);
      finishOld();
      await old;
      inbox.selected = {key:second};
      const panel = $('inbox-retention');
      assert.match(panel.children[1].textContent, /bot.*new.*temp.*2026-11-24/);
      assert.match(panel.children[2].textContent, /3 条.*2 项/);
      assert.match(panel.children[3].textContent, /1 条旧时间线.*仍保留/);
      const form = panel.children[5];
      form.children[0].value = 'synthetic-password';
      await form.listeners.submit[0]({preventDefault(){}});
      assert.deepEqual(posted, {proposal_id:'new', password:'synthetic-password'});
      assert.equal(form.children[0].value, '');
      assert.match(panel.children.at(-1).textContent, /已按确认范围清理/);
      clearInboxThread();
      assert.equal(panel.children.length, 0);
    """)


def test_platform_config_has_mouse_and_keyboard_entries() -> None:
    run_page_script(
        r"""
        let prevented = 0, tabs = 0;
        const nav = [];
        showPage = async (name, ready) => { nav.push(name); ready(); };
        focusConfigSection = section => {
          assert.equal(section, 'qq');
          tabs++;
        };
        const event = {preventDefault(){ prevented++; }};
        $('inbox-open-qq').listeners.contextmenu[0](event);
        $('inbox-open-qq').listeners.keydown[0]({...event, shiftKey:true, key:'F10'});
        $('inbox-open-qq').listeners.keydown[0]({...event, key:'ContextMenu'});
        assert.deepEqual(nav, ['config', 'config', 'config']);
        assert.equal(tabs, 3);
        assert.equal(prevented, 3);
        """
    )


def test_initial_chat_history_keeps_a_live_notice() -> None:
    run_page_script(
        r"""
        const log = $('chat-log');
        Object.defineProperty(log, 'textContent', {set() { this.children = []; }});
        let finishHistory;
        api = () => new Promise(resolve => { finishHistory = resolve; });
        state.loggedIn = true;
        openSocket();
        const loading = loadChatHistory();
        sockets.at(-1).onmessage({data:JSON.stringify({
          type:'notice', sender:'系统', channel:'web', content:'实时通知',
        })});
        const notice = log.children.at(-1);
        assert.equal(notice.className, 'msg notice');
        assert.equal(notice.children[0].textContent, '实时通知');
        finishHistory({ok:true, data:[]});
        await loading;
        assert.ok(log.children.includes(notice), '首次历史响应覆盖了实时通知');
        assert.equal(log.children.length, 2);
        """
    )


def test_planner_tool_menu_follows_binding_and_discards_closed_requests() -> None:
    run_page_script(
        r"""
        const configuration = { models: [], providers: [], organs: {} };
        api = async path => {
          assert.equal(path, '/api/models');
          return {ok:true, data:{
            config:configuration, defaults:{organs:{models:[]}}, planner_organ:'custom-planner',
          }};
        };
        assert.equal(await loadModelsConfig(), true);
        const toolButton = () => $('editor-body').children[0].children
          .find(node => node.textContent === '工具列表');
        openOrganEditor('planner');
        assert.equal(toolButton(), undefined);
        openOrganEditor('custom-planner');
        assert.equal(toolButton().tagName, 'BUTTON');
        const pending = [];
        api = (path, method) => new Promise(resolve => {
          assert.equal(path, '/api/organs/custom-planner/planner-tools');
          assert.equal(method, undefined);
          pending.push(resolve);
        });
        const obsolete = toolButton().listeners.click[0]();
        const dialog = $('planner-tools');
        assert.equal(dialog.open, true);
        dialog.close();
        const current = toolButton().listeners.click[0]();
        pending[1]({ok:true, data:{tools:[{
          name:'reply', description:'提交回复方向',
          parameters:{properties:{target:{description:'当前对话'}}, required:['target']},
        }, {name:'stop', description:'不发言', parameters:{}}]}});
        await current;
        const entries = $('planner-tools-body').children;
        assert.equal(entries[1].children[0].textContent, 'reply');
        assert.equal(entries[1].children[1].textContent, '提交回复方向');
        assert.equal(entries[1].children[2].children[0].textContent, 'target（必填）');
        assert.equal(entries[2].children[2].textContent, '无参数。');
        pending[0]({ok:true, data:{tools:[]}});
        await obsolete;
        assert.equal($('planner-tools-body').children, entries);
        assert.equal($('editor-dialog').open, true);
        """
    )


def test_initial_chat_history_merges_live_reply_by_record_id() -> None:
    run_page_script(
        r"""
        const log = $('chat-log');
        Object.defineProperty(log, 'textContent', {set() { this.children = []; }});
        let finishHistory;
        api = () => new Promise(resolve => { finishHistory = resolve; });
        state.loggedIn = true;
        openSocket();
        const loading = loadChatHistory();
        const push = message => sockets.at(-1).onmessage({data:JSON.stringify(message)});
        const time = '2026-11-22T12:00:00Z';
        push({type:'reply', id:12, time, sender:'测试助手', channel:'web', content:'收到'});
        const liveReply = log.children.at(-1);
        finishHistory({ok:true, data:[
          {id:10, time:'2026-11-21T12:00:00Z', who:'user', channel:'terminal', content:'你好'},
          {id:11, time:'2026-11-21T12:01:00Z', who:'me', channel:'web', content:'收到'},
          {id:12, time, who:'me', channel:'web', content:'收到'},
          {id:13, time:'2026-11-22T12:01:00Z', who:'me', channel:'web', content:'晚些收到'},
        ]});
        await loading;
        push({type:'reply', id:13, time:'2026-11-22T12:01:00Z',
          sender:'测试助手', channel:'web', content:'晚些收到'});
        const messages = Array.from(log.children).filter(node => node.className.startsWith('msg '));
        assert.deepEqual(messages.map(node => node.children[0].textContent),
          ['你好', '收到', '收到', '晚些收到']);
        assert.equal(messages[2], liveReply);
        assert.match(messages[0].children[1].textContent, /terminal/);
        assert.match(messages[2].children[1].textContent, /^Ta · web/);
        assert.equal(log.children.filter(node => node.className === 'chat-day').length, 2);
        """
    )


def test_chat_reconnect_supplements_confirmed_segments_without_repeating_live_bubbles() -> None:
    run_page_script(
        r"""
        state.loggedIn = true;
        state.page = 'chat';
        state.incrementalUpdates = false;
        openSocket();
        let finishHistory;
        const typing = {ok:true, data:{typing:false}};
        api = path => {
          if (path === '/api/chat/typing') return Promise.resolve(typing);
          if (path === '/api/inbox/conversations') {
            return Promise.resolve({ok:true, data:{enabled:false}});
          }
          assert.equal(path, '/api/history');
          return new Promise(resolve => { finishHistory = resolve; });
        };
        const loading = loadChatHistory();
        const time = '2026-11-22T12:00:00Z';
        const push = (ws, part, content) => ws.onmessage({data:JSON.stringify({type:'reply',
          id:40, delivery_key:'40:' + part, time, sender:'测试助手', channel:'web', content})});
        const firstSocket = sockets.at(-1);
        push(firstSocket, 1, '同一段文字');
        const messages = () => $('chat-log').children.filter(node => node.className === 'msg me');
        const firstBubble = messages()[0];
        await showPage('inbox');
        finishHistory({ok:true, data:[{id:41, delivery_key:'40:1', time, who:'me',
          channel:'web', content:'同一段文字'}]});
        await loading;
        firstSocket.onclose();
        openSocket();
        const replacement = sockets.at(-1);
        const recovered = Array.from({length:51}, (_, index) => ({
          id:42 + index, delivery_key:`${40 + index}:2`, time, who:'me', channel:'web',
          content:index === 0 ? '同一段文字' : '补读 ' + index,
        }));
        const requested = [];
        let inboxRefreshes = 0;
        api = async path => {
          if (path === '/api/chat/typing') return typing;
          if (path === '/api/inbox/conversations') {
            inboxRefreshes++;
            return {ok:true, data:{enabled:false}};
          }
          requested.push(path);
          const cursor = new URLSearchParams(path.split('?')[1]).get('since_id');
          if (cursor === '41') {
            push(replacement, 2, '同一段文字');
            push(firstSocket, 3, '旧连接不能插入');
            return {ok:true, data:recovered.slice(0, 50)};
          }
          assert.equal(cursor, '91');
          return {ok:true, data:recovered.slice(50)};
        };
        await replacement.onopen();
        await showPage('chat');
        assert.equal(inboxRefreshes, 1);
        assert.deepEqual(requested, [
          '/api/history?replies_only=true&since_id=41&limit=50',
          '/api/history?replies_only=true&since_id=91&limit=50',
        ]);
        assert.equal(messages()[0], firstBubble);
        assert.deepEqual(Array.from(messages(), node => node.children[0].textContent),
          ['同一段文字', ...recovered.map(record => record.content)]);
        """
    )


@pytest.mark.parametrize("send_count", [1, 2])
def test_chat_sends_only_after_initial_history_is_merged(send_count: int) -> None:
    run_page_script(
        rf"""
        let finishHistory;
        const sent = [];
        api = () => new Promise(resolve => {{ finishHistory = resolve; }});
        state.loggedIn = true;
        openSocket();
        const ws = Object.assign(sockets.at(-1), {{
          readyState:1, send:message => sent.push(JSON.parse(message)),
        }});
        const loading = loadChatHistory();
        const box = $('chat-text');
        const send = $('chat-send').listeners.click[0];
        box.value = '你好';
        send();
        assert.equal(sent.length, 0);
        finishHistory({{ok:true, data:[]}});
        await loading;
        const bubbles = () => $('chat-log').children.filter(node => node.className === 'msg user');
        assert.equal(bubbles().length, 0);
        assert.equal(box.value, '你好');
        for (let i = 0; i < {send_count}; i++) {{
          box.value = '你好';
          send();
          assert.equal(sent.length, i + 1);
          assert.equal(bubbles().length, i);
          assert.equal(box.value, '你好');
          ws.onmessage({{data:JSON.stringify({{type:'accepted', request_id:sent[i].request_id,
            message_key:`web:${{i}}`}})}});
        }}
        const texts = sent.map(frame => frame.text);
        assert.deepEqual(texts, Array({send_count}).fill('你好'));
        assert.deepEqual(Array.from(bubbles(), node => node.children[0].textContent), texts);
        assert.equal(box.value, '');
        """
    )


def test_chat_history_failure_preserves_the_draft_for_retry() -> None:
    run_page_script(
        r"""
        let finishHistory;
        let requests = 0;
        const sent = [];
        api = () => {
          requests++;
          return new Promise(resolve => { finishHistory = resolve; });
        };
        state.loggedIn = true;
        openSocket();
        const ws = Object.assign(sockets.at(-1), {
          readyState:1, send:message => sent.push(JSON.parse(message)),
        });
        const loading = loadChatHistory();
        finishHistory({ok:false, status:0, data:{detail:'断网'}});
        await loading;
        const box = $('chat-text');
        box.value = ' 草稿 ';
        const enter = $('chat-text').listeners.keydown[0];
        enter({key:'Enter', preventDefault() {}});
        $('chat-send').listeners.click[0]();
        assert.equal(requests, 2);
        assert.deepEqual(sent, []);
        assert.equal(box.value, ' 草稿 ');
        box.value = '修改后的草稿';
        const retry = loadChatHistory();
        finishHistory({ok:true, data:[]});
        await retry;
        assert.deepEqual(sent, []);
        enter({key:'Enter', preventDefault() {}});
        assert.deepEqual(sent.map(frame => frame.text), ['修改后的草稿']);
        assert.equal(box.value, '修改后的草稿');
        ws.onmessage({data:JSON.stringify({type:'accepted', request_id:sent[0].request_id,
          message_key:'web:retry'})});
        assert.equal(box.value, '');
        """
    )


def test_persona_pronoun_updates_existing_labels_and_not_user_text() -> None:
    run_page_script(
        r"""
        // 这条用例只测人设与称呼，预热按开关关闭，登录后直接进入页面（D206）。
        window.__aureusSetPagePrefetch(false);
        let gender = '旧身份自由文本', pronoun = 'Ta', writes = [];
        const updatedLabels = [];
        document.querySelectorAll = selector =>
          selector === '[data-bot-pronoun]' ? updatedLabels : [];
        $('page-persona').querySelector = () => ({inert:false});
        location.hash = '#chat';
        const time = '2026-11-22T12:00:00Z';
        api = async (path, method, body) => {
          if (path === '/api/status') return {ok:true, data:{bot_pronoun:pronoun}};
          if (path === '/api/history') return {ok:true, data:[]};
          if (path === '/api/chat/typing') return {ok:true, data:{typing:false}};
          assert.equal(path, '/api/settings');
          if (method === 'PUT') {
            writes.push(body.facts);
            if (body.facts.gender) {
              gender = body.facts.gender;
              pronoun = '她';
            }
            return {ok:true};
          }
          return {ok:true, data:{bot_pronoun:pronoun, history:{}, locks:{}, layers:{
            facts:{facts:{name:'测试助手', alias_names:[], gender, birthday:'2000-01-01'},
              user:{name:'用户', accounts:[]}}, immutable:'它是用户自己写的人设',
          }}};
        };
        await enter();
        await loadPersona();
        assert.equal($('ps-gender').value, '');
        addMessage({kind:'user', channel:'web', content:'它是原话', time});
        sockets.at(-1).onmessage({data:JSON.stringify({type:'reply', id:15, delivery_key:'15:1',
          time, sender:'测试助手', channel:'web', content:'它是回复原话'})});
        const messages = $('chat-log').children.filter(node => node.className.startsWith('msg '));
        const replyLabel = messages[1].children[1];
        const timeline = timelineItem({actor:'me', actor_id:'测试助手',
          event_type:'reply_delivered', content:'它是历史原话', id:1, time});
        const timelineLabel = timeline.children[0].children[1].children[1];
        updatedLabels.push(replyLabel, timelineLabel);
        assert.match(replyLabel.textContent, /^Ta · web/);
        const save = $('ps-save-baseline').listeners.click[0];
        const dialog = $('confirm-dialog');
        const finish = async (choice, pending) => {
          dialog.returnValue = choice;
          dialog.onclose();
          await pending;
        };
        const edit = (field, value) => {
          const input = $('ps-' + field);
          input.value = value;
          input.listeners.input?.[0]();
        };
        edit('name', '改名的测试助手');
        edit('password', '合成密码');
        await finish('yes', save());
        assert.equal(Object.hasOwn(writes[0], 'gender'), false);
        edit('gender', '女');
        edit('password', '合成密码');
        await finish('no', save());
        assert.equal(writes.length, 1);
        await finish('yes', save());
        assert.equal(writes[1].gender, '女');
        assert.match(replyLabel.textContent, /^她 · web/);
        assert.equal(timelineLabel.textContent, '她（测试助手）');
        assert.equal(messages[0].children[0].textContent, '它是原话');
        assert.equal(messages[1].children[0].textContent, '它是回复原话');
        assert.equal(timeline.children[1].textContent, '它是历史原话');
        assert.equal($('ps-immutable').value, '它是用户自己写的人设');
        showAuth('login');
        assert.equal(state.botPronoun, 'Ta');
        assert.equal($('ps-immutable').value, '');
        pronoun = '他';
        await enter();
        assert.equal(state.botPronoun, '他');
        assert.equal($('chat-log').children.filter(node => node.className === 'msg me').length, 0);
        """
    )


def test_selected_task_keeps_its_text_until_the_selection_is_released() -> None:
    run_page_script(
        r"""
        const task = $('ov-task');
        showOverviewSignal({thinking:false, current_task:'原任务'});
        let selected = true;
        window.getSelection = () => ({isCollapsed:!selected, rangeCount:1,
          getRangeAt:() => ({intersectsNode:node => node === task})});
        showOverviewSignal({thinking:true, current_task:'中间任务'});
        showOverviewSignal({thinking:true, current_task:'最新任务'});
        assert.equal(task.textContent, '原任务');
        assert.equal($('ov-thinking').textContent, '正在想');
        selected = false;
        window.listeners.selectionchange();
        assert.equal(task.textContent, '最新任务');
        """
    )


def test_shutdown_request_is_only_sent_after_confirming() -> None:
    run_page_script(
        r"""
        const shutdown = $('shutdown-btn').listeners.click[0];
        const dialog = $('confirm-dialog');
        const requests = [];
        api = async (...request) => { requests.push(request); return {ok:true}; };

        const cancelled = shutdown();
        assert.equal($('confirm-text').textContent, '确定要关闭程序吗');
        await shutdown();
        assert.deepEqual(requests, []);
        dialog.returnValue = 'no';
        dialog.onclose();
        await cancelled;
        assert.deepEqual(requests, []);

        const confirmed = shutdown();
        dialog.returnValue = 'yes';
        dialog.onclose();
        await confirmed;
        assert.deepEqual(requests, [['/api/shutdown', 'POST']]);
        assert.equal($('shutdown').classList.contains('hidden'), false);
        """
    )


def test_launcher_exit_requires_confirmation_and_keeps_a_closed_page() -> None:
    run_page_script(
        """
        const token = '8123/00000000000000000000000000000001';
        let connections = 0, closes = 0;
        window.close = () => { closes++; };
        fetch = async url => {
          assert.equal(url, 'http://127.0.0.1:' + token);
          if (++connections === 1) throw new Error('连接中断');
          return {ok: true, text: async () => 'exited'};
        };
        await watchLauncherExit();
        assert.equal(connections, 0);
        location.hash = '#aureus-launcher=' + token;
        const waiting = watchLauncherExit();
        await Promise.resolve();
        assert.equal(window.name, 'aureus-launcher=' + token);
        assert.equal(closes, 0);
        timers.pop()();
        await waiting;
        assert.equal(closes, 1);
        assert.equal(window.name, '');
        assert.equal($('shutdown').classList.contains('hidden'), false);
        assert.match($('shutdown-title').textContent, /Aureus 已退出/);
        """
    )


@pytest.mark.parametrize("probe", ["valid", "offline"])
def test_wrong_password_does_not_log_out_a_valid_session(probe: str) -> None:
    run_page_script(
        "const probe = " + json.dumps(probe) + ";"
        r"""
        state.loggedIn = true;
        $('app').classList.remove('hidden');
        const requests = [];
        fetch = async path => {
          requests.push(path);
          if (path === '/api/password') return reply(401, { detail: '密码不对。' });
          if (probe === 'offline') throw new TypeError('offline');
          return reply(200, { must_change_password: false });
        };
        const res = await api('/api/password', 'POST', {});
        assert.equal(res.status, 401);
        assert.equal(errorText(res), '密码不对。');
        assert.equal(state.loggedIn, true);
        assert.equal($('app').classList.contains('hidden'), false);
        assert.deepEqual(requests, ['/api/password', '/api/status']);
        """
    )


def test_an_expired_session_returns_to_login_and_closes_the_socket() -> None:
    run_page_script(
        r"""
        state.loggedIn = true;
        openSocket();
        fetch = async () => reply(401, { detail: '请先登录。' });
        await api('/api/history');
        assert.equal(state.loggedIn, false);
        assert.equal(socket, null);
        assert.equal(socketWanted, false);
        assert.equal($('login').classList.contains('hidden'), false);
        assert.equal($('login-error').textContent, '登录已失效，请重新登录。');
        """
    )


def test_logging_out_during_reconnect_does_not_open_a_socket() -> None:
    run_page_script(
        r"""
        state.loggedIn = true;
        socketWanted = true;
        let resolveStatus;
        fetch = () => new Promise(resolve => { resolveStatus = resolve; });
        reconnectLater();
        const pending = timers.pop()();
        showAuth('login');
        resolveStatus(reply(200, { must_change_password: false }));
        await pending;
        assert.equal(sockets.length, 0);
        assert.equal(socketWanted, false);
        """
    )


def test_a_valid_session_can_reconnect() -> None:
    run_page_script(
        r"""
        state.loggedIn = true;
        socketWanted = true;
        fetch = async () => reply(200, { must_change_password: false });
        reconnectLater();
        await timers.pop()();
        assert.equal(sockets.length, 1);
        assert.equal(socketWanted, true);
        """
    )


def test_the_default_password_only_opens_the_password_change_view() -> None:
    run_page_script(
        r"""
        fetch = async () => reply(200, { must_change_password: true });
        await enter();
        assert.equal(state.loggedIn, false);
        assert.equal($('app').classList.contains('hidden'), true);
        assert.equal($('change').classList.contains('hidden'), false);
        assert.equal(sockets.length, 0);
        """
    )
