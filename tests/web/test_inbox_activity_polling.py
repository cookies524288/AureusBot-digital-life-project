"""用页面时钟验证收件箱断线后的活动轮询随导航结束。"""

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script


def test_disconnected_inbox_activity_polls_until_leaving() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.page = 'inbox';
        inbox.selected = {key:{platform:'qq', account_id:'fixture', kind:'group',
          recipient_id:'A', temporary_group_id:null}};
        const requests = [];
        loadInbox = async () => {};
        refreshInboxMessages = async () => {};
        PAGES.persona.load = async () => {};
        fetch = async path => {
          requests.push(path);
          return reply(200, {records:[], since_id:32, has_more:false});
        };
        const params = new URLSearchParams({hours:'1', limit:'60',
          conversation:JSON.stringify(inbox.selected.key)});
        const snapshot = '/api/timeline?' + params;
        startInboxActivity(inbox.selected); await advance(0); await advance(14999);
        assert.deepEqual(requests, [snapshot]);
        await advance(1);
        assert.deepEqual(requests, [snapshot, snapshot + '&since_id=32']);
        await showPage('persona'); await advance(30000);
        assert.equal(state.page, 'persona');
        assert.deepEqual(requests, [snapshot, snapshot + '&since_id=32']);
        """,
        include_resource_pages=False,
    )


def test_inbox_activity_truncates_messages_and_uses_call_detail_label() -> None:
    run_page_script(
        r"""
        const long = '开头'.repeat(90) + '结尾'.repeat(70);
        const message = (id, content) => ({id, actor:'user', actor_id:'访客', content,
          metadata:{sender_name:'合成好友'}});
        const rows = inboxActivityMessages([
          message(1, long), message(2, '中间消息'),
          message(3, '另一条中间消息'), message(4, '最后消息'),
        ]);
        assert.equal(rows.length, 3);
        assert.equal(rows[0].children.length, 2);
        assert.equal(rows[0].children[0].textContent, '合成好友：');
        assert.ok(rows[0].children[1].textContent.includes('开头'));
        assert.ok(rows[0].children[1].textContent.startsWith('开头'));
        assert.ok(rows[0].children[1].textContent.includes('\n…\n'));
        assert.equal(rows[1].textContent, '…（共 4 条）');
        assert.equal(rows[2].children[0].textContent, '合成好友：');
        assert.equal(rows[2].children[1].textContent, '最后消息');
        const multiLine = inboxActivityMessageText('一\n二\n三\n四');
        assert.ok(multiLine.startsWith('一'));
        assert.ok(multiLine.endsWith('四'));
        assert.ok(multiLine.includes('\n…\n'));

        const round = inboxActivityRound({id:7, messages:[message(1, '只有一条')], events:[
          {id:8, event_type:'reply_reference', content:'建议回复', metadata:{actions:[
            {action:'reply', status:'completed', reference:'只是建议'},
          ]}},
        ]});
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const labels = descendants(round).map(node => node.textContent);
        assert.ok(labels.includes('调用详情'));
        assert.ok(labels.includes('选择回复'));
        assert.ok(labels.includes('只是建议'));
        assert.equal(labels.some(text =>
          text.includes('不是发送') || text.includes('不是已发正文')), false);
        const timeline = timelineItem({id:9, actor:'me', time:'2026-11-27T01:02:03Z',
          event_type:'reply_reference', content:'建议回复', metadata:{actions:[
            {action:'reply', status:'completed', reference:'只是建议'},
          ]}}, false);
        const actionList = timeline.children.find(node => node.className === 'tl-actions');
        assert.ok(actionList);
        assert.ok(actionList.children[0].children[0].textContent.includes('选择回复 · 完成'));
        assert.equal(actionList.children[0].children[1].textContent, '回复建议：只是建议');
        """,
    )
