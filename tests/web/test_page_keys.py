"""运行真实页面脚本：独立密钥页、原文清理与按名称选择。"""

from tests.web.test_page_script import run_page_script

EDITOR_LOOKUP = """
const descendants = node => node.children.flatMap(child => [child, ...descendants(child)]);
const findControl = (root, label) => {
  const matches = descendants(root).filter(node => node.getAttribute('aria-label') === label);
  assert.equal(matches.length, 1, label);
  return matches[0];
};
"""

KEY_EDITOR_CONTROLS = (
    EDITOR_LOOKUP
    + """
const body = openKeyEditor(null);
const control = label => findControl(body, label);
"""
)

PROVIDER_EDITOR = (
    EDITOR_LOOKUP
    + """
const parent = $('model-editor-body');
const control = label => findControl(parent, label);
const validate = root => {
  for (const node of descendants(root).filter(node => ['INPUT','SELECT'].includes(node.tagName))) {
    node.reportValidity = () => node.getAttribute('required') === null || node.value !== '';
  }
};
const addKey = () => descendants(parent).find(node => node.tagName === 'BUTTON' &&
  node.textContent === '新增 API 密钥').click();
"""
)


def test_key_cards_render_metadata_as_text_and_have_no_reveal_action() -> None:
    run_page_script(
        r"""
        const name = '<img src=x onerror=alert(1)>';
        const entry = {id:'a'.repeat(32), name, kind:'password'};
        api = async () => ({ok:true, data:{vault:'ok', entries:[entry]}});
        await loadKeysPage();
        const walk = node => [node, ...(node.children || []).flatMap(walk)];
        const nodes = walk($('ky-list'));
        assert.equal(nodes.some(node => node.tagName === 'IMG'), false);
        assert.equal(nodes.some(node => node.textContent === name), true);
        const buttons = nodes.filter(node => node.tagName === 'BUTTON');
        assert.deepEqual(buttons.map(node => node.attributes['aria-label']),
          ['改名', '修改密钥值', '删除']);
        assert.ok(buttons.every(node => node.innerHTML.includes('aria-hidden="true"')));
        assert.equal(PAGES.keys.load, loadKeysPage);
        """
    )


def test_create_clears_secret_inputs_before_request_and_never_retains_response_values() -> None:
    run_page_script(
        KEY_EDITOR_CONTROLS
        + r"""
        const inputs = ['名称', '类型', '密钥原文', '当前密码'].map(control);
        const [name, kind, secret, password] = inputs;
        for (const input of inputs) input.reportValidity = () => input.value !== '';
        name.value = '我的接口'; kind.value = 'api_key';
        secret.value = 'fake-private-value'; password.value = 'fake-login';
        let requests = 0, submitted;
        api = async (path, method, data) => {
          if (method === 'POST') {
            submitted = data;
            requests++; assert.equal(path, '/api/keys');
            assert.equal(data.value, 'fake-private-value');
            assert.equal(data.password, 'fake-login');
            assert.equal(secret.value, ''); assert.equal(password.value, '');
            return {ok:true, data:{id:'b'.repeat(32)}};
          }
          return {ok:true, data:{vault:'ok', entries:[]}};
        };
        await $('editor-footer').children[0].listeners.click[0]();
        assert.equal(requests, 1);
        assert.equal(secret.value, ''); assert.equal(password.value, '');
        assert.equal(Object.hasOwn(submitted, 'value'), false);
        assert.equal(Object.hasOwn(submitted, 'password'), false);
        """
    )


def test_other_type_can_enter_multiline_values() -> None:
    run_page_script(
        KEY_EDITOR_CONTROLS
        + r"""
        const kind = control('类型');
        const checkMasked = () => {
          const value = control('密钥原文');
          assert.equal(value.tagName, 'INPUT');
          assert.equal(value.getAttribute('type'), 'text');
          assert.equal(value.classList.contains('secret-input'), true);
          assert.equal(value.getAttribute('data-secret'), '');
        };
        checkMasked();
        kind.value = 'other';
        kind.listeners.change[0]();
        const value = control('密钥原文');
        assert.equal(value.tagName, 'TEXTAREA');
        value.value = 'fake-line-one\n fake-line-two ';
        assert.equal(value.value.endsWith(' '), true);
        assert.equal(value.value.includes(String.fromCharCode(10)), true);
        kind.value = 'password';
        kind.listeners.change[0]();
        checkMasked();
        assert.equal(value.value, '');
        assert.equal(control('密钥原文').value, 'fake-line-one\n fake-line-two ');
        """
    )


def test_provider_select_lists_only_api_keys_and_preserves_missing_reference() -> None:
    run_page_script(
        PROVIDER_EDITOR
        + r"""
        mdl.cfg = {providers:[],models:[],organs:{}}; mdl.choices = {};
        mdl.entries = [{id:'a'.repeat(32),name:'我的 API',kind:'api_key'},
          {id:'b'.repeat(32),name:'网站密码',kind:'password'}];
        openProviderEditor({name:'p',protocol:'openai',api_key_ref:'c'.repeat(32),
          api_key_env:null,timeout_seconds:60,max_retry:2});
        assert.equal($('model-editor-dialog').open, true);
        const select = control('密钥来源');
        assert.equal(select.value, 'vault:' + 'c'.repeat(32));
        const options = select.children;
        assert.equal(options.some(node => node.textContent === '我的 API'), true);
        assert.equal(options.some(node => node.textContent === '网站密码'), false);
        assert.equal(options.some(node => node.textContent === '引用的 API key 已删除'), true);
        """
    )


def test_provider_key_creation_retries_and_selects_key_in_the_same_draft() -> None:
    run_page_script(
        PROVIDER_EDITOR
        + r"""
        mdl.cfg = {providers:[],models:[],organs:{}};
        mdl.defaults = {providers:{timeout_seconds:60,max_retry:2}};
        const existing = {id:'a'.repeat(32),name:'原密钥',kind:'api_key'};
        const created = {id:'b'.repeat(32),name:'新增密钥',kind:'api_key'};
        mdl.entries = [existing];
        openProviderEditor(null);
        const source = control('密钥来源');
        const name = control('厂商名称');
        assert.deepEqual(Array.from(source.children, node => node.textContent),
          ['不使用密钥','原密钥']);
        assert.ok(!descendants(parent).some(
          node => node.getAttribute('aria-label') === '环境变量名'));
        name.value = '供应商草稿';
        source.value = 'vault:' + existing.id;
        addKey();
        assert.equal($('model-editor-dialog').open, true);
        assert.equal($('provider-key-dialog').open, true);
        const footer = $('provider-key-footer');
        footer.children[1].listeners.click[0]();
        assert.equal($('model-editor-dialog').open, true);
        assert.equal($('provider-key-dialog').open, false);
        assert.equal(source.value, 'vault:' + existing.id);

        addKey();
        const child = $('provider-key-body').children[0];
        const save = footer.children[0];
        validate(child);
        const secret = findControl(child, '密钥原文'), password = findControl(child, '当前密码');
        findControl(child, '名称').value = created.name;
        assert.equal(findControl(child, '类型').children.length, 1);
        const requests = [];
        api = async (path, method, data) => {
          assert.equal(path, '/api/keys');
          if (method === 'POST') {
            assert.equal(secret.value, ''); assert.equal(password.value, '');
            requests.push({...data});
            if (requests.length === 1) return {ok:false, status:403, data:{detail:'请重试'}};
            return {ok:true, data:{id:created.id}};
          }
          return {ok:true, data:{entries:[existing, created]}};
        };
        secret.value = 'synthetic-key'; password.value = 'wrong-password';
        await save.listeners.click[0]();
        assert.equal($('provider-key-dialog').open, true);
        assert.equal(save.disabled, false);
        assert.equal(secret.value, ''); assert.equal(password.value, '');
        assert.equal(source.value, 'vault:' + existing.id);
        secret.value = 'synthetic-key'; password.value = 'synthetic-password';
        await save.listeners.click[0]();
        assert.deepEqual(requests.map(({kind,password}) => [kind,password]),
          [['api_key','wrong-password'],['api_key','synthetic-password']]);
        assert.equal($('provider-key-dialog').open, false);
        assert.equal($('model-editor-dialog').open, true);
        assert.equal(source.value, 'vault:' + created.id);
        assert.equal(name.value, '供应商草稿');
        assert.equal(mdl.cfg.providers.length, 0);
        assert.deepEqual(Array.from(mdl.entries, entry => Object.keys(entry).sort()),
          [['id','kind','name'], ['id','kind','name']]);
        """
    )


def test_late_key_creation_does_not_select_a_key_after_the_parent_draft_changes() -> None:
    run_page_script(
        PROVIDER_EDITOR
        + r"""
        mdl.cfg = {providers:[], models:[], organs:{}};
        openProviderEditor(null);
        const oldSource = control('密钥来源');
        addKey();
        const child = $('provider-key-body');
        validate(child);
        findControl(child, '名称').value = '合成条目';
        findControl(child, '当前密码').value = 'synthetic-password';
        findControl(child, '密钥原文').value = 'synthetic-value';
        let finish;
        api = (path, method) => {
          assert.equal(path, '/api/keys');
          return method === 'POST' ? new Promise(resolve => { finish = resolve; })
            : Promise.resolve({ok:true, data:{entries:[]}});
        };
        const saving = $('provider-key-footer').children[0].listeners.click[0]();
        assert.equal(findControl(child, '密钥原文').value, '');
        assert.equal(findControl(child, '当前密码').value, '');
        openProviderEditor(null);
        const newSource = control('密钥来源');
        assert.notEqual(oldSource, newSource);
        control('厂商名称').value = '新草稿';
        finish({ok:true, data:{id:'c'.repeat(32)}});
        await saving;
        assert.equal(oldSource.value, ''); assert.equal(newSource.value, '');
        assert.equal(control('厂商名称').value, '新草稿');
        assert.equal(mdl.cfg.providers.length, 0);
        """
    )


def test_editing_other_provider_fields_keeps_its_existing_environment_reference() -> None:
    run_page_script(
        PROVIDER_EDITOR
        + r"""
        const provider = {name:'旧供应商',protocol:'openai',base_url:null,
          api_key_env:'AUREUS_KEY_FIXTURE',timeout_seconds:60,max_retry:2};
        mdl.cfg = {providers:[provider],models:[],organs:{}};
        mdl.entries = [];
        openProviderEditor(provider);
        const source = control('密钥来源');
        const timeout = control('超时（秒）');
        assert.deepEqual(Array.from(source.children, node => node.textContent),
          ['不使用密钥','环境变量 · AUREUS_KEY_FIXTURE']);
        const writes = [];
        api = async (path, method, data) => {
          if (path === '/api/models/catalog') return {ok:true, data:{}};
          assert.equal(path, '/api/models'); assert.equal(method, 'PUT');
          writes.push(data.config.providers[0]);
          return {ok:true, data:{}};
        };
        const save = () => $('model-editor-footer').children.find(
          button => button.textContent === '保存').listeners.click[0]();
        validate(parent);
        timeout.value = '75';
        assert.equal(writes.length, 0); assert.equal(provider.timeout_seconds, 60);
        await save();
        assert.equal(writes.length, 1);
        assert.equal(writes[0].api_key_env, 'AUREUS_KEY_FIXTURE');
        assert.equal(writes[0].timeout_seconds, 75);
        openProviderEditor(mdl.cfg.providers[0]);
        validate(parent);
        control('密钥来源').value = '';
        assert.equal(mdl.cfg.providers[0].api_key_env, 'AUREUS_KEY_FIXTURE');
        await save();
        assert.equal(writes.length, 2); assert.equal(writes[1].api_key_env, null);
        openProviderEditor(mdl.cfg.providers[0]);
        const reopened = control('密钥来源');
        assert.deepEqual(Array.from(reopened.children, node => node.textContent), ['不使用密钥']);
        """
    )
