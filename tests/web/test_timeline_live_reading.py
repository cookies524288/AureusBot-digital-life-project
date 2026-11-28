"""推送到达时，正在读的时间线记录不应退回摘要。"""

import pytest

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script


def test_timeline_call_details_format_seconds_and_old_records() -> None:
    run_page_script(
        """
        const rows = timelineDetailRows({elapsed_ms:812,stage_timings:{planner_ms:22},
          organ_calls:[{organ:'replyer',model:'合成',status:'failed',duration_ms:null}],
          planner_tools:[{action:'query_memory',status:'completed',duration_ms:340}],
          total_first_token_ms:4000}, 'reply_delivered');
        const find = label => rows.find(row => row.label === label).node;
        const text = node => typeof node === 'string' ? node
          : node.textContent + node.children.map(text).join('');
        assert.equal(find('耗时'), '0.8 秒'); assert.equal(find('本轮总用时'),'4.0 秒');
        assert.ok(text(find('本轮阶段计时')).includes('<0.1 秒'));
        assert.ok(text(find('器官调用')).includes('replyer · 合成 · 失败 · —'));
        assert.ok(text(find('规划工具')).includes('query_memory'));
        assert.ok(text(find('规划工具')).includes('0.3 秒'));
        assert.ok(timelineDetailRows({}, 'reply_delivered')
          .some(row => row.node === '没有调用记录'));
        """,
        include_resource_pages=False,
    )


@pytest.mark.parametrize("focus", ["body", "details", "outside"])
def test_live_reading(focus: str) -> None:
    run_page_script(
        r"""
        state.loggedIn = true; state.page = 'timeline';
        state.incrementalUpdates = false;
        const list = $('tl-list'), scroll = $('tl-scroll');
        Object.defineProperty(list, 'textContent', {set() { this.replaceChildren(); }});
        const descendants = n => n.children.flatMap(c => [c, ...descendants(c)]);
        list.querySelectorAll = selector => descendants(list)
          .filter(n => n.classList.contains(selector.slice(1)));
        const create = document.createElement;
        document.createElement = tag => {
          const n = create(tag);
          n.querySelector = selector => descendants(n)
            .find(c => c.classList.contains(selector.slice(1))) ?? null;
          return n;
        };
        const full = '相同开头'.repeat(90);
        const record = id => ({id, round_id:1, time:'2026-11-27T01:02:03Z', actor:'me',
          event_type:'message', content:full + id, metadata:{test:'详情'}});
        let ids = [1,2];
        fetch = async () => reply(200, {records:ids.map(record),summary:{},next_before_id:null});
        const push = async () => { handleLiveEvent({topic:'timeline'}); await advance(250); };
        const rows = () => list.querySelectorAll('.tl-item');
        const button = row => row.children.find(n => n.tagName === 'BUTTON');
        const details = row => row.children.find(n => n.tagName === 'DETAILS');
        const control = () => ({body:button(rows()[0]), details:details(rows()[0]).children[0],
          outside:$('tl-hours')})['FOCUS'];
        scroll.scrollHeight = 1000;
        await loadTimeline(false);
        assert.equal(list.children[0].tagName, 'SECTION');
        button(rows()[0]).click(); details(rows()[0]).open = true;
        control().focus(); scroll.scrollTop = 70;
        ids = [1,2,3]; await push();
        assert.equal(rows().length, 3);
        assert.equal(rows()[0].querySelector('.tl-content').textContent, full + '1');
        assert.equal(button(rows()[0]).getAttribute('aria-expanded'), 'true');
        assert.equal(details(rows()[0]).open, true);
        assert.equal(control(), document.activeElement);
        assert.equal(scroll.scrollTop, 70);
        assert.equal(button(rows()[1]).getAttribute('aria-expanded'), 'false');
        ids = [2,3]; await push();
        assert.equal(scroll.scrollTop, 70);
        ids = [1,2,3]; await push();
        assert.equal(scroll.scrollTop, 70);
        assert.equal(button(rows()[0]).getAttribute('aria-expanded'), 'false');
        assert.ok(!details(rows()[0]).open);
    """.replace("FOCUS", focus)
    )


def test_live_timeline_follows_only_when_already_near_bottom() -> None:
    run_page_script(
        r"""
        state.loggedIn = true; state.page = 'timeline'; state.incrementalUpdates = false;
        const list = $('tl-list'), scroll = $('tl-scroll');
        Object.defineProperty(list, 'textContent', {set() { this.replaceChildren(); }});
        Object.defineProperty(scroll, 'scrollHeight', {value:1000, writable:true});
        Object.defineProperty(scroll, 'clientHeight', {value:300});
        const record = id => ({id, round_id:null, time:'2026-11-27T01:02:03Z', actor:'me',
          event_type:'message', content:'合成记录 ' + id, metadata:{}});
        let ids = [1, 2];
        fetch = async () => reply(200, {records:ids.map(record), summary:{}, next_before_id:null});
        const push = async () => { handleLiveEvent({topic:'timeline'}); await advance(250); };
        await loadTimeline(false);
        scroll.scrollTop = 100;
        ids = [1, 2, 3]; await push();
        assert.equal(scroll.scrollTop, 100);
        scroll.scrollTop = 700;
        ids = [1, 2, 3, 4]; await push();
        assert.equal(scroll.scrollTop, 1000);
        """
    )
