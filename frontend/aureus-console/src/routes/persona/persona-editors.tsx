import { Button, Grid, Inline, Input, Select, Textarea, Switch } from '../../ui'
import { useEffect } from 'react'
import type { FormEvent } from 'react'

import { genders, growthKeys, growthLayers, type Account, type OwnerGrant, type BaselineFields, type GrowthLayer, type PersonaVersion } from './persona-data'

function versionTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.getMonth() + 1}月${date.getDate()}日 ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

export function LayerEditor({ layer, value, changed, history, onChange, onSave, onRollback }: {
  layer: GrowthLayer; value: string; changed: boolean; history: PersonaVersion[]
  onChange: (text: string) => void; onSave: () => void; onRollback: (version: PersonaVersion) => void
}) {
  const label = growthLayers[layer]
  return <section className="ui-card persona-layer">
    <div className="persona-layer-heading">
      <h2><label htmlFor={`persona-${layer}`}>{label}</label></h2>
      <span id={`persona-${layer}-hint`} className="persona-field-hint">请用第一人称（“我”）填写，系统会将其作为它的自设</span>
    </div>
    <Textarea id={`persona-${layer}`} rows={5} aria-describedby={`persona-${layer}-hint`}
      placeholder={`请用第一人称（“我”）填写${label}…`}
      value={value} onChange={event => onChange(event.target.value)} />
    <div className="persona-actions"><Button type="button" variant="primary" className="persona-save" disabled={!changed} onClick={onSave}>保存{label}</Button></div>
    <h3 className="persona-history-heading">最近的版本</h3>
    {!history.length && <p className="console-page-muted">还没有历史版本。</p>}
    {history.map(version => <div className="persona-version version-row" key={version.id}>
      <span className="tag">{version.source}</span><span className="muted"><time dateTime={version.time}>{versionTime(version.time)}</time></span>
      {version.content ? <details className="version-reading"><summary>读全文：{version.content.replace(/\s+/g, ' ').slice(0, 60)}</summary>
        <p>{version.content}</p></details> : <span className="muted">（空）</span>}
      <Button type="button" size="sm" className="persona-version-restore" onClick={() => onRollback(version)}>用这个版本</Button>
    </div>)}
  </section>
}

export function LockEditor({ values, drafts, onChange, onRestore, onRetry, onDiscard, undo, onUndo }: {
  values: Record<GrowthLayer, boolean>; drafts?: Partial<Record<GrowthLayer, boolean>>
  onChange: (layer: GrowthLayer, checked: boolean) => void; onRestore: (layer: GrowthLayer) => void
  onRetry: (layer: GrowthLayer) => void; onDiscard: (layer: GrowthLayer) => void; undo?: { layer: GrowthLayer; before: boolean }
  onUndo: (layer: GrowthLayer, before: boolean) => void
}) {
  return <section className="console-page-card persona-lock-card">
    <h2>锁定</h2>
    <p>修改自动保存。锁定只阻止自主成长修改这一层，你仍能手动编辑和回退。恢复默认会解除该层锁定。</p>
    {growthKeys.map(layer => <div className="persona-lock-row" key={layer}>
      <span className="persona-lock-label">锁定{growthLayers[layer]}</span>
      <Inline className="persona-lock-controls">
        <Switch aria-label={`锁定${growthLayers[layer]}`} checked={values[layer]} onChange={event => onChange(layer, event.target.checked)} />
        <Button type="button" size="sm" aria-label={`锁定${growthLayers[layer]}：恢复默认`} onClick={() => onRestore(layer)}>恢复默认</Button>
        {drafts?.[layer] !== undefined ? <>
          <span>等待保存</span>
          <Button type="button" size="sm" onClick={() => onRetry(layer)}>重试保存</Button>
          <Button type="button" size="sm" onClick={() => onDiscard(layer)}>放弃修改</Button>
        </> : undo?.layer === layer && <Button type="button" size="sm" onClick={() => onUndo(layer, undo.before)}>撤销锁定修改</Button>}
      </Inline>
    </div>)}
  </section>
}

const grantLabels = { internal: '本机通道', profile: '手动填写', verified: '私聊验证', legacy: '旧关联待核实，当前无主人权限' }

function OwnerAccounts({ grants, changed, onRevoke }: {
  grants: OwnerGrant[]; changed: boolean; onRevoke: (account: Account) => void
}) {
  useEffect(() => {
    if (window.location.hash === '#owner-accounts') document.getElementById('persona-accounts')?.focus()
  }, [])
  const accounts = new Map<string, Account & { sources: OwnerGrant['source'][] }>()
  for (const { platform, id, source } of grants) {
    const key = JSON.stringify([platform, id])
    const row = accounts.get(key)
    if (row) row.sources.push(source)
    else accounts.set(key, { platform, id, sources: [source] })
  }
  return <div className="persona-owner-grants">
    <strong>当前主人授权</strong>
    <p>手动列表删掉账号后，独立的私聊验证仍然有效。要撤销该账号的全部授权，请先在下方输入当前密码。</p>
    {changed && <p>请先保存或还原设定草稿，再单独撤销授权。</p>}
    {grants.some(grant => grant.source === 'legacy') && <p>旧关联缺少验证记录。请到设置页重新验证本人的 QQ，或将自己的账号加入手动列表。已建档的联系人不能手动转移。</p>}
    {Array.from(accounts, ([key, { platform, id, sources }]) => {
      const label = sources.includes('legacy') ? '移除旧关联' : '撤销全部授权'
      return <Inline key={key} justify="between">
        <span>{platform}:{id} · {sources.map(source => grantLabels[source]).join('、')}</span>
        {!sources.includes('internal') && <Button type="button" size="sm" variant="danger" disabled={changed}
          aria-label={label + ' ' + platform + ':' + id} onClick={() => onRevoke({ platform, id })}>{label}</Button>}
      </Inline>
    })}
  </div>
}

export function BaselineEditor({ grants, onRevoke, fields, originalGender, pronoun, password, changed, onChange, onPassword, onSave }: {
  grants?: OwnerGrant[]; onRevoke?: (account: Account) => void
  fields: BaselineFields; originalGender: BaselineFields['gender']; pronoun: string; password: string; changed: boolean
  onChange: <Key extends keyof BaselineFields>(key: Key, value: BaselineFields[Key]) => void
  onPassword: (password: string) => void; onSave: (event: FormEvent<HTMLFormElement>) => void
}) {
  return <section className="console-page-card persona-baseline-card" aria-labelledby="persona-baseline-heading">
    <div className="console-page-card-heading"><h2 id="persona-baseline-heading">设定</h2><span>需要密码</span></div>
    <form className="persona-baseline" onSubmit={onSave}>
      <Grid className="persona-facts">
        <label>名字<Input value={fields.name} onChange={event => onChange('name', event.target.value)} /></label>
        <label>昵称<Input value={fields.aliases} onChange={event => onChange('aliases', event.target.value)} /></label>
        <label>性别<Select value={fields.gender} onChange={event => onChange('gender', event.target.value as BaselineFields['gender'])}>
          {originalGender === '' && <option value="">旧设定（保持不变）</option>}
          {genders.map(gender => <option key={gender}>{gender}</option>)}
        </Select></label>
        <label>生日<Input placeholder="YYYY-MM-DD" value={fields.birthday} onChange={event => onChange('birthday', event.target.value)} /></label>
        <label>{pronoun}怎么称呼你<Input autoComplete="off" value={fields.userName} onChange={event => onChange('userName', event.target.value)} /></label>
      </Grid>
      <div className="persona-account-field" id="owner-accounts">
        <p>手动添加并确认保存会立即授予主人权限。也可到<a href="/config?focus=qq.account_id">QQ 设置进行私聊验证</a>。</p>
        <div className="persona-field-label"><label htmlFor="persona-accounts">你的账号</label>
          <span id="persona-accounts-hint" className="persona-field-hint">手动列表，每行一个，格式为 平台:账号（如 qq:10000）</span></div>
        <Textarea id="persona-accounts" rows={3} aria-describedby="persona-accounts-hint" value={fields.accounts}
          onChange={event => onChange('accounts', event.target.value)} />
      </div>
      {grants && onRevoke && <OwnerAccounts grants={grants} changed={changed} onRevoke={onRevoke} />}
      <div className="persona-immutable-field">
        <div className="persona-field-label">
          <label htmlFor="persona-immutable">不变人格</label>
          <span id="persona-immutable-hint" className="persona-field-hint">请用第一人称（“我”）填写，系统会将其作为它的自设</span>
        </div>
        <Textarea id="persona-immutable" rows={8} aria-describedby="persona-immutable-hint"
          placeholder="请用第一人称（“我”）填写性格、经历、价值观与底线…"
          value={fields.immutable} onChange={event => onChange('immutable', event.target.value)} />
      </div>
      <Inline className="persona-actions" justify="end" align="end"><Input type="password" aria-label="当前密码" placeholder="当前密码" autoComplete="current-password" value={password}
        onChange={event => onPassword(event.target.value)} />
      <Button type="submit" variant="primary" className="persona-save" disabled={!changed}>保存设定</Button></Inline>
    </form>
  </section>
}
