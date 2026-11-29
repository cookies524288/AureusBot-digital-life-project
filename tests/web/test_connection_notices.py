"""D202：错误提示合并，连接性提示在请求恢复后自动关闭。"""

from tests.web.test_page_script import run_page_script


def test_duplicate_error_notice_merged() -> None:
    run_page_script(
        """
        state.loggedIn = true;
        toast('同一条错误提示。', 'error');
        toast('同一条错误提示。', 'error');
        toast('同一条错误提示。', 'error');
        assert.equal($('toasts').children.length, 1);
        toast('另一条错误提示。', 'error');
        assert.equal($('toasts').children.length, 2);
        """
    )


def test_network_error_notice_dismissed_on_success() -> None:
    run_page_script(
        """
        state.loggedIn = true;
        fetch = async () => { throw new TypeError('offline'); };
        const res = await api('/api/history');
        assert.equal(res.status, 0);
        fail(res);
        assert.equal($('toasts').children[0].dataset.noticeCategory, 'connection');
        assert.equal($('toasts').children[0].children[0].lastChild.textContent,
          '连不上服务，请检查网络后再试。');

        fetch = async () => reply(200, {});
        await api('/api/status');
        await new Promise(setImmediate);
        assert.equal($('toasts').children.length, 0);
        """
    )
