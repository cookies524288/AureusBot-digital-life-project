"""用页面时钟验证收件箱断线后的活动轮询随导航结束。"""

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script


def test_live_calls_poll_after_completion_and_cancel_on_leave() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.page = 'overview';
        let reads = 0, resolveRead, signal;
        fetch = async (path, options) => {
          assert.equal(path, '/api/live-round'); reads++; signal = options.signal;
          return new Promise((resolve, reject) => {
            resolveRead = resolve; signal.addEventListener('abort', () => reject(Error('abort')));
          });
        };
        const frame = () => reply(200,{active:true,round:{id:12,
          calls:[{organ:'planner',label:'规划',model:'合成',status:'running',duration_ms:830}],
          tools:[],total_first_token_ms:null}});
        showOverviewSignal({thinking:false}); assert.equal(reads, 0);
        showOverviewSignal({thinking:true}); showOverviewSignal({thinking:true});
        assert.equal(reads, 1); await advance(500); resolveRead(frame()); await advance(0);
        const node = $('ov-activity-flow');
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const first = node.children[0];
        const text = () => descendants(node).map(item => item.textContent).join('|');
        assert.ok(text().includes('轮次 #12'));
        assert.ok(text().includes('规划 · 合成 · 进行中 · 0.8 秒'));
        await advance(999); assert.equal(reads, 1);
        await advance(1); assert.equal(reads, 2); resolveRead(frame()); await advance(0);
        assert.ok(text().includes('轮次 #12'));
        // 单飞：上一次没结束不发下一次。
        await advance(999); assert.equal(reads, 2);
        await advance(1); assert.equal(reads, 3);
        // 超时 5 秒；连续失败 3 次才提示。
        await advance(4999); assert.equal(signal.aborted, false);
        await advance(1); assert.equal(signal.aborted, true);
        assert.ok(!text().includes('实时读取失败'));
        await advance(1000); assert.equal(reads, 4);
        await advance(5000); assert.ok(!text().includes('实时读取失败'));
        await advance(1000); assert.equal(reads, 5);
        await advance(5000); assert.ok(text().includes('实时读取失败'));
        assert.equal($('toasts').children.length, 0);
        await advance(999); assert.equal(reads, 5);
        await advance(1); assert.equal(reads, 6); assert.equal(signal.aborted, false);
        PAGES.persona.load = async () => {};
        await showPage('persona'); assert.equal(signal.aborted, true);
        const stopped = reads; await advance(3000); assert.equal(reads, stopped);
        assert.ok(!text().includes('轮次 #12'));
        assert.ok(!text().includes('实时读取失败'));
        """,
        include_resource_pages=False,
    )


def test_live_round_timeout_and_failure_threshold() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.page = 'overview';
        let reads = 0, resolveRead, signal;
        fetch = (path, options) => {
          assert.equal(path, '/api/live-round'); reads++; signal = options.signal;
          return new Promise((resolve, reject) => {
            resolveRead = resolve; signal.addEventListener('abort', () => reject(Error('abort')));
          });
        };
        const frame = () => reply(200, {active:true,
          round:{id:12, calls:[], tools:[]}});
        const text = () => {
          const node = $('ov-activity-flow');
          const descendants = item => [item, ...item.children.flatMap(descendants)];
          return descendants(node).map(item => item.textContent).join('|');
        };
        showOverviewSignal({thinking:true});
        assert.equal(reads, 1);
        await advance(5000); await advance(0);
        assert.ok(!text().includes('实时读取失败'));
        await advance(1000);
        assert.equal(reads, 2);
        await advance(5000); await advance(0);
        assert.ok(!text().includes('实时读取失败'));
        await advance(1000);
        assert.equal(reads, 3);
        await advance(5000); await advance(0);
        assert.ok(text().includes('实时读取失败'));
        await advance(1000);
        assert.equal(reads, 4);
        resolveRead(frame()); await advance(0);
        assert.ok(!text().includes('实时读取失败'));
        assert.ok(text().includes('轮次 #12'));
        """,
        include_resource_pages=False,
    )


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


def test_selected_conversation_live_calls_do_not_follow_hidden_or_switched_panel() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.page = 'inbox';
        const key = {platform:'qq',account_id:'42',kind:'group',recipient_id:'A',
          temporary_group_id:null};
        inbox.selected = {key}; inboxActivitySession = {key};
        let reads = 0, resolveRead, signal;
        fetch = async (path, options) => {
          const params = new URLSearchParams(path.split('?')[1]);
          assert.deepEqual(JSON.parse(params.get('conversation')), key);
          reads++; signal = options.signal; return new Promise(resolve => resolveRead = resolve);
        };
        followLiveCalls('inbox',true,key); assert.equal(reads,1);
        inbox.selected = {key:{...key,recipient_id:'B'}}; stopInboxActivity();
        assert.equal(signal.aborted,true);
        resolveRead(reply(200,{active:true,round:{id:7,conversation:key,calls:[],tools:[]}}));
        await advance(2000); assert.equal($('inbox-live-calls').children.length,0);
        inbox.selected = {key}; inboxActivitySession = {key}; followLiveCalls('inbox',true,key);
        document.hidden = true; followLiveCalls('inbox',true,key);
        assert.equal(signal.aborted,true); assert.equal(reads,2);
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
        assert.ok(labels.includes('回复建议'));
        assert.ok(!labels.includes('调用详情'));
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


def test_inbox_background_only_poll_has_no_main_round_time() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.page = 'inbox';
        const key = {platform:'qq', account_id:'fixture', kind:'group', recipient_id:'synthetic'};
        inbox.selected = {key}; inboxActivitySession = {key};
        fetch = async path => {
          assert.ok(path.startsWith('/api/live-round?'));
          return reply(200, {active:true, round:{id:7, conversation:key,
            calls:[], tools:[], background_only:true,
            background_images:{round_id:7, image_count:1, status:'running', duration_ms:800}}});
        };
        followLiveCalls('inbox', true, key); await advance(0);
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const texts = descendants($('inbox-activity-log')).map(node => node.textContent);
        assert.ok(texts.includes('后台图片描述（并行）'));
        assert.ok(texts.includes('1 张 · 进行中 · 0.8 秒'));
        assert.ok(!texts.some(text => text.includes('本轮总用时')));
        """,
        include_resource_pages=False,
    )
