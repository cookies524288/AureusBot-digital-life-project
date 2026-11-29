"""D201：平台会话消息与会话列表按 id 增量更新，进入先渲染缓存，首屏两页并发。"""

from tests.web.test_page_script import run_page_script

MESSAGES = """
state.loggedIn = true; state.page = 'inbox'; state.incrementalUpdates = false;
const conv = {name:'测试群', key:{platform:'qq', account_id:'1', kind:'group',
  recipient_id:'2', temporary_group_id:null}};
const message = (id, content, extra = {}) => ({source:'inbox', id, content,
  direction:'incoming', sender_name:'访客', event_type:'message', attachments:[], ...extra});
const messageList = $('inbox-messages');
const rows = () => Array.from(messageList.children, row =>
  row.children[1].children[1].children[0].textContent);
const settle = async () => {
  for (let index = 0; index < 8; index += 1) await new Promise(setImmediate);
};
"""


def test_inbox_messages_keyed_update_reuses_nodes() -> None:
    run_page_script(
        MESSAGES
        + """
        const draw = renderInboxMessage;
        let draws = 0;
        renderInboxMessage = item => { draws += 1; return draw(item); };
        const route = 'platform=qq&account_id=1&kind=group&recipient_id=2';
        const image = message(2, '', {
          conversation:conv.key,
          components:[{kind:'image', attachment_index:0}],
          attachments:[{kind:'image', file_id:'synthetic'}],
        });
        const first = message(1, '一');
        let imageFetches = 0;
        fetch = async path => {
          assert.equal(path, '/api/inbox/messages/2/images/0?' + route);
          imageFetches += 1;
          return {ok:true, blob:async () => ({size:1})};
        };
        renderInboxMessages([[image, first]], null, null, null);
        await settle();
        assert.deepEqual(rows(), ['一', '']);
        assert.equal(draws, 2);
        assert.equal(imageFetches, 1);
        const [textRow, imageRow] = messageList.children.slice();

        renderInboxMessages([[image, first]], null, null, null);
        await settle();
        assert.equal(messageList.children[0], textRow);
        assert.equal(messageList.children[1], imageRow);
        assert.equal(draws, 2);
        assert.equal(imageFetches, 1);

        const changed = message(1, '一改');
        renderInboxMessages([[image, changed]], null, null, null);
        const updatedRow = messageList.children[0];
        assert.equal(updatedRow.children[1].children[1].children[0].textContent, '一改');
        assert.notEqual(updatedRow, textRow);
        assert.equal(messageList.children[1], imageRow);
        assert.equal(draws, 3);

        renderInboxMessages([[changed]], null, null, null);
        assert.equal(messageList.children.length, 1);
        assert.equal(messageList.children[0], updatedRow);
        assert.equal(draws, 3);
        """
    )


def test_inbox_conversations_keyed_update() -> None:
    run_page_script(
        MESSAGES
        + """
        inbox.view = 'qq'; inbox.archives = [];
        const a = {name:'甲群', unread_count:1, key:{platform:'qq', account_id:'1',
          kind:'group', recipient_id:'A', temporary_group_id:null}};
        const b = {name:'乙群', unread_count:2, key:{platform:'qq', account_id:'1',
          kind:'group', recipient_id:'B', temporary_group_id:null}};
        inbox.conversations = [a, b]; inbox.selected = a;
        renderInboxView({keepSelection:true});
        const list = $('inbox-conversations');
        const heading = list.children[0], first = list.children[1], second = list.children[2];
        assert.equal(heading.textContent, '群聊');

        renderInboxView({keepSelection:true});
        assert.equal(list.children[0], heading);
        assert.equal(list.children[1], first);
        assert.equal(list.children[2], second);

        const renamed = {...b, unread_count:5};
        inbox.conversations = [a, renamed];
        renderInboxView({keepSelection:true});
        assert.equal(list.children[0], heading);
        assert.equal(list.children[1], first);
        assert.notEqual(list.children[2], second);
        assert.equal(list.children[2].children[1].textContent, '5');
        assert.equal(first.getAttribute('aria-pressed'), 'true');

        inbox.conversations = [a];
        renderInboxView({keepSelection:true});
        assert.equal(list.children.length, 2);
        assert.equal(list.children[1], first);
        """
    )


CACHE = """
state.loggedIn = true; state.page = 'inbox'; state.incrementalUpdates = false;
const conv = {name:'测试群', key:{platform:'qq', account_id:'1', kind:'group',
  recipient_id:'2', temporary_group_id:null}};
inbox.selected = conv;
const message = (id, content) => ({source:'inbox', id, content, direction:'incoming',
  sender_name:'访客', event_type:'message', attachments:[]});
const key = 'inbox-messages:' + inboxKey(conv);
const list = $('inbox-messages');
const rows = () => Array.from(list.children, row =>
  row.children[1].children[1].children[0].textContent);
"""


def test_inbox_enter_renders_cache_first() -> None:
    run_page_script(
        CACHE
        + """
        cacheWrite(key, {pages:[[message(2, '二'), message(1, '一')]],
          nextBefore:null, nextBeforeSource:null}, INBOX_MESSAGE_CACHE_MS);
        pageCache.get(key).at -= INBOX_MESSAGE_CACHE_MS + 1;
        const requests = [], releases = [];
        fetch = path => {
          const query = new URLSearchParams(path.split('?')[1]);
          requests.push(Object.fromEntries(query));
          return new Promise(resolve => releases.push(() => resolve(reply(200, {
            messages:[message(3, '三'), message(2, '二')], next_before_id:null,
          }))));
        };
        const loading = loadInboxMessages();
        assert.deepEqual(rows(), ['一', '二']);
        assert.equal(requests.length, 2);
        assert.deepEqual(requests.map(query => query.page ?? null), [null, '2']);
        for (const release of releases) release();
        await loading;
        assert.deepEqual(rows(), ['二', '三']);
        """
    )


def test_inbox_first_pages_parallel() -> None:
    run_page_script(
        CACHE
        + """
        const requests = [], releases = [];
        fetch = path => {
          const query = new URLSearchParams(path.split('?')[1]);
          requests.push({page:query.get('page'), before:query.get('before_id')});
          return new Promise(resolve => releases.push(resolve));
        };
        const loading = loadInboxMessages();
        assert.deepEqual(requests, [
          {page:null, before:null},
          {page:'2', before:null},
        ]);
        assert.equal($('inbox-message-status').textContent, '正在加载消息…');
        releases[0](reply(200, {messages:[message(1, '一')], next_before_id:null}));
        releases[1](reply(200, {messages:[], next_before_id:null}));
        await loading;
        assert.deepEqual(rows(), ['一']);
        """
    )
