"""D201：时间线缓存过期后重进，先保留旧内容与阅读位置，再按 D197 后台刷新。"""

from tests.web.test_page_script import run_page_script


def test_timeline_stale_reentry_keeps_position() -> None:
    run_page_script(
        """
        state.loggedIn = true; state.incrementalUpdates = false; state.page = 'timeline';
        $('tl-hours').value = '24';
        const key = 'timeline:hours=24&limit=100';
        const list = $('tl-list'), scroll = $('tl-scroll');
        Object.defineProperty(list, 'textContent', {set() { this.replaceChildren(); }});
        Object.defineProperty(scroll, 'scrollHeight', {get:() => list.children.length * 200});
        Object.defineProperty(scroll, 'clientHeight', {value:200});
        let position = 0;
        Object.defineProperty(scroll, 'scrollTop', {get:() => position, set:value => {
          position = Math.max(0, Math.min(value, scroll.scrollHeight - scroll.clientHeight));
        }});
        const record = id => ({id, round_id:null, time:'2026-11-27T01:02:03Z', actor:'me',
          event_type:'message', content:'合成记录 ' + id, metadata:{}});
        let ids = [1, 2, 3, 4];
        const requests = [];
        fetch = async path => {
          if (path === '/api/status') return reply(200, {});
          assert.match(path, /^\\/api\\/timeline\\?/);
          requests.push(path);
          return reply(200, {records:ids.map(record), summary:{}, next_before_id:null});
        };
        PAGES.persona = {load: async () => {}};

        await loadTimeline(false);
        scroll.scrollTop = 100;
        assert.equal(list.children.length, 4);
        await showPage('persona');
        handleLiveEvent({topic:'timeline'});
        assert.equal(cacheRead(key).fresh, false);
        assert.equal(cacheRead(key).data.records.length, 4);
        assert.equal(scroll.scrollTop, 100);

        ids = [1, 2, 3, 4, 5];
        await showPage('timeline');
        assert.equal(list.children.length, 5);
        assert.equal(scroll.scrollTop, 100);
        assert.equal(cacheRead(key).fresh, true);
        assert.equal(cacheRead(key).data.records.length, 5);
        assert.equal(requests.length, 2);
        """
    )
