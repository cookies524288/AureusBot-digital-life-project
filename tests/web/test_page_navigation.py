"""用可控制返回顺序的假接口检查网页切换和按钮状态。"""

import re

from tests.web.test_page_script import ROOT, run_page_script


def test_brand_and_navigation_width_share_non_overshooting_motion() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    assert "--brand-ease:cubic-bezier(.3,.72,.2,1);--brand-dur:.46s;" in html
    assert "cubic-bezier(.2,.85,.25,1.1)" not in html
    assert re.search(
        r"\.brand-content\{[^}]*transition:transform var\(--brand-dur\) var\(--brand-ease\);",
        html,
    )
    assert re.search(
        r"nav\.side\{[^}]*transition:width var\(--brand-dur\) var\(--brand-ease\),"
        r"border-color var\(--dur\) var\(--ease\),box-shadow var\(--dur\) var\(--ease\)\}",
        html,
    )
    assert "@media(prefers-reduced-motion:reduce){nav.side,.brand-content{transition:none}}" in html


def test_brand_home_is_a_button_and_refocuses_overview_without_reloading() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    assert re.search(r'<button type="button" id="brand-home"[^>]*aria-label="返回总览"', html)
    run_page_script(
        r"""
        let loads = 0;
        PAGES.overview.load = async () => { loads++; };
        document.querySelectorAll = query => query === 'section.page' ? [$('page-overview')] : [];
        state.page = 'monitor';
        await $('brand-home').listeners.click[0]();
        assert.equal(state.page,'overview');
        assert.equal(document.activeElement,$('page-overview'));
        await $('brand-home').listeners.click[0]();
        assert.equal(loads,1);
        """
    )


def test_controls_start_disabled_before_javascript() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    for control in ("chat-send", "ky-add", "md-add-model", "tl-more"):
        assert re.search(rf'<button\b[^>]*\bid="{control}"[^>]*\bdisabled\b', html), control


def test_native_and_searchable_select_share_the_same_surface_and_focus() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    selector = "select,.searchable-select>.btn{"
    rule = html.split(selector, 1)[1].split("}", 1)[0]
    for declaration in (
        "border:1px solid var(--border)",
        "border-radius:var(--radius-sm)",
        "background-color:var(--surface)",
        "appearance:none",
        "min-height:36px",
    ):
        assert declaration in rule
    assert "select:focus,.searchable-select>.btn:focus-visible{" in html


def test_images_bookmark_opens_requested_tab_without_loading_memory_query() -> None:
    run_page_script(
        r"""
        const paths = [];
        fetch = async path => { paths.push(path); return reply(500, {detail:'测试读取失败'}); };
        state.loggedIn = true;
        Object.assign($('pictures-result'), {clientHeight:200, clientWidth:200});
        globalThis.getComputedStyle = () => ({rowGap:'10px', getPropertyValue:() => '80px'});
        history.replaceState = (_, __, hash) => { location.hash = hash; };
        await showPage('images');
        assert.equal(state.page, 'memory');
        assert.equal(location.hash, '#memory');
        assert.equal($('memory-panel-images').classList.contains('hidden'), false);
        assert.equal(paths.length, 1);
        const [path, query] = paths[0].split('?');
        assert.equal(path, '/api/resources/pictures');
        assert.equal(new URLSearchParams(query).get('availability'), '');
        """
    )


def test_navigation_callback_follows_only_the_visit_that_requested_it() -> None:
    run_page_script(
        r"""
        const loads = [];
        PAGES.config.load = () => new Promise(resolve => loads.push(resolve));
        PAGES.persona.load = () => {};
        let selections = 0;
        const jump = showPage('config', () => selections++);
        await showPage('persona');
        const returning = showPage('config');
        loads[0]();
        await jump;
        assert.equal(selections, 0);
        loads[1]();
        await returning;
        $('page-config').classList.add('active');
        await showPage('config', () => selections++);
        assert.equal(selections, 1);
        """
    )


def test_last_model_read_wins_when_routes_share_the_config() -> None:
    run_page_script(
        r"""
        const loads = [];
        api = () => new Promise(resolve => loads.push(resolve));
        function config(name) {
          return {ok:true, data:{config:{providers:[{name}], models:[], organs:{}}}};
        }
        const older = loadModelsConfig();
        const newer = loadModelsConfig();
        loads[1](config('new'));
        await newer;
        loads[0](config('old'));
        await older;
        assert.equal(mdl.cfg.providers[0].name, 'new');
        """
    )


def test_key_actions_stay_unavailable_until_a_successful_read() -> None:
    run_page_script(
        r"""
        const loads = [];
        api = () => new Promise(resolve => loads.push(resolve));
        const first = loadKeysPage();
        assert.equal($('ky-add').disabled, true);
        const second = loadKeysPage();
        loads[0]({ok:true, data:{vault:'ok', entries:[]}});
        await first;
        assert.equal($('ky-add').disabled, true);
        loads[1]({ok:false, status:0});
        await second;
        assert.equal($('ky-add').disabled, true);
        assert.match($('ky-status').textContent, /连不上服务/);
        const retry = loadKeysPage();
        loads[2]({ok:true, data:{vault:'ok', entries:[]}});
        await retry;
        assert.equal($('ky-add').disabled, false);
        assert.equal($('ky-status').classList.contains('hidden'), true);
        """
    )


def test_timeline_paginates_once_and_never_uses_a_cursor_for_another_filter() -> None:
    run_page_script(
        r"""
        const loads = [];
        api = path => new Promise(resolve => loads.push({path, resolve}));
        renderTimeline = () => {};
        const result = next => ({ok:true, data:{records:[], next_before_id:next}});
        const first = loadTimeline(false);
        loads[0].resolve(result(42));
        await first;
        const more = loadTimeline(true);
        await loadTimeline(true);
        assert.equal(loads.length, 2);
        assert.match(loads[1].path, /before_id=42/);
        tl.filter = 'judgment';
        const switched = loadTimeline(false, true);
        loads[2].resolve({ok:false, status:0});
        await switched;
        loads[1].resolve(result(35));
        await more;
        assert.equal($('tl-more').disabled, true);
        await loadTimeline(true);
        assert.equal(loads.length, 3);
        """
    )


def test_overview_latest_round_updates_without_exposing_a_raw_object() -> None:
    run_page_script(
        r"""
        const content = '建议不回复\n依据：<b>只是在道别</b>';
        const record = {round_id:5, event_type:'reply_reference', content,
          channel:'qq', visibility:'group', time:'2026-11-23T10:00:00Z',
          metadata:{internal:'不应显示的内部数据'}};
        const nodes = node => [node, ...node.children.flatMap(nodes)];
        const flow = () => nodes($('ov-activity-flow'));
        renderOverviewRound([{...record, round_id:2, content:'上一轮'}, record]);
        const text = flow().map(node => node.textContent);
        assert.ok(text.includes('轮次 #5')); assert.ok(text.includes(content));
        assert.ok(!text.includes('上一轮'));
        assert.ok(!text.join('').match(/内部数据|\[object Object\]/));
        assert.ok(!flow().some(node => node.tagName === 'B'));
        renderOverviewRound([]);
        assert.ok(flow().some(node => node.textContent === '待机中'));
        assert.ok(!flow().some(node => node.textContent === content));
        """
    )


def test_timeline_details_translate_fields_and_preserve_plain_text() -> None:
    run_page_script(
        r"""
        const card = timelineItem({id:1, actor:'me', channel:'qq', visibility:'group',
          event_type:'reply_reference', content:'建议不回复',
          metadata:{channel:'qq',plan:{reply:false,reason:'<b>只是道别</b>'},in_reply_to:[9]}},false);
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const nodes = descendants(card);
        const text = nodes.map(node => node.textContent);
        const labels = ['群聊','QQ','规划建议','是否建议回复','否','依据','<b>只是道别</b>'];
        for (const expected of labels) {
          assert.ok(text.includes(expected), expected);
        }
        assert.equal(nodes.some(node => ['PRE','B'].includes(node.tagName)), false);
        assert.doesNotMatch(text.join(' '), /\b9\b|in_reply_to/);
        """
    )


def test_monitor_visibility_tags_do_not_change_timeline_or_overview_records() -> None:
    run_page_script(
        r"""
        const scopes = ['private', 'user_only', 'group', 'public'];
        const originalLabels = ['仅自己可见', '仅用户可见', '群聊', '公开'];
        const records = scopes.map((visibility, index) => ({
          id:index + 1, actor:'system', event_type:'judgment', visibility,
          content:'合成记录 ' + visibility, time:'2026-11-24T10:00:00Z',
        }));
        const badge = card => card.children[0].children
          .find(node => node.className === 'tag')?.textContent;
        api = async path => ({ok:true, data:path === '/api/overview' ? {} : {records}});
        state.loggedIn = true;
        state.page = 'monitor';
        await PAGES.monitor.load();
        for (const id of ['mo-hormones', 'mo-recent', 'mo-persona']) {
          const rows = $(id).children;
          assert.equal(rows.length, records.length);
          for (const [index, record] of records.entries()) {
            const row = rows.find(node => node.dataset.recordId === String(record.id));
            assert.equal(row.children[1].textContent, record.content);
            assert.equal(badge(row), index < 2 ? '仅用户可见' : undefined);
          }
        }
        tl.records = records;
        renderTimeline();
        for (const [index, record] of records.entries()) {
          assert.equal(record.visibility, scopes[index]);
          const row = $('tl-list').children.find(
            node => node.dataset.recordId === String(record.id));
          assert.equal(badge(row), originalLabels[index]);
          renderOverviewRound([{...record, round_id:record.id}]);
          const all = node => [node, ...node.children.flatMap(all)];
          const flow = all($('ov-activity-flow'));
          assert.ok(flow.some(node => node.textContent === record.content));
          assert.ok(flow.every(node => node.className !== 'tag'));
        }
        """
    )


def test_timeline_rounds_merge_across_pages_and_never_label_plans_as_sent() -> None:
    run_page_script(
        r"""
        const time = '2026-11-24T10:00:00Z';
        const record = (id, event_type, round_id, extra = {}) => ({id, time, actor:'me',
          visibility:'user_only', event_type, content:'正文 ' + id,
          ...(round_id ? {round_id} : {}), ...extra});
        const planning = record(3, 'reply_reference', 5, {metadata:{actions:[
          {action:'query_memory', status:'completed'},
          {action:'reply', status:'completed', reference:'只是参考'}]}});
        // 两个来源的轮次 5、6 交错，第 5 轮被翻页边界从中间切开，另有一条无轮次旧记录。
        const older = [record(1, 'message', null), record(2, 'judgment', 5), planning];
        const latest = [record(4, 'judgment', 6), record(5, 'reply_delivered', 5),
          record(6, 'reply_delivery_failed', 6), record(7, 'reply_delivered', 5)];
        const pages = [{records:latest, next_before_id:4}, {records:older, next_before_id:null}];
        Object.defineProperty($('tl-list'), 'textContent', {set() { this.children = []; }});
        api = async () => ({ok:true, data:{...pages.shift(), context:{message_limit:2,
          boundary_id:6}}});
        await loadTimeline(false);
        await loadTimeline(true);
        const list = $('tl-list').children;
        const descendants = node => [node, ...node.children.flatMap(descendants)];
        const texts = node => descendants(node).map(item => item.textContent);
        const sections = list.filter(node => node.className === 'tl-round');
        const ids = section => section.children.filter(node => node.className.startsWith('tl-item'))
          .map(item => texts(item).find(text => /^#\d+$/.test(text)));
        // 上下文分界内外各画一次边框；翻页拼接后同一轮的记录合在一组，标题只出现一次。
        assert.deepEqual(sections.map(section => section.attributes['aria-label']),
          ['对话轮次 #5', '对话轮次 #6', '对话轮次 #6', '对话轮次 #5']);
        assert.equal(JSON.stringify(sections.map(ids)),
          JSON.stringify([['#2', '#3', '#5'], ['#4'], ['#6'], ['#7']]));
        assert.equal(list.filter(node => node.className === 'tl-divider').length, 1);
        assert.equal(list.indexOf(sections[1]) + 2, list.indexOf(sections[2]));
        assert.equal(list[list.indexOf(sections[1]) + 1].className, 'tl-divider');
        for (const title of ['对话轮次 #5', '对话轮次 #6']) {
          assert.equal(list.filter(node => texts(node).includes(title)).length, 1, title);
        }
        const legacy = list[0];
        assert.equal(legacy.className, 'tl-item');
        assert.ok(texts(legacy).includes('历史回复 · 未标投递'));
        const all = list.flatMap(texts);
        assert.ok(all.includes('本轮行动记录'));
        assert.ok(all.includes('回复建议：只是参考'));
        assert.ok(all.includes('选择回复 · 完成'));
        const plan = sections[0].children.find(node => node.dataset.recordId === '3');
        assert.ok(!texts(plan).includes('回复 · 已投递'));
        assert.ok(all.includes('回复 · 未确认投递'));
        assert.equal(all.filter(text => text === '回复 · 已投递').length, 2);
        """
    )


def test_model_probe_details_describe_media_and_embedding_dimensions() -> None:
    run_page_script(
        r"""
        const lines = probeInputLines({messages:[{content:[{type:'text',text:'颜色？'},
          {type:'image_url',image_url:{url:'data:image/png;base64,FAKE'}}]}]});
        assert.deepEqual(lines, ['颜色？','测试图片']);
        assert.equal(probeReplyText({capability:'embedding',reply:'[0.1,0.2]'}), '收到 2 维向量。');
        assert.equal(probeReplyText({capability:'vision',reply:'蓝色'}), '蓝色');
        """
    )
