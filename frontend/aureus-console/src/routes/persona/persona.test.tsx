import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { baselineFields, baselineWrite, editBaseline, editField, finishReceipt, revokeOwner, type PersonaSettings } from './persona-data'
import { BaselineEditor, LayerEditor, LockEditor } from './persona-editors'

const settings: PersonaSettings = {
  layers: { facts: { facts: { name: '合成名字', alias_names: ['甲', '乙'], gender: '旧自由文本', birthday: '2020-01-02' },
    user: { name: '合成用户', accounts: [{ platform: '合成', id: '编号:1' }] } },
    mutable: '', behavior_style: '', expression_style: '', immutable: '合成底线' },
  locks: { mutable: false, behavior_style: true, expression_style: false },
  history: { mutable: [], behavior_style: [], expression_style: [] }, bot_pronoun: 'Ta',
}

describe('人设数据契约', () => {
  it('隐藏旧性别选择但不覆盖原值，账号按首个冒号拆分', () => {
    const original = baselineFields(settings)
    const fields = { ...original, aliases: ' 甲，乙 , 丙 ', name: ' 新名字 ', userName: ' 用户 ' }
    expect(original.gender).toBe('')
    const syntheticPassword = 'confirm fixture'
    expect(baselineWrite(fields, original, syntheticPassword)).toEqual({
      facts: { name: '新名字', alias_names: ['甲', '乙', '丙'], birthday: '2020-01-02' },
      user: { name: '用户', accounts: [{ platform: '合成', id: '编号:1' }] },
      text: { immutable: '合成底线' }, password: syntheticPassword,
    })
    expect(baselineWrite({ ...fields, gender: '女' }, original, 'pw').facts.gender).toBe('女')
  })

  it('独立验证与手动来源同列，旧关联待核实，本机通道不可撤销', () => {
    const noop = () => undefined
    const html = renderToStaticMarkup(<BaselineEditor fields={baselineFields(settings)} originalGender=""
      grants={[{ platform: 'qq', id: '1', source: 'profile' }, { platform: 'qq', id: '1', source: 'verified' },
        { platform: 'qq', id: '2', source: 'legacy' }, { platform: 'web', id: 'local', source: 'internal' }]}
      pronoun="Ta" password="" changed={false} onRevoke={noop} onChange={noop} onPassword={noop} onSave={noop} />)
    expect(html).toMatch(/qq:1<.*?>.*?手动填写<.*?>.*?私聊验证</)
    expect(html).toContain('旧关联待核实，当前无维护员权限')
    expect(html).toContain('移除旧关联 qq:2')
    expect(html).toMatch(/web:local<.*?>.*?本机通道</)
    expect(html).toContain('id="owner-accounts"')
    expect(html).toContain('href="/config?focus=qq.account_id"')
    expect(html).not.toContain('手动添加并确认保存')
    expect(html).not.toContain('撤销全部授权 web:local')
  })

  it('完整撤销必须输入密码，只提交指定账号并保留其他账号与原列表', () => {
    const first = { platform: 'qq', id: '1' }
    const second = { platform: 'qq', id: '2' }
    const user = { name: '测试', accounts: [first, second] }
    expect(() => revokeOwner(user, second, '')).toThrow('当前密码')
    expect(revokeOwner(user, second, 'test')).toEqual({
      password: 'test', user: { name: '测试', accounts: [first] }, expected_accounts: [first, second], revoke_accounts: [second],
    })
  })

  it('账号草稿保留开始编辑时的列表，避免其他页面撤销后被覆盖', () => {
    const original = baselineFields(settings)
    const initial = settings.layers.facts.user.accounts
    const draft = editBaseline({}, 'accounts', 'qq:2', original, initial)
    const refreshed = { ...original, accounts: '' }
    const next = editBaseline(draft, 'name', '新名称', refreshed, [])
    expect(next.accountBase).toEqual(initial)
    const reset = editBaseline(next, 'accounts', '', refreshed, [])
    expect(reset.accountBase).toBeUndefined()
    expect(reset.baseline).toEqual({ name: '新名称' })
  })

  it('拒绝空平台、空账号及缺密码', () => {
    const original = baselineFields(settings)
    for (const accounts of [':id', 'platform:', 'platform:   ', 'only-platform']) {
      expect(() => baselineWrite({ ...original, accounts }, original, 'pw')).toThrow('账号要写成')
    }
    expect(() => baselineWrite(original, original, '')).toThrow('当前密码')
  })

  it('回执只清写入涉及的草稿，恢复单锁不清其他锁', () => {
    const drafts = { text: { mutable: '甲', behavior_style: '乙' }, locks: { mutable: true, behavior_style: false }, baseline: { name: '丙' } }
    expect(finishReceipt({ ...drafts, receipt: { target: { section: 'text', layer: 'mutable' }, message: '' } }))
      .toEqual({ ...drafts, text: { behavior_style: '乙' } })
    expect(finishReceipt({ ...drafts, receipt: { target: { section: 'locks', layer: 'mutable' }, message: '' } }))
      .toEqual({ ...drafts, locks: { behavior_style: false } })
    expect(editField(drafts.locks, 'mutable', false, settings.locks)).toEqual({ behavior_style: false })
  })

  it('锁定卡保留三个可访问的原生复选框和对应开关轨道', () => {
    const noop = () => undefined
    const html = renderToStaticMarkup(<LockEditor values={settings.locks}
      onChange={noop} onRestore={noop} onRetry={noop} onDiscard={noop} onUndo={noop} />)
    expect(html.match(/<input[^>]+type="checkbox"/g)).toHaveLength(3)
    expect(html).toContain('aria-label="锁定可变人格"')
    expect(html).toContain('aria-label="锁定行为风格"')
    expect(html).toContain('aria-label="锁定表达风格"')
    expect(html.match(/class="ui-switch"/g)).toHaveLength(3)
    expect(html.match(/class="ui-switch-track" aria-hidden="true"/g)).toHaveLength(3)
    expect(html.match(/checked=""/g)).toHaveLength(1)
    expect(html).toContain('锁定行为风格')
    expect(html).toContain('恢复默认')
    expect(html).not.toContain('锁定只阻止')
  })

  it('历史折叠保留完整正文、不把相同预览当同一版本，空版仍有回退入口', () => {
    const prefix = '共同'.repeat(30)
    const history = [`${prefix}\n\n末尾甲`, `${prefix}\n\n末尾乙`, ''].map((content, index) => ({
      id: index + 1, content, source: '合成来源', time: '2026-01-01T00:00:00Z',
    }))
    const noop = () => undefined
    const html = renderToStaticMarkup(<LayerEditor layer="mutable" value="当前" changed={false} history={history}
      onChange={noop} onSave={noop} onRollback={noop} />)
    expect(html).toContain('最近的版本')
    expect(html.match(/<details class="ui-disclosure"/g)).toHaveLength(2)
    expect(html.split(`>${prefix}...</summary>`)).toHaveLength(3)
    expect(html).toContain('\n\n末尾甲')
    expect(html).toContain('\n\n末尾乙')
    expect(html.match(/aria-label="用这个版本"/g)).toHaveLength(3)
    expect(html).toContain('（空）')
  })

  it('在各层人设编辑区提示用户用第一人称填写自设并关联无障碍说明', () => {
    const noop = () => undefined
    const layerHtml = renderToStaticMarkup(<LayerEditor layer="mutable" value="" changed={false} history={[]}
      onChange={noop} onSave={noop} onRollback={noop} />)
    expect(layerHtml).not.toMatch(/最近的版本|暂无历史版本|用这个版本/)
    expect(layerHtml).toContain('id="persona-mutable-hint"')
    expect(layerHtml).toContain('aria-describedby="persona-mutable-hint"')
    expect(layerHtml.match(/用第一人称“我”填写/g)).toHaveLength(1)

    const baselineHtml = renderToStaticMarkup(<BaselineEditor fields={baselineFields(settings)} originalGender=""
      pronoun="Ta" password="" changed={false} onChange={noop} onPassword={noop} onSave={noop} />)
    expect(baselineHtml).toContain('id="persona-immutable-description"')
    expect(baselineHtml).toContain('aria-describedby="persona-immutable-description"')
    expect(baselineHtml.match(/用第一人称“我”填写性格、经历、价值观与底线/g)).toHaveLength(1)
  })
})
