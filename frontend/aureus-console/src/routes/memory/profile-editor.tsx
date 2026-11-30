import { useEffect, useRef, useState, type ReactNode } from 'react'

import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { runActiveRequest } from '../../lib/wait'
import {
  changeMaintenance, draftProfileEdit, previewMaintenance, profileTime, profileTitle, readAliases,
  readableProfile, readMaintenance, writeAliases, type MaintenanceDetails, type ProfileEntry, type ProfilePreview,
} from './profile-data'

type Mode = 'details' | 'aliases' | 'maintenance'
type Profile = Extract<ProfileEntry, { entry_type: 'profile' }>
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (value: Value) => void,
  write?: boolean) => void

export function ProfileFields({ fields }: { fields: [string, unknown][] }) {
  return <dl className="console-profile-fields">{fields.map(([name, value]) => <div key={name}>
    <dt>{name}</dt><dd>{readableProfile(value)}</dd>
  </div>)}</dl>
}

function ProfileDetails({ item, choose }: { item: ProfileEntry; choose: (mode: Mode) => void }) {
  if (item.entry_type === 'person') return <>
    <ProfileFields fields={[
      ['人物 ID', item.person_id], ['称呼', profileTitle(item)], ['首次记录时间', profileTime(item.first_seen)],
      ['身份设定', profileTitle(item)], ['关系设定', null], ['稳定了解', null], ['相处偏好', null],
      ['近期互动', null], ['不确定信息', null],
    ]} />
    <p>此人物还没有可用画像。人物在聊天中出现并被整理后会显示在这里。</p>
  </>
  const record = item.record
  const original = record.original ?? {}
  const card = record.group_cardname ?? original.group_cardname
  const name = profileTitle(item)
  const nickname = record.nickname ?? original.user_nickname ?? original.nickname
  const account = record.account?.join(':') ?? (original.platform && original.user_id ? `${original.platform}:${original.user_id}` : null)
  const identity = [['称呼', name], ['昵称', nickname], ['群名片', card], ['账号', account]]
    .filter(([, value]) => value != null && value !== '').map(([label, value]) => `${label}：${readableProfile(value)}`)
  return <>
    <ProfileFields fields={[
      ['人物 ID', item.person_id], ['称呼', name], ['别名', record.aliases?.join('、')],
      ['版本', record.profile_version == null ? null : `v${record.profile_version}`],
      ['过期时间', profileTime(record.expires_at)], ['更新时间', profileTime(record.occurred_at)],
      ['来源', `${record.instance} · ${record.kind}`], ['关联状态', item.pending_reason],
      ['画像正文', record.summary || record.impression], ['身份设定', identity],
      ['关系设定', record.relationship_state ?? original.relationship_state ?? original.relationship],
      ['稳定了解', record.memory_points ?? original.memory_points ?? original.stable_knowledge ?? original.stable_understanding],
      ['相处偏好', record.impression ?? original.impression ?? original.preferences ?? original.preference],
      ['近期互动', original.recent_interactions ?? original.recent_interaction ?? original.recent_events],
      ['不确定信息', original.uncertain ?? original.uncertainties ?? original.uncertain_information ?? item.pending_reason],
      ['关联证据', record.evidence],
    ]} />
    {item.can_edit_aliases && <div className="console-profile-actions">
      <button type="button" onClick={() => choose('maintenance')}>检修画像</button>
      <button type="button" onClick={() => choose('aliases')}>维护别名</button>
    </div>}
  </>
}

function AliasEditor({ item, run, busy, changed, notify }: EditorProps) {
  const [details, setDetails] = useState<Awaited<ReturnType<typeof readAliases>>>()
  const [draft, setDraft] = useState('')
  function display(next: Awaited<ReturnType<typeof readAliases>>) {
    setDetails(next)
    setDraft(next.effective_aliases.join('\n'))
  }
  useEffect(() => run(signal => readAliases(item.id, signal), display), [item, run])
  if (!details) return null
  const write = (aliases: string[] | null) => run(signal => writeAliases(item.id, aliases, signal), next => {
    display(next)
    notify(aliases === null ? '已撤销本机别名' : '已保存别名')
    changed()
  }, true)
  return <form className="console-profile-form" onSubmit={event => {
    event.preventDefault()
    write(draft.split('\n'))
  }}>
    <ProfileFields fields={[
      ['画像来源', `${item.record.instance} · ${item.record.kind}`],
      ['原有别名', details.original_aliases.join('、') || '无'],
      ['当前别名', details.effective_aliases.join('、') || '无'],
      ['本机维护', details.local_aliases === null ? '未覆盖' : '已覆盖'],
    ]} />
    <label>人工别名（每行一个）<textarea required rows={4} value={draft} disabled={busy}
      onChange={event => setDraft(event.currentTarget.value)} /></label>
    <p>保存会替换当前别名。撤销只移除本机覆盖，原画像和证据均保留。</p>
    <div className="console-profile-actions">
      <button className="console-primary" disabled={busy}>保存别名</button>
      <button type="button" disabled={busy || details.local_aliases === null} onClick={() => write(null)}>撤销本机别名</button>
    </div>
  </form>
}

interface EditorProps { item: Profile; run: Run; busy: boolean; changed: () => void; notify: (text: string) => void }

function MaintenanceEditor({ item, run, busy, changed, notify }: EditorProps) {
  const [details, setDetails] = useState<MaintenanceDetails>()
  const [summary, setSummary] = useState('')
  const [aliases, setAliases] = useState('')
  const [evidence, setEvidence] = useState<number[]>([])
  const [preview, setPreview] = useState<ProfilePreview>()
  function display(next: MaintenanceDetails) {
    setDetails(next)
    setSummary(next.effective.summary ?? '')
    setAliases(next.effective.aliases.join('\n'))
    setEvidence(next.effective.evidence)
    setPreview(undefined)
  }
  useEffect(() => run(signal => readMaintenance(item.record, signal), display), [item, run])
  function operate(plan: string, operation: 'apply' | 'undo') {
    run(signal => changeMaintenance(plan, operation, signal), () => {
      setDetails(undefined)
      setPreview(undefined)
      notify(operation === 'apply' ? '画像检修已应用' : '画像检修已撤销')
      changed()
      run(signal => readMaintenance(item.record, signal), display)
    }, true)
  }
  if (!details) return null
  if (preview) {
    function snapshot(title: string, value: ProfilePreview['before']) {
      return <section><h3>{title}</h3><ProfileFields fields={[
        ['画像正文', value.summary], ['人工别名', value.aliases], ['引用证据', value.evidence.map(index => preview?.choices[index])],
      ]} /></section>
    }
    return <>
      <div className="console-profile-preview">{snapshot('旧画像', preview.before)}{snapshot('新画像', preview.after)}</div>
      <div className="console-profile-actions">
        <button disabled={busy} type="button" onClick={() => setPreview(undefined)}>返回草稿</button>
        <button disabled={busy} className="console-primary" type="button" onClick={() => operate(preview.plan_id, 'apply')}>确认应用</button>
      </div>
    </>
  }
  return <>
    <form className="console-profile-form" onSubmit={event => {
      event.preventDefault()
      const edit = draftProfileEdit(details, summary, aliases, evidence)
      run(signal => previewMaintenance(item.record, edit, signal), setPreview)
    }}>
      <ProfileFields fields={[[ '画像来源', `${item.record.instance} · ${item.record.kind}` ]]} />
      <label>画像正文（留空使用来源值）<textarea rows={6} maxLength={20000} value={summary} disabled={busy}
        onChange={event => setSummary(event.currentTarget.value)} /></label>
      <label>人工别名（每行一个，留空使用来源值）<textarea rows={4} maxLength={13000} value={aliases} disabled={busy}
        onChange={event => setAliases(event.currentTarget.value)} /></label>
      <fieldset><legend>引用已有证据</legend>{details.choices.map((choice, index) => <label key={index}>
        <input type="checkbox" checked={evidence.includes(index)} disabled={busy} onChange={event => {
          const checked = event.currentTarget.checked
          setEvidence(current => checked ? [...current, index].sort((left, right) => left - right)
            : current.filter(value => value !== index))
        }} />{readableProfile(choice)}
      </label>)}</fieldset>
      <button className="console-primary" disabled={busy}>生成预览</button>
    </form>
    <h3>纠错历史</h3>
    {!details.history.length && <p>暂无纠错记录。</p>}
    {details.history.map(operation => <div key={operation.id} className="console-profile-actions">
      <span>执行日期：{profileTime(operation.applied_at)}</span>
      {operation.undone_at && <span>撤销日期：{profileTime(operation.undone_at)}</span>}
      {operation.can_undo && <button type="button" disabled={busy} onClick={() => operate(operation.id, 'undo')}>撤销此操作</button>}
    </div>)}
  </>
}

export function ProfileEditor({ item, close, changed }: { item: ProfileEntry; close: () => void; changed: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useRef<AbortController | null>(null)
  const [mode, setMode] = useState<Mode>('details')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [unavailable, setUnavailable] = useState(false)
  const [message, setMessage] = useState('')
  const [run] = useState<Run>(() => <Value,>(operation: (signal: AbortSignal) => Promise<Value>,
    apply: (value: Value) => void, write = false) => {
    if (request.current) return
    const session = getAuth()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    const isCurrent = () => !controller.signal.aborted && getAuth() === session
    const execute = () => operation(controller.signal)
    void runActiveRequest(execute, write ? 'save' : 'read').then(value => {
      if (!isCurrent()) return
      request.current = null
      setBusy(false)
      apply(value)
    }).catch((failure: unknown) => {
      if (!isCurrent()) return
      request.current = null
      setBusy(false)
      const denied = failure instanceof ApiError && [401, 403, 404].includes(failure.status)
      if (denied) {
        setUnavailable(true)
        setMessage('')
        changed()
      }
      setError(failure instanceof Error ? failure.message : String(failure))
    })
  })
  useEffect(() => {
    dialog.current?.showModal()
    return () => { request.current?.abort(); request.current = null }
  }, [])
  function choose(next: Mode) {
    setMode(next)
    setError('')
    setMessage('')
  }
  let content: ReactNode
  if (!unavailable) {
    const props = { run, busy, changed, notify: setMessage }
    content = item.entry_type === 'profile' && mode === 'aliases' ? <AliasEditor item={item} {...props} />
      : item.entry_type === 'profile' && mode === 'maintenance' ? <MaintenanceEditor item={item} {...props} />
      : <ProfileDetails item={item} choose={choose} />
  }
  return <dialog className="console-profile-dialog" data-drawer={mode === 'details' || undefined}
    {...{ closedby: busy ? 'closerequest' : 'any' }} aria-labelledby="console-profile-editor-title"
    ref={dialog} onClose={close} onCancel={event => { if (busy) event.preventDefault() }}>
    <header className="console-profile-dialog-head"><h2 id="console-profile-editor-title">{unavailable ? '画像维护不可用' : mode === 'aliases' ? '维护人物别名'
      : mode === 'maintenance' ? '检修人物画像' : item.entry_type === 'person' ? '人物档案' : profileTitle(item)}</h2>
      <form method="dialog"><button aria-label="关闭编辑" disabled={busy}><svg aria-hidden="true" viewBox="0 0 16 16"><path d="M3 2h1v1h1v1h1v1h1v1h2V5h1V4h1V3h1V2h2v2h-1v1h-1v1h-1v1h-1v2h1v1h1v1h1v1h1v2h-2v-1h-1v-1h-1v-1H9v-1H7v1H6v1H5v1H4v1H2v-2h1v-1h1v-1h1V9h1V7H5V6H4V5H3V4H2V2z" /></svg></button></form>
    </header>
    <div className="console-profile-dialog-body" key={mode}>
    {busy && <p role="status">正在处理…</p>}
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {content}
    <div className="console-profile-actions">
      {!unavailable && mode !== 'details' && <button type="button" disabled={busy} onClick={() => choose('details')}>返回画像</button>}
      <form method="dialog"><button disabled={busy}>关闭</button></form>
    </div>
    </div>
  </dialog>
}
