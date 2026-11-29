"""D201：实时事件和重连只把页面缓存标过期，数据保留；去抖有最长等待。"""

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script

SETUP = """
state.loggedIn = true; state.incrementalUpdates = false; openSocket();
$('tl-hours').value = '24';
const query = 'hours=24&limit=100', key = 'timeline:' + query, url = '/api/timeline?' + query;
const event = topic => sockets[0].onmessage({data:JSON.stringify({type:'event', topic})});
const shown = () => $('tl-summary').children[0]?.children[1].textContent;
"""


def test_live_event_marks_cache_stale_without_dropping() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'timeline';
        let reads = 0;
        fetch = async path => {
          assert.equal(path, url); reads++;
          return reply(200, {records:[], summary:{sample:String(reads)}, next_before_id:null});
        };
        await loadTimeline(false);
        assert.equal(cacheRead(key).data.summary.sample, '1');
        assert.equal(cacheRead(key).fresh, true);
        event('timeline');
        assert.equal(cacheRead(key).data.summary.sample, '1');
        assert.equal(cacheRead(key).fresh, false);
        assert.equal(shown(), '1');
        await advance(250);
        assert.equal(cacheRead(key).data.summary.sample, '2');
        assert.equal(cacheRead(key).fresh, true);
        assert.equal(shown(), '2');
        """
    )


def test_reconnect_marks_all_stale() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'persona';
        cacheWrite(key, {records:[], summary:{sample:'旧'}}, TIMELINE_CACHE_MS);
        cacheWrite('inbox-conversations', {enabled:true, conversations:[]}, INBOX_CACHE_MS);
        cacheWrite('settings', {enabled:true}, CONFIG_CACHE_TTL_MS);
        fetch = async path => {
          assert.equal(path, '/api/status');
          return reply(200, {});
        };
        sockets[0].onclose();
        await advance(3000);
        await sockets[1].onopen();
        for (const entry of [cacheRead(key), cacheRead('inbox-conversations'),
          cacheRead('settings')]) {
          assert.ok(entry);
          assert.equal(entry.fresh, false);
        }
        assert.equal(cacheRead(key).data.summary.sample, '旧');
        assert.deepEqual(cacheRead('inbox-conversations').data.conversations, []);
        assert.equal(cacheRead('settings').data.enabled, true);
        """
    )


def test_stale_generation_response_not_marked_fresh() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'timeline';
        let version = '旧', slow = false, release;
        fetch = async path => {
          assert.equal(path, url);
          const data = {records:[], summary:{sample:version}, next_before_id:null};
          if (slow) await new Promise(resolve => { release = resolve; });
          return reply(200, data);
        };
        await loadTimeline(false);
        assert.equal(cacheRead(key).data.summary.sample, '旧');
        slow = true;
        const beforeEvent = loadTimeline(false, false, true);
        event('timeline');
        assert.equal(cacheRead(key).data.summary.sample, '旧');
        assert.equal(cacheRead(key).fresh, false);
        version = '新';
        release();
        await beforeEvent;
        assert.equal(cacheRead(key).data.summary.sample, '旧');
        assert.equal(cacheRead(key).fresh, false);
        slow = false;
        await loadTimeline(false, false, true);
        assert.equal(cacheRead(key).data.summary.sample, '新');
        assert.equal(cacheRead(key).fresh, true);
        """
    )


def test_live_refresh_max_wait() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'timeline';
        let reads = 0;
        fetch = async path => {
          assert.equal(path, url); reads++;
          return reply(200, {records:[], summary:{sample:String(reads)}, next_before_id:null});
        };
        await loadTimeline(false);
        assert.equal(reads, 1);
        for (let index = 0; index < 20; index += 1) {
          event('timeline');
          await advance(100);
        }
        assert.equal(reads, 2);
        await advance(1000);
        assert.equal(reads, 2);
        """
    )
