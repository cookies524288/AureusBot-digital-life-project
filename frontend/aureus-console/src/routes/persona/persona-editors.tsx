import type { FormEvent } from 'react'

import { genders, growthKeys, growthLayers, type BaselineFields, type GrowthLayer, type PersonaVersion } from './persona-data'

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
  return <section className="persona-layer">
    <div className="persona-layer-heading"><h2><label htmlFor={`persona-${layer}`}>{label}</label></h2></div>
    <textarea id={`persona-${layer}`} rows={5} value={value} onChange={event => onChange(event.target.value)} />
    <div className="persona-actions"><button type="button" className="persona-save" disabled={!changed} onClick={onSave}>保存{label}</button></div>
    <h3 className="persona-history-heading">最近的版本</h3>
    {!history.length && <p className="console-page-muted">还没有历史版本。</p>}
    {history.map(version => <div className="persona-version version-row" key={version.id}>
      <span className="tag">{version.source}</span><span className="muted"><time dateTime={version.time}>{versionTime(version.time)}</time></span>
      {version.content ? <details className="version-reading"><summary>读全文：{version.content.replace(/\s+/g, ' ').slice(0, 60)}</summary>
        <p>{version.content}</p></details> : <span className="muted">（空）</span>}
      <button type="button" className="btn small persona-version-restore" onClick={() => onRollback(version)}>用这个版本</button>
    </div>)}
  </section>
}

export function LockEditor({ values, changed, onChange, onRestore, onSave }: {
  values: Record<GrowthLayer, boolean>; changed: boolean
  onChange: (layer: GrowthLayer, checked: boolean) => void; onRestore: (layer: GrowthLayer) => void; onSave: () => void
}) {
  return <section className="console-page-card">
    <h2>锁定</h2>
    {growthKeys.map(layer => <div className="persona-lock-row" key={layer}>
      <label><input type="checkbox" checked={values[layer]} onChange={event => onChange(layer, event.target.checked)} /> 锁定{growthLayers[layer]}</label>
      <button type="button" aria-label={`锁定${growthLayers[layer]}：恢复默认`} onClick={() => onRestore(layer)}>恢复默认</button>
    </div>)}
    <div className="persona-actions"><button type="button" className="persona-save" disabled={!changed} onClick={onSave}>保存锁定</button></div>
  </section>
}

export function BaselineEditor({ fields, originalGender, pronoun, password, changed, onChange, onPassword, onSave }: {
  fields: BaselineFields; originalGender: BaselineFields['gender']; pronoun: string; password: string; changed: boolean
  onChange: <Key extends keyof BaselineFields>(key: Key, value: BaselineFields[Key]) => void
  onPassword: (password: string) => void; onSave: (event: FormEvent<HTMLFormElement>) => void
}) {
  return <section className="console-page-card" aria-labelledby="persona-baseline-heading">
    <div className="console-page-card-heading"><h2 id="persona-baseline-heading">设定</h2><span>需要密码</span></div>
    <form className="persona-baseline" onSubmit={onSave}>
      <div className="persona-facts">
        <label>名字<input value={fields.name} onChange={event => onChange('name', event.target.value)} /></label>
        <label>昵称<input value={fields.aliases} onChange={event => onChange('aliases', event.target.value)} /></label>
        <label>性别<select value={fields.gender} onChange={event => onChange('gender', event.target.value as BaselineFields['gender'])}>
          {originalGender === '' && <option value="">旧设定（保持不变）</option>}
          {genders.map(gender => <option key={gender}>{gender}</option>)}
        </select></label>
        <label>生日<input placeholder="YYYY-MM-DD" value={fields.birthday} onChange={event => onChange('birthday', event.target.value)} /></label>
        <label>{pronoun}怎么称呼你<input autoComplete="off" value={fields.userName} onChange={event => onChange('userName', event.target.value)} /></label>
      </div>
      <label>你的账号<textarea rows={3} aria-describedby="persona-accounts-hint" value={fields.accounts}
        onChange={event => onChange('accounts', event.target.value)} /></label>
      <p id="persona-accounts-hint" className="console-page-muted">每行一个，格式为 平台:账号（如 qq:10000）</p>
      <label className="persona-immutable-field">不变人格<textarea rows={8} value={fields.immutable} onChange={event => onChange('immutable', event.target.value)} /></label>
      <div className="persona-actions"><label>当前密码<input type="password" autoComplete="current-password" value={password}
        onChange={event => onPassword(event.target.value)} /></label>
      <button type="submit" className="persona-save" disabled={!changed}>保存设定</button></div>
    </form>
  </section>
}
