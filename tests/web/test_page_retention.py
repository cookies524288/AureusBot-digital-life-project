"""D201：离开平台会话和人物页只停止请求，不清空保留的内容。"""

from tests.web.test_page_script import run_page_script

SETUP = """
state.loggedIn = true; state.incrementalUpdates = false;
PAGES.persona = {load: async () => {}};
const conv = {name:'测试群', unread_count:3,
  key:{platform:'qq', account_id:'1', kind:'group', recipient_id:'2', temporary_group_id:null}};
const message = (id, content) => ({source:'inbox', id, content, direction:'incoming',
  sender_name:'访客', event_type:'message', attachments:[]});
const messageCacheKey = 'inbox-messages:' + inboxKey(conv);
"""


def test_inbox_leave_keeps_view() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'inbox';
        inbox.enabled = true; inbox.view = 'qq'; inbox.conversations = [conv];
        inbox.archives = [{archive:'imported', name:'迁入原件'}]; inbox.selected = conv;
        cacheWrite('inbox-conversations',
          {enabled:true, conversations:[conv], archives:inbox.archives}, INBOX_CACHE_MS);
        cacheWrite(messageCacheKey,
          {pages:[[message(2, '二'), message(1, '一')]], nextBefore:null, nextBeforeSource:null},
          INBOX_MESSAGE_CACHE_MS);
        renderInboxView({keepSelection:true});
        await loadInboxMessages();
        const list = $('inbox-conversations'), messages = $('inbox-messages');
        const button = list.children.find(node => node.tagName === 'BUTTON');
        const firstRow = messages.children[0];
        const shown = () => Array.from(messages.children, row =>
          row.children[1].children[1].children[0].textContent);
        assert.deepEqual(shown(), ['一', '二']);

        await showPage('persona');
        assert.equal(inbox.enabled, true);
        assert.equal(inbox.view, 'qq');
        assert.deepEqual(inbox.conversations, [conv]);
        assert.deepEqual(inbox.archives, [{archive:'imported', name:'迁入原件'}]);
        assert.equal(inbox.selected, conv);
        assert.equal(list.children.find(node => node.tagName === 'BUTTON'), button);
        assert.equal($('inbox-thread-name').textContent, '测试群');
        assert.equal(messages.children[0], firstRow);

        await showPage('inbox');
        assert.ok(list.children.some(node => node.tagName === 'BUTTON'));
        assert.equal(messages.children[0], firstRow);
        assert.deepEqual(shown(), ['一', '二']);
        assert.equal($('inbox-thread-name').textContent, '测试群');
        """
    )


def test_people_leave_keeps_view() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'people';
        const data = {enabled:true, can_change_special:true, special:[], robots:[],
          others:[{name:'访客甲', person_id:1, accounts:[['qq', '1']], affinity:null}]};
        cacheWrite('people', data, 15000);
        $('people-search').value = '访客';
        renderPeople(data);
        const sections = $('people-sections');
        const rendered = sections.children[0];
        assert.ok(rendered);

        await showPage('persona');
        assert.equal($('people-search').value, '访客');
        assert.equal(sections.children[0], rendered);

        await showPage('people');
        assert.equal($('people-search').value, '访客');
        assert.ok(sections.children.length);
        const descendants = node => [node, ...(node.children || []).flatMap(descendants)];
        assert.ok(descendants(sections).some(node => /访客甲/.test(node.textContent)));
        """
    )


def test_logout_clears_retained_inbox_and_people() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'inbox';
        inbox.enabled = true; inbox.view = 'qq'; inbox.conversations = [conv];
        inbox.selected = conv;
        cacheWrite(messageCacheKey,
          {pages:[[message(1, '一')]], nextBefore:null, nextBeforeSource:null},
          INBOX_MESSAGE_CACHE_MS);
        await loadInboxMessages();
        assert.equal($('inbox-messages').children.length, 1);

        state.page = 'people';
        const people = {enabled:true, can_change_special:true, special:[], robots:[],
          others:[{name:'访客甲', person_id:1, accounts:[['qq', '1']], affinity:null}]};
        $('people-search').value = '访客';
        renderPeople(people);
        assert.ok($('people-sections').children.length);

        showAuth('login');
        assert.deepEqual(inbox.conversations, []);
        assert.deepEqual(inbox.archives, []);
        assert.equal(inbox.view, null);
        assert.equal(inbox.enabled, false);
        assert.equal(inbox.selected, null);
        assert.equal($('inbox-conversations').children.length, 0);
        assert.equal($('inbox-messages').children.length, 0);
        assert.equal($('people-search').value, '');
        assert.equal($('people-sections').children.length, 0);
        """
    )
