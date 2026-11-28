"""总览最近动态：缓存和网络结果显示同一份活动列表。"""

from pathlib import Path

import pytest

from tests.web.test_live_foreground import foreground_clock as foreground_clock
from tests.web.test_page_script import run_page_script

ROOT = Path(__file__).resolve().parents[2]

SETUP = """
state.loggedIn = true; state.page = 'persona';
const gauge = el('div', {class:'ov-gauge'}); gauge.append($('ov-meter'));
attachOverviewField = () => ({});
const record = (id, label) => ({id, event_type:label, time:'2026-11-20T12:00:00Z'});
const snapshot = (records, since_id) => reply(200, {records, since_id, has_more:false});
const query = '/api/timeline?hours=24&limit=60';
const reads = [];
let result = () => snapshot([record(10, '测试活动甲')], 10);
fetch = async (path, {method}) => {
  assert.equal(method, 'GET');
  if (path === '/api/overview') return reply(200, {});
  if (path === query || path.startsWith(query + '&since_id=')) {
    reads.push(path);
    return result();
  }
  if (path.startsWith('/api/timeline?') && path.includes('limit=100')) return snapshot([], 0);
  throw Error('不应另发活动请求：' + path);
};
const labels = () => Array.from($('ov-activity').children,
  li => li.firstElementChild?.textContent ?? li.textContent);
"""


@pytest.mark.parametrize("empty", [False, True])
def test_prefetched_activity_on_entry(empty: bool) -> None:
    run_page_script(
        SETUP
        + ("result = () => snapshot([], 10);" if empty else "")
        + """
        await PAGE_PREFETCH.overview();
        const visit = showPage('overview');
        assert.deepEqual(labels(), [EXPECTED]);
        await visit; await advance(0);
        assert.deepEqual(labels(), [EXPECTED]); assert.deepEqual(reads, [query]);
    """.replace("EXPECTED", repr("近 24 小时没有动态" if empty else "测试活动甲"))
    )


def test_return_with_expired_activity_then_replace() -> None:
    run_page_script(
        SETUP
        + """
        await showPage('overview'); await advance(0);
        assert.deepEqual(labels(), ['测试活动甲']); assert.deepEqual(reads, [query]);
        await showPage('timeline'); await advance(OVERVIEW_CACHE_MS + 1);
        let release; result = () => new Promise(resolve => { release = resolve; });
        $('ov-activity').replaceChildren();
        const visit = showPage('overview'); await advance(0);
        const expectedReads = [query, query + '&since_id=10'];
        assert.deepEqual(labels(), ['测试活动甲']); assert.deepEqual(reads, expectedReads);
        release(snapshot([
          record(11, '测试活动乙'), record(12, '测试活动丙'), record(13, '测试活动丁')
        ], 13));
        await visit; await advance(0);
        assert.deepEqual(labels(), ['测试活动丁', '测试活动丙', '测试活动乙']);
        assert.deepEqual(reads, expectedReads);
    """
    )


def test_cold_activity_failure_is_not_empty() -> None:
    run_page_script(
        SETUP
        + """
        result = () => reply(503, {detail:'合成动态服务不可用'});
        await showPage('overview'); await advance(0);
        assert.deepEqual(labels(), ['暂时无法读取动态']); assert.deepEqual(reads, [query]);
        assert.deepEqual(
          Array.from($('ov-activity-flow').children, node => node.textContent), ['暂时无法读取活动']
        );
        assert.equal($('toasts').firstElementChild.children[0].lastChild.textContent,
          '合成动态服务不可用');
        result = () => snapshot([], 0);
        await refreshOverviewLive();
        assert.deepEqual(labels(), ['近 24 小时没有动态']);
        assert.deepEqual(reads, [query, query]);
    """
    )


def test_call_detail_card_and_state_summary_align_from_the_top() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    assert html.count('<use href="#i-call-detail"/></svg>调用详情') == 2
    assert ".ov-call-body{max-height:min(42dvh,360px);overflow:auto;" in html
    assert ".ov-grid>.ov-slot:has(#ov-state){align-self:start}" in html
    assert ".ov-grid>.ov-slot:has(#ov-state)>.ov-face{height:auto}" in html


def test_overview_background_result_does_not_move_to_the_latest_round() -> None:
    run_page_script(
        """
        const time = '2026-11-20T12:00:00Z';
        const plan = id => ({id:id + 1, round_id:id, event_type:'reply_reference', time,
          content:'建议回复', metadata:{total_first_token_ms:450}});
        const latestResult = {id:30, round_id:10, event_type:'background_images', time,
          metadata:{background_images:{round_id:10, image_count:2, status:'failed',
            duration_ms:1400, reason:'描述未保存'}}};
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const texts = () => descendants($('ov-activity-flow')).map(node => node.textContent);
        renderOverviewRound([plan(10), latestResult]);
        assert.ok(texts().includes('后台图片描述（并行）'));
        assert.ok(texts().includes('2 张 · 失败 · 1.4 秒'));
        assert.ok(texts().includes('描述未保存'));
        assert.ok(texts().includes('本轮总用时 · 0.5 秒'));
        renderOverviewRound([plan(10), plan(20), latestResult]);
        assert.ok(texts().includes('轮次 #20'));
        assert.ok(!texts().includes('后台图片描述（并行）'));
        assert.ok(!texts().includes('描述未保存'));
        """,
        include_resource_pages=False,
    )


def test_overview_masonry_measures_cards_and_tracks_layout_changes() -> None:
    run_page_script(r"""
        state.page = 'overview';
        const content = $('ov-content');
        content.classList.remove('hidden');
        const cards = [120, 180, 10].map(offsetHeight => ({
          getBoundingClientRect:() => ({height:offsetHeight}),
          style: {
            value: '', removeProperty(name) { if (name === '--ov-span') this.value = ''; },
            getPropertyValue(name) { return name === '--ov-span' ? this.value : ''; },
            setProperty(name, value) { if (name === '--ov-span') this.value = String(value); },
          },
        }));
        content.querySelectorAll = () => cards;
        let nextFrame, count = 0;
        globalThis.ResizeObserver = class { observe() {} };
        observeOverviewMasonry();
        requestAnimationFrame = callback => { nextFrame = callback; return ++count; };
        matchMedia = () => ({matches:false});
        scheduleOverviewMasonry(); scheduleOverviewMasonry(); assert.equal(count, 1); nextFrame();
        assert.deepEqual(cards.map(card => card.style.value), ['6', '8', '2']);
        matchMedia = () => ({matches:true});
        layoutOverviewMasonry();
        assert.deepEqual(cards.map(card => card.style.value), ['', '', '']);
        assert.equal(content.classList.contains('ov-masonry'), false);
        state.page = 'timeline';
        matchMedia = () => ({matches:false});
        content.classList.remove('ov-masonry');
        layoutOverviewMasonry();
        assert.equal(content.classList.contains('ov-masonry'), false);
    """)
