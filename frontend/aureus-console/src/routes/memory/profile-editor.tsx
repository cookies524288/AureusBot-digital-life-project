import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { configOptions, configSection } from '../config/config-data'
import { LoadingDots, CardHeading, Checkbox, Dialog, Drawer, Facts, Field, Form, DecisionButton, IconButton,
  Inline, ListRow, RecordList, Stack, Text, Textarea } from '../../ui'
import { CollectionNotice } from '../../ui/Collection'
import { FieldGroup } from '../../ui/Editing'
import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { runActiveRequest } from '../../lib/wait'
import {
  changeMaintenance, draftProfileEdit, previewMaintenance, profileTime, profileTitle,
  readableProfile, readMaintenance, type MaintenanceDetails, type ProfileEntry, type ProfilePreview,
} from './profile-data'

type Mode = 'details' | 'maintenance'
type Profile = Extract<ProfileEntry, { entry_type: 'profile' }>
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (value: Value) => void,
  phase?: 'read' | 'save' | 'reload') => void

export function ProfileFields({ fields }: { fields: [string, unknown][] }) {
  return <Facts items={fields.map(([label, value]) => ({ label, value: <Text preserve>{readableProfile(value)}</Text> }))} />
}

function sourceLabel(record: Profile['record']) {
  const instances: Record<string, string> = { aureus: 'Aureus', 'a-memorix-bundle': '记忆包' }
  const kinds: Record<string, string> = { person_profile_snapshots: '人物画像',
    person_profile_overrides: '画像正文覆盖', person_profile_alias_overrides: '画像别名覆盖' }
  return [instances[record.instance] ?? record.instance, kinds[record.kind] ?? record.kind]
}

function ProfileDetails({ item }: { item: ProfileEntry }) {
  if (item.entry_type === 'person') return <>
    <ProfileFields fields={[
      ['人物 ID', item.person_id], ['称呼', profileTitle(item)], ['首次记录时间', profileTime(item.first_seen)],
    ]} />
    <Text>暂无画像</Text>
  </>
  const record = item.record
  const original = record.original ?? {}
  const card = record.group_cardname ?? original.group_cardname
  const name = profileTitle(item)
  const nickname = record.nickname ?? original.user_nickname ?? original.nickname
  const account = record.account?.join(':') ?? (original.platform && original.user_id ? `${original.platform}:${original.user_id}` : null)
  const identity = [['昵称', nickname], ['群名片', card], ['账号', account]]
    .filter(([, value]) => value != null && value !== '').map(([label, value]) => `${label}：${readableProfile(value)}`)
  return <ProfileFields fields={[
    ['人物 ID', item.person_id], ['称呼', name], ['别名', record.aliases],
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
}

function ReplyEligibility() {
  const query = useQuery(configOptions)
  const data = query.isError ? undefined : query.data
  if (!data) return query.isPending ? <LoadingDots label="读取回复设置…" /> : <Text>暂时无法确认回复是否使用本地修订。</Text>
  const people = configSection(data.config, 'people')
  const read = (name: string) => data.pending_runtime?.['people.' + name] ?? people[name]
  const history = read('history_in_reply_enabled')
  const aliases = read('profile_alias_maintenance_in_reply_enabled')
  const content = read('profile_content_maintenance_in_reply_enabled')
  if (history === false) return <Text>回复参考人物资料已关闭。本地检修记录仍会保留。</Text>
  if (typeof history !== 'boolean' || typeof aliases !== 'boolean' || typeof content !== 'boolean') {
    return <Text>暂时无法确认回复是否使用本地修订。</Text>
  }
  return <Facts items={[
    { label: '回复使用本地别名', value: aliases },
    { label: '回复参考本地正文和证据', value: content },
  ]} />
}

interface EditorProps {
  item: Profile
  run: Run
  busy: boolean
  failed: boolean
  changed: () => void
  notify: (text: string) => void
}

function PreviewSnapshot({ label, value, choices }: {
  label: string; value: ProfilePreview['before']; choices: ProfilePreview['choices']
}) {
  return <Stack gap="xs" role="group" aria-label={label}>
    <CardHeading title={label} />
    <ProfileFields fields={[
      ['画像正文', value.summary], ['别名', value.aliases],
      ['证据', value.evidence.map(index => choices[index])],
    ]} />
  </Stack>
}

function MaintenanceEditor({ item, run, busy, failed, changed, notify, preview, setPreview }: EditorProps & {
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
  function reload() {
    run(signal => readMaintenance(item.record, signal), display, 'reload')
  }
  function operate(plan: string, operation: 'apply' | 'undo') {
    run(signal => changeMaintenance(plan, operation, signal), () => {
      setDetails(undefined)
      setPreview(undefined)
      notify(operation === 'apply' ? '画像检修已应用' : '画像检修已撤销')
      changed()
      reload()
    }, 'save')
  }
  if (!details) return failed && !busy ? <IconButton icon="refresh" label="重新读取" onClick={reload} />
    : <LoadingDots label="正在读取画像检修…" />
  if (preview) {
    return <Stack>
      <PreviewSnapshot label="旧画像" value={preview.before} choices={preview.choices} />
      <PreviewSnapshot label="新画像" value={preview.after} choices={preview.choices} />
      <Inline role="group" aria-label="画像纠错计划" justify="end" gap="xs">
        <DecisionButton choice="cancel" label="返回草稿" disabled={busy} onClick={() => setPreview(undefined)} />
        <DecisionButton choice="confirm" label="确认应用" disabled={busy} variant="primary" onClick={() => operate(preview.plan_id, 'apply')} />
      </Inline>
    </Stack>
  }
  return <Form label="检修画像" onSubmit={() => {
    const edit = draftProfileEdit(details, summary, aliases, evidence)
    run(signal => previewMaintenance(item.record, edit, signal), setPreview)
  }}>
    <ReplyEligibility />
    <ProfileFields fields={[['画像来源', sourceLabel(item.record)]]} />
    <Field label="画像正文" description="留空使用来源值"><Textarea rows={6} maxLength={20000} value={summary} disabled={busy}
      onChange={event => setSummary(event.currentTarget.value)} /></Field>
    <Field label="人工别名" description="每行一个，留空使用来源值"><Textarea rows={6} maxLength={13000} value={aliases} disabled={busy}
      onChange={event => setAliases(event.currentTarget.value)} /></Field>
    {!!details.choices.length && <FieldGroup label="引用已有证据" disabled={busy}>
      {details.choices.map((choice, index) => <Checkbox key={index} label={readableProfile(choice)}
        checked={evidence.includes(index)} onCheckedChange={checked => {
          setEvidence(current => checked ? [...current, index].sort((left, right) => left - right)
            : current.filter(value => value !== index))
        }} />)}
    </FieldGroup>}
    <Inline justify="end">
      <IconButton icon="eye" label="生成预览" type="submit" variant="primary" disabled={busy} />
    </Inline>
    {!!details.history.length && <>
      <CardHeading title="纠错历史" />
      <RecordList label="纠错历史">
        {details.history.map(operation => <ListRow key={operation.id}>
          <Facts items={[
            { label: '执行日期', value: profileTime(operation.applied_at) },
            { label: '撤销日期', value: operation.undone_at && profileTime(operation.undone_at) },
          ]} />
          {operation.can_undo && <IconButton icon="undo" label="撤销此操作" disabled={busy} onClick={() => operate(operation.id, 'undo')} />}
        </ListRow>)}
      </RecordList>
    </>}
  </Form>
}

export function ProfileEditor({ item, close, changed }: { item: ProfileEntry; close: () => void; changed: () => void }) {
  const body = useRef<HTMLDivElement>(null)
  const request = useRef<AbortController | null>(null)
  const [mode, setMode] = useState<Mode>('details')
  const [preview, setPreview] = useState<ProfilePreview>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [unavailable, setUnavailable] = useState(false)
  const [message, setMessage] = useState('')
  const [run] = useState<Run>(() => <Value,>(operation: (signal: AbortSignal) => Promise<Value>,
    apply: (value: Value) => void, phase: 'read' | 'save' | 'reload' = 'read') => {
    if (request.current) return
    const session = getAuth()
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    setError('')
    if (phase !== 'reload') setMessage('')
    const isCurrent = () => !controller.signal.aborted && getAuth() === session
    const execute = () => operation(controller.signal)
    void runActiveRequest(execute, phase === 'save' ? 'save' : 'read').then(value => {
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
  useEffect(() => () => { request.current?.abort(); request.current = null }, [])
  useLayoutEffect(() => {
    if (!body.current) return
    body.current.scrollTop = 0
    body.current.focus({ preventScroll: true })
  }, [mode, preview, error, message])

  function closeEditor() {
    if (!request.current) close()
  }
  const closeButton = <IconButton icon="close" label="关闭编辑" disabled={busy} onClick={closeEditor} />
  if (mode === 'details' || item.entry_type === 'person') {
    return <Drawer open title={item.entry_type === 'person' ? '人物档案' : profileTitle(item)}
      bodyRef={body} bodyLabel="画像详情" onOpenChange={closeEditor}
      headerAction={<Inline wrap={false} gap="sm" role="group" aria-label="画像操作">
        {item.entry_type === 'profile' && item.can_edit_aliases &&
          <IconButton icon="edit" label="检修画像" variant="primary" onClick={() => setMode('maintenance')} />}
        {closeButton}
      </Inline>}>
      <ProfileDetails item={item} />
    </Drawer>
  }
  const stale = Boolean(error && message)
  return <Dialog open title={unavailable ? '画像维护不可用' : preview ? '画像检修预览' : '检修人物画像'}
    bodyRef={body} bodyLabel={preview ? '画像对照' : '画像检修'} headerAction={closeButton}
    dismissible={!busy} onOpenChange={closeEditor}>
    <CollectionNotice operation="检修结果" phase={message ? 'success' : 'idle'} message={message} />
    <CollectionNotice operation="画像检修" phase={error ? 'error' : 'idle'}
      message={stale ? '重新读取失败。' + error : error} />
    {!unavailable && <MaintenanceEditor item={item} run={run} busy={busy} failed={Boolean(error)} changed={changed}
      notify={setMessage} preview={preview} setPreview={setPreview} />}
  </Dialog>
}
