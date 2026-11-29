"""D202：收件箱增量刷新发现缺口时重新加载最新页，不拼接。"""

from tests.web.test_page_script import run_page_script

SETUP = r"""
state.loggedIn = true; state.page = 'inbox'; state.incrementalUpdates = true;
const conv = {name:'测试群', key:{platform:'qq', account_id:'1', kind:'group',
  recipient_id:'2', temporary_group_id:null}};
inbox.selected = conv;
inbox.renderedKey = inboxKey(conv);
const message = (id, content, source = 'inbox') => ({source, id, content,
  direction:'incoming', sender_name:'访客', event_type:'message', attachments:[]});
const list = $('inbox-messages');
const rows = () => Array.from(list.children,
  row => row.children[1].children[1].children[0].textContent);
const newestFirst = (start, count) => Array.from({length:count},
  (_, index) => message(start - index, '新' + (start - index)));
const requests = [];
"""


def test_inbox_gap_triggers_reload() -> None:
    run_page_script(
        SETUP
        + r"""
        fetch = async path => {
          const query = new URLSearchParams(path.split('?')[1]);
          requests.push({page:query.get('page'), before:query.get('before_id')});
          if (query.get('page') === '2') {
            return reply(200, {messages:newestFirst(950, 50), next_before_id:null});
          }
          return reply(200, {messages:newestFirst(1000, 50), next_before_id:null});
        };
        renderInboxMessages([[message(10, '本地最新'), message(9, '本地较早')]], null, null, null);
        assert.equal(rows().join(','), '本地较早,本地最新');
        await refreshInboxMessages();
        assert.deepEqual(requests, [
          {page:null, before:null}, {page:null, before:null}, {page:'2', before:null},
        ]);
        assert.equal(rows().length, 100);
        assert.equal(rows().at(-1), '新1000');
        assert.ok(!rows().includes('本地最新'));
        """
    )


def test_inbox_gap_treats_missing_fields_as_gap() -> None:
    run_page_script(
        SETUP
        + r"""
        const broken = Array.from({length:50}, () => ({source:'inbox', content:'缺编号'}));
        let calls = 0;
        fetch = async path => {
          const query = new URLSearchParams(path.split('?')[1]);
          requests.push({page:query.get('page'), before:query.get('before_id')});
          calls += 1;
          if (calls === 1) return reply(200, {messages:broken, next_before_id:null});
          if (query.get('page') === '2') {
            return reply(200, {messages:[message(3, '三'), message(2, '二')], next_before_id:null});
          }
          return reply(200, {messages:[message(4, '四')], next_before_id:null});
        };
        renderInboxMessages([[message(10, '本地最新')]], null, null, null);
        await refreshInboxMessages();
        assert.deepEqual(requests.map(request => request.page), [null, null, '2']);
        assert.equal(rows().join(','), '二,三,四');
        """
    )
