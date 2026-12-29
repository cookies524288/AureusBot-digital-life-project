import { useEffect, useRef, useState } from 'react'

import { useProtectedHeight } from '../../ui/MediaGrid'
import { ApiError } from '../../lib/api'
import { LoadingDots, Badge, Checkbox, Dialog, Facts, Field, DecisionButton, IconButton, Inline, ListRow, Metrics, RecordList, Stack, Text, Textarea } from '../../ui'
import {
  actionLabels, confirmChange, editObservation, impactLines, previewChange,
  type Change, type DetailRow, type Edit, type Impact, type Receipt,
} from './image-memory-data'

const ownerKinds: Record<string, string> = {
  inbox: '收件箱', package: '记忆包', maibot: 'MaiBot 迁入', catalogue: '表情目录', approved_asset: '已批准素材',
}
export const targetKinds: Record<string, string> = {
  fact: '事实', summary: '摘要', episode: '事件', entity: '实体', relation: '关系', action: '发送回执', history: '迁入记忆',
}
const actions = { occurrence: '出现记录', asset_selection: '所选出现记录', observation: '观察', link: '关联' }

export interface ActionOwner {
  close: () => void
  changed: (message: string) => void
  denied: () => void
  reload: () => Promise<void>
  checking: boolean
}

function useCommand(denied: () => void) {
  const active = useRef<AbortController | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error>()
  useEffect(() => () => { active.current?.abort(); active.current = null }, [])
  async function run<T>(command: (signal: AbortSignal) => Promise<T>, success: (value: T) => void) {
    if (active.current) return
    const task = new AbortController()
    active.current = task
    setBusy(true)
    setError(undefined)
    try {
      const value = await command(task.signal)
      if (!task.signal.aborted) success(value)
    } catch (failure) {
      if (task.signal.aborted) return
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) denied()
      else setError(failure instanceof Error ? failure : new Error('操作失败，请刷新后核对。'))
    } finally {
      if (active.current === task) { active.current = null; setBusy(false) }
    }
  }
  return { run, busy, error, conflict: error instanceof ApiError && error.status === 409 }
}

export function ObservationEditor({ edit, row, owner }: { edit: Edit; row?: DetailRow; owner: ActionOwner }) {
  const [text, setText] = useState(edit.text)
  const [revision, setRevision] = useState(edit.expected_revision)
  const command = useCommand(owner.denied)
  const source = useProtectedHeight(owner.checking)
  const correction = edit.operation === 'correct'
  const invalid = !row || row.occurrence_state === 'disabled' || row.state === 'disabled'
    || (correction && (row.state !== 'active' || row.superseded_by))
  const stale = command.conflict || revision !== row?.revision
  const title = correction ? '更正观察' : '添加观察'
  const pending = command.busy || owner.checking
  function save() {
    if (pending || invalid || stale || !text.trim()) return
    void command.run(signal => editObservation({ ...edit, text, expected_revision: revision }, signal),
      () => owner.changed(correction ? '观察已更正，原版本留在历史中。' : '已为这次出现添加观察。'))
  }
  return <Dialog open title={title} onOpenChange={owner.close} dismissible={!command.busy}
    actions={<>
      <DecisionButton choice="cancel" onClick={owner.close} disabled={command.busy} />
      <IconButton icon="save" label="保存观察" variant="primary" onClick={save} disabled={!!invalid || pending || stale || !text.trim()} />
    </>}>
    <Stack gap="sm">
      <Text>只修改这一次出现的观察。相同图片的其他记录保持原样。</Text>
      <Stack gap="sm" ref={source} aria-busy={owner.checking}>
        {owner.checking ? <LoadingDots label="正在核对图片记录…" /> : row && <>
          <Facts items={[
            { label: '会话', value: row.conversation }, { label: '发送者', value: row.sender || '发送者未知' },
          ]} />
          {correction && <Facts items={[{ label: '当前版本', value: <Text preserve>{row.text}</Text> }]} />}
        </>}
      </Stack>
      <Field label="观察内容" description={`${text.length} / 2000 字`}>
        <Textarea autoFocus readOnly={owner.checking} value={owner.checking ? '' : text} rows={6} maxLength={2000} required
          onChange={event => setText(event.currentTarget.value)} />
      </Field>
      {command.error && <Text role="alert">{command.error.message}</Text>}
      {invalid && !owner.checking && <Text role="alert">这条记录已不能修改，请保留草稿并重新选择。</Text>}
      {stale && !invalid && <Inline>
        <Text role="alert">版本已变化，草稿已保留。请重新核对当前内容。</Text>
        {command.conflict ? <IconButton icon="refresh" label="重新读取" disabled={pending} onClick={() => void command.run(owner.reload, () => setRevision(''))} />
          : <IconButton icon="check" label="已核对当前版本" disabled={pending} onClick={() => setRevision(row.revision)} />}
      </Inline>}
    </Stack>
  </Dialog>
}

export function ImpactSummary({ impact }: { impact: Impact | Receipt }) {
  const rows = impactLines(impact.counts)
  const sections = [['影响范围', rows.slice(0, 9)], ['保留内容', rows.slice(9)]] as const
  return <Stack gap="xs">
    {sections.map(([title, values]) => (
      <Metrics key={title} label={title} items={values.map(([label, value]) => ({ label, value }))} />
    ))}
    {!!impact.details.owner_kinds.length && <Inline>涉及的来源
      {impact.details.owner_kinds.map(kind => <Badge key={kind}>{ownerKinds[kind] ?? '其他来源'}</Badge>)}
    </Inline>}
    {!!impact.details.target_kinds.length && <Inline>独立目标
      {impact.details.target_kinds.map(kind => <Badge key={kind}>{targetKinds[kind] ?? '其他记忆'}</Badge>)}
    </Inline>}
  </Stack>
}

export function ChangeReview({ change, owner, revision, labels }: {
  change: Change; owner: ActionOwner; revision?: string; labels: string[]
}) {
  const [plan, setPlan] = useState<Impact>()
  const [confirmed, setConfirmed] = useState(false)
  const command = useCommand(owner.denied)
  const impact = useProtectedHeight(owner.checking)
  const destructive = change.action === 'remove'
  const action = actionLabels[change.action]
  const outdated = command.conflict || change.expected_revision !== revision
  const disabled = command.busy || owner.checking || outdated
  function preview() {
    setPlan(undefined)
    setConfirmed(false)
    void command.run(signal => previewChange(change, signal), setPlan)
  }
  useEffect(preview, [change])
  function apply() {
    if (!plan || disabled || (destructive && !confirmed)) return
    void command.run(signal => confirmChange(change, plan, confirmed, signal), receipt => {
      const { surviving_occurrences, surviving_owners } = receipt.counts
      owner.changed(`已${action}${actions[change.target]}。保留 ${surviving_occurrences} 次出现、${surviving_owners} 个来源。`)
    })
  }
  return <Dialog open title={`${action}${actions[change.target]}`} dismissible={!command.busy} onOpenChange={owner.close}
    actions={<>
      <DecisionButton choice="cancel" disabled={command.busy} autoFocus onClick={owner.close} />
      {outdated ? <IconButton icon="refresh" label="刷新并重新选择" disabled={command.busy} onClick={() => { owner.close(); void owner.reload() }} />
        : plan && !command.error ? <DecisionButton choice="confirm" label={`确认${action}`} variant={destructive ? 'danger' : 'primary'}
          disabled={disabled || (destructive && !confirmed)} onClick={apply} />
        : <IconButton icon="refresh" label="重新预览" disabled={disabled} onClick={preview} />}
    </>}>
    <Stack gap="sm" ref={impact} aria-busy={owner.checking}>
      {command.error && <Text role="alert">{command.error.message}</Text>}
      {outdated ? <Text role="alert">这次确认已失效。请核对新的影响范围。</Text>
        : owner.checking || (!plan && command.busy) ? <LoadingDots label="正在核对影响范围…" />
        : plan && !command.error && <>
          <Text>已选择 {labels.length} 条</Text>
          <RecordList label="所选记录">{labels.map((label, index) =>
            <ListRow key={index}><Text preserve>{label}</Text></ListRow>)}</RecordList>
          <ImpactSummary impact={plan} />
          {destructive ? <>
            <Text>这会永久移除所选图片记忆及其检索副本，阻止同一来源再次导入。原消息、独立记忆、记忆包和共用原图会保留。</Text>
            <Checkbox checked={confirmed} onCheckedChange={setConfirmed} label="我已核对所选记录，确认永久移除后无法恢复" />
          </> : <Text>{change.action === 'unlink' ? '仅解除所选关联，保留相应的记忆正文。' :
            change.action === 'restore' ? '恢复后仍需满足当前权限和检索条件。' : '停用后不再参与召回，可以恢复。'}</Text>}
        </>}
    </Stack>
  </Dialog>
}
