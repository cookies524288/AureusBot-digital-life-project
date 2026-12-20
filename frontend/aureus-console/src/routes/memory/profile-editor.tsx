import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'

import { useQuery } from '@tanstack/react-query'
import { configOptions, configSection } from '../config/config-data'
import { Button, Field, Input, Textarea } from '../../ui'
import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { runActiveRequest } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import {
  changeMaintenance, draftProfileEdit, previewMaintenance, profileTime, profileTitle,
  readableProfile, readMaintenance, type MaintenanceDetails, type ProfileEntry, type ProfilePreview,
} from './profile-data'

type Mode = 'details' | 'maintenance'
type Profile = Extract<ProfileEntry, { entry_type: 'profile' }>
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (value: Value) => void,
  write?: boolean) => void

export function ProfileFields({ fields }: { fields: [string, unknown][] }) {
  return <dl className="console-profile-fields">{fields.map(([name, value]) => <div key={name}>
    <dt>{name}</dt><dd>{readableProfile(value)}</dd>
  </div>)}</dl>
}

function ProfileValue({ label, value }: { label: string; value: string }) {
  return <p><strong>{label}：</strong>{value}</p>
}

function sourceLabel(record: Profile['record']) {
  const instances: Record<string, string> = { aureus: 'Aureus', 'a-memorix-bundle': '记忆包' }
  const kinds: Record<string, string> = { person_profile_snapshots: '人物画像',
    person_profile_overrides: '画像正文覆盖', person_profile_alias_overrides: '画像别名覆盖' }
  return `${instances[record.instance] ?? record.instance} · ${kinds[record.kind] ?? record.kind}`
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
      ['来源', sourceLabel(record)], ['关联状态', item.pending_reason],
      ['画像正文', record.summary || record.impression], ['身份设定', identity],
      ['关系设定', record.relationship_state ?? original.relationship_state ?? original.relationship],
      ['稳定了解', record.memory_points ?? original.memory_points ?? original.stable_knowledge ?? original.stable_understanding],
      ['相处偏好', record.impression ?? original.impression ?? original.preferences ?? original.preference],
      ['近期互动', original.recent_interactions ?? original.recent_interaction ?? original.recent_events],
      ['不确定信息', original.uncertain ?? original.uncertainties ?? original.uncertain_information ?? item.pending_reason],
      ['关联证据', record.evidence],
    ]} />
    {item.can_edit_aliases && <div className="console-profile-actions">
      <Button type="button" onClick={() => choose('maintenance')}>检修画像</Button>
      <p>别名、正文与证据在此一起预览、应用和撤销。自动画像草稿请到人际页审核。</p>
    </div>}
  </>
}

function ReplyEligibility() {
  const query = useQuery(configOptions)
  const data = query.isError ? undefined : query.data
  if (!data) return <p>{query.isPending ? '读取回复设置…' : '暂时无法确认回复是否使用本地修订。'}</p>
  const people = configSection(data.config, 'people')
  const read = (name: string) => data.pending_runtime?.['people.' + name] ?? people[name]
  const history = read('history_in_reply_enabled')
  const aliases = read('profile_alias_maintenance_in_reply_enabled')
  const content = read('profile_content_maintenance_in_reply_enabled')
  if (history === false) return <p>回复参考人物资料已关闭。本地检修记录仍会保留。</p>
  if ([history, aliases, content].some(value => typeof value !== 'boolean')) return <p>暂时无法确认回复是否使用本地修订。</p>
  return <p>当前回复检索{aliases ? '可使用本地别名' : '不使用本地别名'}，{content ? '可参考本地正文和证据' : '不使用本地正文和证据'}。仍需符合对话人物与可见范围。</p>
}

interface EditorProps { item: Profile; run: Run; busy: boolean; changed: () => void; notify: (text: string) => void }

function PreviewSnapshot({ label, value, choices }: {
  label: string; value: ProfilePreview['before']; choices: ProfilePreview['choices']
}) {
  return <p><strong>{label}：</strong>{value.summary && `画像正文：${value.summary}\n`}
    {`别名：${value.aliases.join('、') || '无'}\n证据：`}{value.evidence.map((index, order) => <Fragment key={index}>
      {order > 0 && '、'}<span title={readableProfile(choices[index])}>{index}</span>
    </Fragment>)}</p>
}

function MaintenanceEditor({ item, run, busy, changed, notify, preview, setPreview }: EditorProps & {
  preview: ProfilePreview | undefined; setPreview: (next: ProfilePreview | undefined) => void
}) {
  const [details, setDetails] = useState<MaintenanceDetails>()
  const [summary, setSummary] = useState('')
  const [aliases, setAliases] = useState('')
  const [evidence, setEvidence] = useState<number[]>([])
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
    return <div className="console-profile-form console-profile-preview">
      <PreviewSnapshot label="旧画像" value={preview.before} choices={preview.choices} />
      <PreviewSnapshot label="新画像" value={preview.after} choices={preview.choices} />
      <p role="status">{busy && '正在处理…'}</p>
      <div className="console-profile-actions" role="group" aria-label="画像纠错计划">
        <Button disabled={busy} type="button" onClick={() => setPreview(undefined)}>返回草稿</Button>
        <Button disabled={busy} type="button" onClick={() => operate(preview.plan_id, 'apply')}>确认应用</Button>
      </div>
    </div>
  }
  return <form className="console-profile-form" onSubmit={event => {
      event.preventDefault()
      const edit = draftProfileEdit(details, summary, aliases, evidence)
      run(signal => previewMaintenance(item.record, edit, signal), setPreview)
    }}>
      <ReplyEligibility />
      <ProfileValue label="画像来源" value={sourceLabel(item.record)} />
      <Field label="画像正文（留空使用来源值）"><Textarea rows={6} maxLength={20000} value={summary} disabled={busy}
        onChange={event => setSummary(event.currentTarget.value)} /></Field>
      <Field label="人工别名（每行一个，留空使用来源值）"><Textarea rows={6} maxLength={13000} value={aliases} disabled={busy}
        onChange={event => setAliases(event.currentTarget.value)} /></Field>
      <fieldset><legend>引用已有证据</legend>{details.choices.map((choice, index) => <label key={index}>
        <Input type="checkbox" checked={evidence.includes(index)} disabled={busy} onChange={event => {
          const checked = event.currentTarget.checked
          setEvidence(current => checked ? [...current, index].sort((left, right) => left - right)
            : current.filter(value => value !== index))
        }} />{readableProfile(choice)}
      </label>)}</fieldset>
      <Button type="submit" variant="primary" disabled={busy}>生成预览</Button>
      <p role="status" />
      <h4>纠错历史</h4>
    {details.history.map(operation => <div key={operation.id} className="console-profile-actions">
      <ProfileValue label="执行日期" value={profileTime(operation.applied_at)} />
      {operation.undone_at && <ProfileValue label="撤销日期" value={profileTime(operation.undone_at)} />}
      {operation.can_undo && <Button type="button" disabled={busy} onClick={() => operate(operation.id, 'undo')}>撤销此操作</Button>}
    </div>)}
  </form>
}

export function ProfileEditor({ item, close, changed }: { item: ProfileEntry; close: () => void; changed: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const request = useRef<AbortController | null>(null)
  const [mode, setMode] = useState<Mode>('details')
  const [preview, setPreview] = useState<ProfilePreview>()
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
  function closeEditor() {
    if (!request.current) dialog.current?.close()
  }
  function choose(next: Mode) {
    closeButton.current?.focus()
    setMode(next)
    setError('')
    setMessage('')
  }
  let content: ReactNode
  if (!unavailable) {
    const props = { run, busy, changed, notify: setMessage }
    content = item.entry_type === 'profile' && mode === 'maintenance' ? <MaintenanceEditor item={item} {...props} preview={preview} setPreview={setPreview} />
      : <ProfileDetails item={item} choose={choose} />
  }
  return <dialog className="ui-dialog console-profile-dialog" data-drawer={mode === 'details' || undefined}
    {...{ closedby: busy ? 'closerequest' : 'any' }} aria-labelledby="console-profile-editor-title"
    ref={dialog} onClose={close} onCancel={event => { if (request.current) event.preventDefault() }}>
    <header className="ui-dialog-head console-profile-dialog-head"><h3 id="console-profile-editor-title">{unavailable ? '画像维护不可用'
      : preview ? '画像检修预览' : mode === 'maintenance' ? '检修人物画像' : item.entry_type === 'person' ? '人物档案' : profileTitle(item)}</h3>
      <Button ref={closeButton} iconOnly aria-label="关闭编辑" type="button" aria-disabled={busy || undefined} onClick={closeEditor}><ShellIcon name="close" /></Button>
    </header>
    <div className="ui-dialog-body console-profile-dialog-body" key={mode}>
    {busy && !preview && <p role="status">正在处理…</p>}
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {content}
    {mode === 'details' && <div className="console-profile-actions">
      <form method="dialog"><Button type="submit" disabled={busy}>关闭</Button></form>
    </div>}
    </div>
  </dialog>
}
