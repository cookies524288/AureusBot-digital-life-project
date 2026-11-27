"""C1：执行实际页面脚本，核对持续聊天合并和有界历史。"""

from tests.web.test_page_script import run_page_script


def test_chat_only_shows_accepted_sends_and_keeps_newer_drafts() -> None:
    run_page_script(
        r"""
        state.loggedIn = true;
        api = async () => ({ok:true, data:[]});
        toast = () => {};
        openSocket();
        await loadChatHistory();
        const ws = sockets.at(-1);
        ws.readyState = 1;
        const outgoing = [];
        ws.send = data => outgoing.push(JSON.parse(data));
        const push = frame => ws.onmessage({data:JSON.stringify(frame)});
        const box = $('chat-text');
        const messages = () => chatEntries.filter(entry => entry.node.className === 'msg user');
        const draft = text => { box.value = text; box.listeners.input[0]({target:box}); };
        draft('第一句');
        sendChat();
        const first = outgoing.at(-1).request_id;
        assert.equal(messages().length, 0);
        draft('正输入的第二句');
        push({type:'accepted', request_id:first + 1, message_key:'web:wrong'});
        assert.equal(messages().length, 0);
        push({type:'accepted', request_id:first, message_key:'web:first'});
        assert.equal(messages().length, 1);
        assert.equal(box.value, '正输入的第二句');
        replaceChatWindow(state.loaded, []);
        assert.equal(messages().length, 1);
        appendChatHistory([{id:10, who:'user', content:'第一句', channel:'web',
          message_key:'web:first', time:'2026-11-27T12:00:00Z'}]);
        assert.equal(messages().length, 1);
        assert.equal(messages()[0].id, 10);

        sendChat();
        const second = outgoing.at(-1).request_id;
        draft('第三句草稿');
        push({type:'error', request_id:second, code:'inbound_queue_full', detail:'这句没有收到。'});
        assert.equal(messages().length, 1);
        assert.equal(box.value, '第三句草稿');
        const notice = chatEntries.find(entry => entry.node.className === 'msg notice');
        assert.match(notice.node.children[0].textContent, /正输入的第二句/);
        sendChat();
        const third = outgoing.at(-1).request_id;
        push({type:'accepted', request_id:third, message_key:'web:third'});
        assert.equal(messages().length, 2);
        assert.equal(box.value, '');

        draft('收到一半就断开');
        sendChat();
        ws.onclose();
        assert.equal(box.value, '收到一半就断开');
        assert.equal(messages().length, 2);
        assert.equal(outgoing.length, 4);
        const last = outgoing.at(-1).request_id;
        push({type:'accepted', request_id:last, message_key:'web:old-connection'});
        assert.equal(messages().length, 2);
        """,
        include_resource_pages=False,
    )


def test_chat_live_event_appends_without_full_reload() -> None:
    run_page_script(
        r"""
        const row = (id, key) => ({id, delivery_key:key, who:'me', time:'2026-11-27T12:00:00Z',
          channel:'web', content:`回复 #${id}`});
        state.loggedIn = true;
        const calls = [];
        api = async path => {
          calls.push(path);
          if (path === '/api/history') return {ok:true, data:[row(10, '10:1')]};
          assert.equal(path, '/api/history?replies_only=true&since_id=12&limit=201');
          return {ok:true, data:[row(15, '13:1'), row(18, '16:1')]};
        };
        openSocket();
        const ws = sockets.at(-1);
        const push = message => ws.onmessage({data:JSON.stringify(message)});
        await loadChatHistory();
        const log = $('chat-log');
        const messages = () => log.children.filter(node => node.className === 'msg me');
        const original = messages()[0];
        push({...row(12, '11:1'), type:'reply'});
        const live = messages().at(-1);
        push({type:'event', topic:'chat', data:{id:12, previous_id:10, delivery_key:'11:1'}});
        assert.equal(state.loaded.chatCursor, 12);
        assert.deepEqual(calls, ['/api/history']);
        push({type:'event', topic:'chat', data:{id:18, previous_id:15, delivery_key:'16:1'}});
        await state.loaded.chatDeltaRequest.promise;
        assert.equal(messages().length, 4);
        assert.equal(messages()[0], original);
        assert.equal(messages()[1], live);
        assert.equal(state.loaded.chatCursor, 18);
        assert.equal(calls.length, 2);
        """,
        include_resource_pages=False,
    )


def test_chat_entries_capped_and_older_history_preserves_scroll() -> None:
    run_page_script(
        r"""
        const log = $('chat-log');
        const rect = (item, offset) => {
          const index = log.children.indexOf(item);
          const top = index * 20 - offset;
          return {top, bottom:top + 20};
        };
        log.scrollTop = 0;
        log.getBoundingClientRect = () => ({top:0});
        Object.defineProperty(log, 'scrollHeight', {get:() => log.children.length * 20});
        log.clientHeight = 200;
        const originalInsert = log.insertBefore;
        log.insertBefore = function(node, next) {
          node.getBoundingClientRect = () => rect(node, log.scrollTop);
          originalInsert.call(log, node, next);
        };
        const row = id => ({id, who:'me', time:'2026-11-27T12:00:00Z',
          channel:'web', content:String(id)});
        api = async path => {
          if (path === '/api/history') {
            return {ok:true, data:Array.from({length:1000}, (_, i) => row(i + 51))};
          }
          assert.equal(path, '/api/history?before_id=551');
          return {ok:true, data:Array.from({length:50}, (_, i) => row(i + 501))};
        };
        await loadChatHistory();
        assert.equal(chatEntries.length, 500);
        assert.equal(chatEntriesByKey.size, 500);
        assert.equal(log.children.filter(node => node.className === 'chat-day').length, 1);
        assert.equal(chatEntries[0].id, 551);
        log.scrollTop = 60;
        const anchor = chatEntries[3].node;
        const offset = anchor.getBoundingClientRect().top;
        await loadOlderChatHistory();
        assert.equal(anchor.getBoundingClientRect().top, offset);
        assert.equal(chatEntries.length, 500);
        assert.equal(chatEntries[0].id, 501);
        assert.equal(chatEntries.at(-1).id, 1000);
        assert.equal(log.children.filter(node => node.className === 'chat-day').length, 1);
        """,
        include_resource_pages=False,
    )


def test_chat_reconnect_bounds_recovery_and_reloads_once_only_for_large_gap() -> None:
    run_page_script(
        r"""
        const row = id => ({id, delivery_key:`${id}:1`, who:'me', time:'2026-11-27T12:00:00Z',
          channel:'web', content:String(id)});
        state.loggedIn = true;
        state.page = 'chat';
        const calls = [];
        api = async path => {
          if (path === '/api/chat/typing') return {ok:true, data:{typing:false}};
          calls.push(path);
          if (path.startsWith('/api/history?')) {
            return {ok:true, data:Array.from({length:201}, (_, i) => row(i + 11))};
          }
          return {ok:true, data:[row(calls.length === 1 ? 10 : 999)]};
        };
        openSocket();
        await loadChatHistory();
        sockets.at(-1).onclose();
        openSocket();
        await sockets.at(-1).onopen();
        assert.deepEqual(calls, [
          '/api/history', '/api/history?replies_only=true&since_id=10&limit=201', '/api/history',
        ]);
        assert.equal(state.loaded.chatCursor, 999);
        assert.deepEqual(chatEntries.map(item => item.id), [999]);
        """,
        include_resource_pages=False,
    )


def test_repeated_chat_trimming_preserves_fractional_scroll_anchor() -> None:
    run_page_script(
        r"""
        const log = $('chat-log'), step = 72.59375;
        let top = 0;
        Object.defineProperty(log, 'scrollTop', {
          get:() => top, set:value => top = Math.round(value),
        });
        Object.defineProperty(log, 'scrollHeight', {get:() => log.children.length * step});
        log.clientHeight = 200;
        log.getBoundingClientRect = () => ({top:0});
        const insert = log.insertBefore;
        log.insertBefore = function(node, next) {
          node.getBoundingClientRect = () => {
            const y = log.children.indexOf(node) * step - log.scrollTop;
            return {top:y, bottom:y + step};
          };
          insert.call(log, node, next);
        };
        const row = id => ({id, kind:'me', channel:'web', content:String(id),
          time:'2026-11-27T12:00:00Z'});
        appendChatHistory(Array.from({length:500}, (_, index) => ({...row(index+1), who:'me'})));
        function verifyWithScroll(firstId, position) {
          log.scrollTop = position;
          const anchor = chatEntries.find(entry => entry.node.getBoundingClientRect().bottom > 0);
          const original = anchor.node.getBoundingClientRect().top;
          for (let id = firstId; id < firstId + 20; id++) {
            addMessage(row(id));
            assert.ok(Math.abs(anchor.node.getBoundingClientRect().top - original) <= 0.5);
          }
        }
        verifyWithScroll(501, 18000);
        verifyWithScroll(521, 13500);
        assert.equal(chatEntries.length, 500);
        """,
        include_resource_pages=False,
    )


def test_chat_scroll_memory_restores_anchor_and_invalid_anchor_goes_latest() -> None:
    run_page_script(
        r"""
        const log = $('chat-log');
        const rows = ids => ids.map(id => ({id, who:'me', channel:'web', content:String(id),
          time:'2026-11-27T12:00:00Z', message_key:'web:' + id}));
        Object.defineProperty(log, 'scrollHeight', {get:() => 1000});
        log.clientHeight = 200;
        state.incrementalUpdates = false;
        localStorage.store = JSON.stringify({id:2, offset:18, atBottom:false});
        localStorage.getItem = key => key === 'aureus.chat.scroll.v1' ? localStorage.store : null;
        await loadChatHistory();
        appendChatHistory(rows([1,2,3]));
        const anchored = chatEntries.find(entry => entry.id === 2).node;
        anchored.offsetTop = 118;
        restoreChatScroll();
        assert.equal(log.scrollTop, 100);
        localStorage.store = JSON.stringify({id:99, offset:0, atBottom:false});
        restoreChatScroll();
        assert.equal(log.scrollTop, 1000);
        """,
        include_resource_pages=False,
    )


def test_chat_scroll_memory_saves_first_visible_stored_message() -> None:
    run_page_script(
        r"""
        const log = $('chat-log'), rowHeight = 40;
        let scrollTop = 0;
        Object.defineProperty(log, 'scrollTop', {
          get:() => scrollTop, set:value => scrollTop = value,
        });
        Object.defineProperty(log, 'scrollHeight', {
          get:() => log.children.length * rowHeight,
        });
        log.clientHeight = 200;
        log.getBoundingClientRect = () => ({top:100, bottom:300});
        const insert = log.insertBefore;
        log.insertBefore = function(node, next) {
          insert.call(log, node, next);
          node.getBoundingClientRect = () => {
            const messages = [...log.children].filter(child => child.className.startsWith('msg '));
            const index = messages.indexOf(node);
            const top = 100 + index * rowHeight - log.scrollTop;
            return {top, bottom:top + rowHeight};
          };
          Object.defineProperty(node, 'offsetTop', {
            get:() => [...log.children].filter(child => child.className.startsWith('msg ')).indexOf(node) * rowHeight,
          });
        };
        const rows = Array.from({length:80}, (_, index) => ({
          id:index+1, who:'me', channel:'web', content:String(index+1),
          time:'2026-11-27T12:00:00Z', message_key:`web:${index+1}`,
        }));
        state.incrementalUpdates = false;
        localStorage.store = null;
        localStorage.getItem = key => key === 'aureus.chat.scroll.v1' ? localStorage.store : null;
        localStorage.setItem = (key, value) => {
          if (key === 'aureus.chat.scroll.v1') localStorage.store = value;
        };
        await loadChatHistory();
        appendChatHistory(rows);
        log.scrollTop = 51 * rowHeight + 10;
        const firstVisible = chatEntries.find(entry => entry.node.getBoundingClientRect().bottom > 100);
        assert.equal(firstVisible.id, 52);

        chatKeepBottom = false;
        writeChatScrollMemory();
        const saved = JSON.parse(localStorage.store);
        assert.equal(saved.id, 52);
        assert.equal(saved.offset, -10);

        localStorage.store = JSON.stringify(saved);
        log.scrollTop = 0;
        restoreChatScroll();
        const restored = chatEntries.find(entry => entry.id === saved.id).node;
        assert.equal(restored.getBoundingClientRect().top, 90);
        assert.ok(restored.getBoundingClientRect().bottom > 100);
        """,
        include_resource_pages=False,
    )
