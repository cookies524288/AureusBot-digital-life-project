"""D202：断线退避重连、存活检测、延迟状态条和 resync 事件。"""

import pytest

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script

SETUP = """
state.loggedIn = true; state.incrementalUpdates = true; state.page = 'persona';
"""


def test_reconnect_backoff_continues_after_5xx() -> None:
    run_page_script(
        SETUP
        + """
        const attempts = [];
        fetch = async path => {
          assert.equal(path, '/api/status');
          attempts.push(performance.now());
          return reply(503, {detail:'暂时不可用。'});
        };
        openSocket(); sockets[0].onclose();
        await advance(999);
        assert.deepEqual(attempts, []);
        await advance(1);
        assert.deepEqual(attempts, [1000]);
        await advance(1999);
        assert.equal(attempts.length, 1);
        await advance(1);
        assert.deepEqual(attempts.slice(1), [3000]);
        await advance(4000);
        assert.deepEqual(attempts.slice(2), [7000]);
        await advance(8000);
        assert.deepEqual(attempts.slice(3), [15000]);
        await advance(16000);
        assert.deepEqual(attempts.slice(4), [31000]);
        await advance(30000);
        assert.deepEqual(attempts.slice(5), [61000]);
        await advance(30000);
        assert.deepEqual(attempts.slice(6), [91000]);
        assert.equal(sockets.length, 1);
        """
    )


@pytest.mark.parametrize("status", [401, 403])
def test_reconnect_stops_on_401(status: int) -> None:
    run_page_script(
        SETUP
        + f"""
        let reads = 0;
        fetch = async path => {{
          assert.equal(path, '/api/status');
          reads += 1;
          return reply({status}, {{detail:'请先登录。'}});
        }};
        openSocket(); sockets[0].onclose();
        await advance(1000);
        assert.equal(reads, 1);
        await advance(120000);
        assert.equal(reads, 1);
        assert.equal(sockets.length, 1);
        """
    )


@pytest.mark.parametrize("trigger", ["online", "visible"])
def test_reconnect_immediate_on_online_or_visible(trigger: str) -> None:
    run_page_script(
        SETUP
        + f"""
        let reads = 0;
        fetch = async path => {{
          assert.equal(path, '/api/status');
          reads += 1;
          return reply(200, {{}});
        }};
        openSocket(); sockets[0].onclose();
        assert.equal(reads, 0);
        if ({trigger!r} === 'online') window.listeners.online();
        else hidden(false);
        await advance(0);
        assert.equal(reads, 1);
        assert.equal(sockets.length, 2);
        assert.equal(socketWanted, true);
        """
    )


def test_page_closes_silent_socket() -> None:
    run_page_script(
        SETUP
        + """
        fetch = async path => {
          assert.equal(path, '/api/status');
          return reply(503, {});
        };
        openSocket();
        const ws = sockets[0];
        ws.readyState = 1;
        await ws.onopen();
        await advance(89999);
        assert.equal(ws.closed, undefined);
        await advance(1);
        assert.equal(ws.closed, true);
        assert.equal(socket, null);
        assert.equal(socketWanted, true);
        await advance(1000);
        assert.equal(sockets.length, 1);
        """
    )


def test_disconnect_notice_delayed_and_cleared() -> None:
    run_page_script(
        SETUP
        + """
        let online = false;
        const notice = $('conn-notice');
        fetch = async path => {
          assert.equal(path, '/api/status');
          return online ? reply(200, {}) : reply(503, {});
        };
        openSocket();
        const first = sockets[0];
        first.readyState = 1;
        await first.onopen();
        first.onclose();
        await advance(4999);
        assert.equal(notice.classList.contains('hidden'), true);
        await advance(1);
        assert.equal(notice.classList.contains('hidden'), false);
        assert.equal(notice.textContent, '连接中断，正在重连…');
        online = true;
        await advance(2000);
        assert.equal(sockets.length, 2);
        await sockets[1].onopen();
        assert.equal(notice.classList.contains('hidden'), true);
        """
    )


def test_page_handles_resync_event() -> None:
    run_page_script(
        SETUP
        + """
        state.page = 'overview';
        openSocket();
        cacheWrite('settings', {enabled:true}, CONFIG_CACHE_TTL_MS);
        let refreshes = 0;
        refreshCurrentPage = () => { refreshes += 1; };
        const event = topic => sockets[0].onmessage({data:JSON.stringify({type:'event', topic})});
        event('resync');
        assert.equal(refreshes, 1);
        assert.equal(cacheRead('settings').fresh, false);
        cacheWrite('ping-check', {ok:true});
        event('ping');
        assert.equal(refreshes, 1);
        assert.equal(cacheRead('ping-check').fresh, true);
        """
    )
