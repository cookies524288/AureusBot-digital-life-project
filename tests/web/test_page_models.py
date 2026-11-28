"""模型页交互与回退确认：直接运行页面脚本，不使用真实接口。"""

from tests.web.test_page_script import ROOT, run_page_script


def test_model_action_buttons_keep_accessible_names_and_danger_style() -> None:
    run_page_script(
        r"""
        for (const [icon,label] of [['zap','测速'],['pencil','编辑'],['trash','删除']]) {
          const button = modelAction(icon,label,{name:'样本'},()=>{});
          assert.ok(button.classList.contains('model-action'));
          assert.equal(button.classList.contains('delete'),icon==='trash');
          assert.equal(button.getAttribute('aria-label'),label+'模型 样本');
        }
        """
    )


def test_catalog_load_error_and_selection_keeps_manual_identifier_editable() -> None:
    run_page_script(
        r"""
        const provider = {name:'p',protocol:'openai'};
        mdl.cfg = {providers:[provider],models:[],organs:{}}; mdl.baseline = clone(mdl.cfg);
        let finish;
        api = async () => new Promise(resolve => { finish = resolve; });
        const walk = node => [node,...node.children.flatMap(walk)];
        openModelEditor(null,'first');
        const nodes = walk($('model-editor-body'));
        const trigger = nodes.find(n=>n.getAttribute('aria-haspopup')==='listbox');
        const search = nodes.find(n=>n.getAttribute('role')==='searchbox');
        const id = nodes.find(n=>n.getAttribute('aria-label')==='模型标识符');
        const row = nodes.find(n=>n.classList.contains('catalog-row'));
        const status = row.parentElement.lastChild;
        assert.ok(trigger.disabled && search.disabled); assert.equal(id.value,'first');
        finish({ok:false,status:404,data:{detail:'Not Found'}});
        await new Promise(setImmediate);
        assert.ok(status.textContent.includes('未加载模型目录接口'));
        assert.ok(trigger.disabled && search.disabled); assert.equal(id.disabled,false);
        catalogs.set(catalogKey(provider),Promise.resolve({ok:true,data:{models:['first','BLUE']}}));
        await row.listeners.catalogupdate[0]();
        trigger.click(); search.value='bl'; search.listeners.input[0]();
        const option = walk(row).find(n=>n.getAttribute('role')==='option');
        assert.equal(option.textContent,'BLUE'); option.click();
        assert.equal(id.value,'BLUE'); assert.equal(document.activeElement,trigger);
        assert.equal(trigger.getAttribute('aria-expanded'),'false');
        """
    )


def test_organ_search_keyboard_selection_through_existing_change_handler() -> None:
    run_page_script(
        r"""
        const walk = node => [node,...node.children.flatMap(walk)];
        mdl.cfg = {providers:[{name:'Cloud',protocol:'openai'}],
          models:['red','blue'].map(name => ({name,kind:'llm',provider:'Cloud'})),
          organs:{replyer:{models:[]}}};
        markDirty = () => {}; renderModels = () => {}; notifyModelWarnings = () => {};
        openOrganEditor('replyer');
        const nodes = walk($('editor-body'));
        const trigger = nodes.find(n=>n.getAttribute('aria-haspopup')==='listbox');
        const search = nodes.find(n=>n.getAttribute('role')==='searchbox');
        const panel = search.parentElement, list = panel.lastChild;
        const key = key => search.listeners.keydown[0]({key, preventDefault(){},
          stopPropagation(){}});
        trigger.click(); assert.equal(document.activeElement,search);
        assert.equal(search,panel.children[0]);
        search.value='missing'; search.listeners.input[0]();
        assert.equal(list.lastChild.textContent,'没有匹配的模型');
        key('Escape'); assert.equal(document.activeElement,trigger);
        assert.equal(trigger.getAttribute('aria-expanded'),'false');
        trigger.click(); search.value='CLOUD'; search.listeners.input[0]();
        assert.equal(list.children[0].getAttribute('aria-label'),'Cloud');
        key('ArrowDown'); key('ArrowDown'); key('ArrowUp'); key('Enter');
        assert.equal(mdl.cfg.organs.replyer.models.join(','),'red');
        assert.equal(document.activeElement,trigger);
        trigger.click(); key('Tab'); assert.equal(trigger.getAttribute('aria-expanded'),'false');
        """
    )


def test_effort_editor_keeps_capabilities_separate_from_the_selected_level() -> None:
    run_page_script(
        r"""
        const walk = node => [node, ...node.children.flatMap(walk)];
        const model = normalizeModel({name:'test', identifier:'test', provider:'p', kind:'llm',
          reasoning_levels:[], extra_params:{top_p:0.8}});
        mdl.cfg = {providers:[{name:'p',protocol:'openai'}], models:[model], organs:{}};
        mdl.choices.reasoning_levels = 'none minimal low medium high xhigh max default'.split(' ');
        openModelEditor(model);
        const nodes = walk($('model-editor-body'));
        const choices = nodes.filter(node => node.classList.contains('model-level-choice'));
        const effort = nodes.find(node => node.getAttribute('aria-label') === '思考等级');
        assert.equal(effort.children.length,1);
        assert.ok(!nodes.some(n => n.textContent === '启用思考'));
        const check = (level, checked) => {
          const input = choices.find(n => n.lastChild.textContent.includes(level)).children[0];
          input.checked = checked;
          input.listeners.change[0]();
        };
        const preview = nodes.find(node => node.classList.contains('model-effort-preview'));
        check('low',true); check('high',true);
        assert.equal(effort.value,'');
        assert.equal(preview.textContent,'不发送思考参数');
        assert.equal(effort.children.map(n => n.getAttribute('value')).join(','),',low,high');
        effort.value='high'; effort.listeners.change[0]();
        assert.equal(preview.textContent,'reasoning_effort: high');
        check('low',false);
        assert.equal(effort.value,'high');
        const open = () => {
          nodes.find(node => node.classList.contains('model-extra-button')).click();
          walk($('extra-params-body')).find(node => node.textContent === 'JSON 编辑').click();
          return walk($('extra-params-body')).find(node => node.tagName === 'TEXTAREA');
        };
        const edit = (input, value) => {
          input.value = JSON.stringify({top_p:0.8,reasoning_effort:value});
          input.listeners.input[0](); $('extra-params-footer').lastChild.click();
        };
        const input = open();
        for (const value of ['unknown',123,[],{}]) {
          edit(input,value);
          assert.equal($('extra-params-dialog').open,true);
          assert.ok(walk($('extra-params-body')).some(n=>n.textContent.startsWith('思考力度必须是')));
          assert.equal(preview.textContent,'reasoning_effort: high');
        }
        edit(input,'max'); assert.equal($('extra-params-dialog').open,false);
        assert.equal(preview.textContent,'reasoning_effort: max');
        assert.equal(effort.value,'max');
        edit(open(),null);
        assert.equal(effort.value,'');
        assert.equal(preview.textContent,'不发送思考参数');
        edit(open(),'high');
        let submitted;
        validFields = () => true;
        saveModelsConfig = async cfg => { submitted = cfg.models[0]; return false; };
        await $('model-editor-footer').lastChild.listeners.click[0]();
        assert.equal(JSON.stringify(submitted.reasoning_levels),'["high","max"]');
        assert.equal(submitted.extra_params.reasoning_effort,'high');
        assert.equal(submitted.extra_params.top_p,0.8);
        assert.equal(model.extra_params.reasoning_effort,undefined);
        """
    )


def test_off_options_follow_verified_model_and_endpoint_and_keep_raw_on_noop() -> None:
    run_page_script(
        r"""
        const walk = node => [node, ...node.children.flatMap(walk)];
        const options = node => Array.from(node.children,item => item.getAttribute('value'));
        const native = {thinking:{type:'enabled',budget_tokens:2200},top_p:0.8};
        const model = normalizeModel({name:'test', identifier:'gpt-5.1', provider:'p', kind:'llm',
          reasoning_levels:['none','high'], extra_params:native});
        mdl.cfg = {providers:[{name:'p',protocol:'openai'}, {name:'proxy',protocol:'openai',
          base_url:'http://localhost:8080'}], models:[model], organs:{replyer:{models:['test']}}};
        mdl.choices.reasoning_levels = ['none','low','high','default'];
        mdl.choices.reasoning_off = {openai:{hostname:'api.openai.com',identifiers:['gpt-5.1']}};
        openModelEditor(model);
        const nodes = walk($('model-editor-body'));
        const field = label => nodes.find(n => n.getAttribute('aria-label') === label);
        const effort = field('思考等级'), provider = field('API 提供商');
        const identifier = field('模型标识符');
        assert.deepEqual(options(effort),['','none','high','raw']);
        assert.equal(effort.value,'raw');
        let submitted;
        validFields = () => true;
        saveModelsConfig = async cfg => {submitted = cfg.models[0]; return false;};
        const save = () => $('model-editor-footer').lastChild.listeners.click[0]();
        await save(); assert.equal(JSON.stringify(submitted.extra_params),JSON.stringify(native));
        provider.value='proxy'; for (const change of provider.listeners.change) change();
        assert.ok(!options(effort).includes('none'));
        provider.value='p'; for (const change of provider.listeners.change) change();
        identifier.value='o3'; for (const input of identifier.listeners.input) input();
        assert.ok(!options(effort).includes('none'));
        identifier.value='gpt-5.1'; for (const input of identifier.listeners.input) input();
        effort.value='none'; effort.listeners.change[0]();
        await save();
        assert.equal(JSON.stringify(submitted.extra_params),'{"top_p":0.8,"reasoning_effort":"none"}');
        effort.value=''; effort.listeners.change[0]();
        await save(); assert.equal(JSON.stringify(submitted.extra_params),'{"top_p":0.8}');
        markDirty = () => {}; renderModels = () => {}; notifyModelWarnings = () => {};
        openOrganEditor('replyer');
        const findOrganEffort = () => walk($('editor-body')).find(n =>
          n.getAttribute('aria-label') === '思考等级');
        const organEffort = findOrganEffort();
        assert.deepEqual(options(organEffort),['','default','none','high']);
        organEffort.value='default'; organEffort.listeners.change[0]();
        assert.equal(mdl.cfg.organs.replyer.reasoning_effort,'default');
        model.identifier='o3'; openOrganEditor('replyer');
        assert.deepEqual(options(findOrganEffort()),['','default','high']);
        """
    )


def test_late_close_event_preserves_reopened_model_editor() -> None:
    run_page_script(
        r"""
        const dialog = $('editor-dialog');
        openEditor('厂商', el('div'), false);
        dialog.close();
        const newForm = el('div');
        openEditor('模型', newForm, false);
        dialog.listeners.close[0]();
        assert.equal($('editor-body').children[0], newForm);
        dialog.close();
        dialog.listeners.close[0]();
        assert.equal($('editor-body').children.length, 0);
        """
    )


def test_explanatory_copy_is_removed_from_the_page_and_cards() -> None:
    html = (ROOT / "aureus/web/static/index.html").read_text(encoding="utf-8")
    for text in (
        "它此刻的状态。",
        "和它直接说话，这里说的话也会记进时间线。每条都标明来自哪个通道。",
        "它想成为的样子，随真实经历慢慢变化。",
    ):
        assert text not in html


def test_toast_fades_out_before_removing_the_node() -> None:
    run_page_script(
        r"""
        timers.length = 0;
        toast('动画验收');
        const node = $('toasts').children.at(-1);
        let finish;
        const finished = new Promise(resolve => { finish = resolve; });
        node.getAnimations = () => [{finished}];
        assert.equal(node.removed, undefined);
        timers.shift()();
        assert.equal(node.classList.contains('leaving'), true);
        assert.equal(node.removed, undefined);
        finish();
        await finished;
        await Promise.resolve();
        assert.equal(node.removed, true);
        """
    )


def test_repeated_model_warnings_share_one_visible_toast() -> None:
    run_page_script(
        r"""
        toast('replyer未配置模型', 'error');
        toast('replyer未配置模型', 'error');
        assert.equal($('toasts').children.length, 1);
        """
    )


def test_model_results_expire_and_errors_require_individual_dismissal() -> None:
    run_page_script(
        r"""
        let now = 0;
        const pending = [];
        setTimeout = (callback, delay) => pending.push({callback, at:now + delay});
        const advance = async time => {
          now = time;
          while (pending[0]?.at <= now) pending.shift().callback();
          await Promise.resolve();
        };
        const model = {name:'合成模型', identifier:'test', provider:'合成厂商', kind:'llm'};
        mdl.baseline = {models:[model]};
        mdl.provider = model.provider;
        api = async path => path === '/api/models/test'
          ? {ok:true, data:{model:model.name, provider:model.provider, kind:'llm', checks:[]}}
          : {ok:true, data:{latency_ms:1}};
        const probes = $('model-test-status');
        const toasts = $('toasts');
        const showError = detail => {
          fail({status:400, data:{detail}});
          toasts.lastChild.getAnimations = () => [];
        };
        await testModel(model);
        showError('第一条合成提示');
        const firstProbe = probes.lastChild, firstToast = toasts.lastChild;
        await advance(1000);
        await $('md-test-provider').listeners.click[0]();
        showError('第二条合成提示');
        const secondProbe = probes.lastChild, secondToast = toasts.lastChild;
        const assertVisible = (host, ...expected) => {
          assert.equal(host.children.length, expected.length);
          assert.ok(expected.every((notice, index) => host.children[index] === notice));
        };
        await advance(4999);
        assertVisible(probes, firstProbe, secondProbe);
        assertVisible(toasts, firstToast, secondToast);
        await advance(5000);
        assertVisible(probes, secondProbe);
        assertVisible(toasts, firstToast, secondToast);
        firstToast.lastChild.lastChild.click(); await new Promise(setImmediate);
        assertVisible(toasts, secondToast);
        await advance(5999);
        assertVisible(probes, secondProbe);
        assertVisible(toasts, secondToast);
        await advance(6000);
        assertVisible(probes);
        assertVisible(toasts, secondToast);
        secondToast.lastChild.lastChild.click(); await new Promise(setImmediate);
        assertVisible(toasts);
        """
    )


def test_loading_models_does_not_replace_newer_edits() -> None:
    run_page_script(
        r"""
        mdl.cfg = {providers: [], models: [], organs: {}};
        mdl.defaults = {organs: {models: []}};
        const oldConfig = clone(mdl.cfg);
        let release;
        api = async (path, method) => method === 'PUT'
          ? {ok:true, data:{}} : new Promise(resolve => { release = resolve; });
        const loading = loadModelsConfig();
        mdl.cfg.organs.replyer = emptyOrgan();
        await markDirty();
        release({ok:true, data:{config:oldConfig}});
        await loading;
        assert.deepEqual(mdl.cfg.organs.replyer.models, []);
        """
    )


def test_model_delete_survives_a_config_refresh_during_confirmation() -> None:
    run_page_script(
        r"""
        mdl.cfg = {providers: [], models: [{name:'first'}], organs: {}};
        let accept;
        confirmAction = () => new Promise(resolve => { accept = resolve; });
        const removing = removeModel(mdl.cfg.models[0]);
        mdl.cfg = clone(mdl.cfg);
        accept(true);
        await removing;
        assert.equal(mdl.cfg.models.length, 0);
        """
    )


def test_builtin_organ_has_no_delete_action() -> None:
    run_page_script(
        r"""
        mdl.cfg = { providers: [], models: [], organs: { replyer: { models: [] } } };
        mdl.builtin = ['replyer', 'planner', 'judge', 'summarizer'];
        const card = organCard('replyer', mdl.cfg.organs.replyer);
        const walk = node => [node, ...(node.children || []).flatMap(walk)];
        assert.equal(walk(card).some(node => node.textContent === '删除器官'), false);
        """
    )


def test_deleting_a_used_model_keeps_the_reference_and_warns() -> None:
    run_page_script(
        r"""
        const model = {name: 'first', provider: 'local'};
        mdl.cfg = {providers: [{name:'local'}], models:[model],
          organs:{replyer:{models:['first']}}};
        const messages = [];
        toast = message => messages.push(message);
        globalThis.confirmAction = async () => true;
        await removeModel(model);
        assert.equal(mdl.cfg.models.length, 0);
        assert.deepEqual(mdl.cfg.organs.replyer.models, ['first']);
        assert.equal(messages.some(message => message.includes('replyer引用了不存在的模型')), true);
        """
    )


def test_declining_a_persona_rollback_makes_no_request() -> None:
    run_page_script(
        r"""
        let requests = 0;
        let question = '';
        $('page-persona').querySelector = () => ({});
        globalThis.confirmAction = async text => { question = text; return false; };
        fetch = async () => { requests++; return reply(403, {detail:'测试拒绝'}); };
        const card = personaLayerCard('mutable', '可变人格', '', [{id:1, content:'旧版本'}]);
        const walk = node => [node, ...(node.children || []).flatMap(walk)];
        const button = walk(card).find(node => node.textContent === '用这个版本');
        await button.listeners.click[0]();
        assert.equal(question, '确定要使用「可变人格」的这个历史版本吗？');
        assert.equal(requests, 0);
        """
    )


def test_persona_save_requires_changes_and_confirmation() -> None:
    run_page_script(
        r"""
        const requests = [];
        api = async (...request) => { requests.push(request); return {ok:true}; };
        loadPersona = async () => {};
        const body = {};
        $('page-persona').querySelector = () => body;
        const card = personaLayerCard('mutable', '可变人格', '原文', []);
        const walk = node => [node, ...(node.children || []).flatMap(walk)];
        const save = walk(card).find(node => node.textContent === '保存可变人格');
        const area = $('ps-mutable');
        const edit = value => { area.value = value; area.listeners.input[0](); };
        const dialog = $('confirm-dialog');
        const click = save.listeners.click[0];

        assert.equal(save.disabled, true);
        edit('草稿');
        assert.equal(save.disabled, false);
        edit('原文');
        assert.equal(save.disabled, true);
        edit('草稿');

        const cancelled = click();
        assert.equal(dialog.open, true);
        dialog.returnValue = 'no';
        dialog.onclose();
        await cancelled;
        assert.equal(area.value, '草稿');
        assert.equal(save.disabled, false);
        assert.deepEqual(requests, []);

        const confirmed = click();
        await click();
        assert.deepEqual(requests, []);
        dialog.returnValue = 'yes';
        dialog.onclose();
        await confirmed;
        assert.deepEqual(requests, [['/api/settings', 'PUT', {text:{mutable:'草稿'}}]]);
        """
    )
