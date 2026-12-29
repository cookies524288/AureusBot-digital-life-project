import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'

import { LoadingDots, Badge, CardHeading, Dialog, Disclosure, Facts, Field, DecisionButton, IconButton, Inline, ListRow, RecordList,
  Stack, Text, Textarea, Timestamp } from '../../ui'
import { Form } from '../../ui/Forms'
import { useProtectedHeight } from '../../ui/MediaGrid'
import { ApiError } from '../../lib/api'
import { usePageQuery } from '../../lib/pagination'
import { runActiveRequest } from '../../lib/wait'
import { profileTime } from './profile-data'
import {
  changeLifecycle, factHash, historyPageSize, isGuided, lifecycleHistory, lifecycleLabels, memoryLabel,
  readableText, readEvidence, readSummary, removable, removalHint, sourceKey, sourceLabel, textMemoryKey, writeMemory,
  type MemorySource, type TextMemory,
} from './text-data'

export type TextEditorTarget = { id: string; action: 'detail' | 'correct' | 'restore' }
type EditorMode = TextEditorTarget['action'] | 'history'
type Run = <Value>(operation: (signal: AbortSignal) => Promise<Value>, apply: (result: Value) => void) => void
type Change = (message?: string) => void
const origins = { person: '回复后提取', summary: '会话整理', historical: '历史整理', legacy: '旧版记录' }
const validity = {
  active: '当前有效', inactive: '已失效', conflicted: '存在争议', superseded: '已更正',
  retracted: '已撤回', deleted: '已移除', missing: '来源已失效',
}

function Fields({ fields }: { fields: Array<[string, string | null | undefined]> }) {
  return <Facts items={fields.map(([label, value]) => ({ label, value: value === '' ? '暂无' : value }))} />
}

function Original({ source, original }: { source: MemorySource; original: MemorySource }) {
  const result = useQuery({
    queryKey: [...textMemoryKey, 'original', sourceKey(source), sourceKey(original)],
    queryFn: ({ signal }) => readEvidence(source, original, signal), gcTime: 0, retry: false,
  })
  const ref = useProtectedHeight(result.isFetching)
  return <Stack gap="xs" ref={ref} aria-busy={result.isFetching}>
    {result.error ? <Text role="alert">{result.error.message}</Text>
      : !result.data || result.isFetching ? <LoadingDots label="正在复核消息和权限…" />
      : <>
        <Timestamp value={result.data.observed_at} label={profileTime(result.data.observed_at)} />
        <Text preserve>{result.data.text || '没有可展示的作者正文。'}</Text>
      </>}
  </Stack>
}

function EvidenceSource({ source, original, reference }: {
  source: MemorySource; original: MemorySource; reference?: string
}) {
  const [open, setOpen] = useState(false)
  return <Disclosure summary={reference ? '核对消息 ' + reference : '核对消息来源'}
    onToggle={event => setOpen(event.currentTarget.open)}>
    {open && <Original source={source} original={original} />}
  </Disclosure>
}

function EvidenceLinks({ source, entries }: { source?: MemorySource | null; entries?: TextMemory['evidence'] }) {
  if (!source) return null
  return entries?.map(({ kind, source: original, reference }) => {
    if (kind !== 'platform_message' || !original) return null
    return <EvidenceSource key={sourceKey(original)} source={source} original={original} reference={reference} />
  })
}

function SupportGroups({ groups, source }: { groups: NonNullable<TextMemory['supports']>; source?: MemorySource | null }) {
  return <Stack gap="sm">
    <CardHeading title="证据组" status={<Badge>当前有效 {groups.filter(group => group.status === 'active').length} / {groups.length}</Badge>} />
    <RecordList label="事实依据">{groups.map((group, index) => <ListRow key={index}>
      <Stack gap="xs">
        <Inline gap="xs">第 {index + 1} 组<Badge>{origins[group.origin]}</Badge><Badge>{validity[group.status]}</Badge></Inline>
        <Fields fields={[
          ['观察时间', group.observed_at ? profileTime(group.observed_at) : '未知'],
          ['整理时间', profileTime(group.recorded_at)],
        ]} />
        {group.status === 'active' && <>
          <Facts items={group.evidence.map(entry => ({
            label: entry.kind === 'platform_image' ? '图片组件' : '消息',
            value: entry.kind === 'platform_message' && entry.source && source
              ? <EvidenceSource source={source} original={entry.source} reference={entry.reference} /> : entry.reference,
          }))} />
        </>}
      </Stack>
    </ListRow>)}</RecordList>
  </Stack>
}

function Details({ item }: { item: TextMemory }) {
  const category = item.labels[0]
  const conversation = category === 'episodes' && item.kind === 'summary_delta'
  const historical = item.kind === 'summary' && item.status === 'active' && item.is_enabled && !item.is_removed && !item.is_recallable
  const eventTime = (value?: string | null) => value ? profileTime(value) : '未知'
  const hash = category === 'fact_claims' ? factHash(item.actor_label?.trim()) : null
  const original = readableText(item.original_text, category)
  const evidence = item.supports?.length ? undefined : item.evidence
  return <>
    <Text preserve>{readableText(item.text, category) || '暂无正文'}</Text>
    {item.lived_episode && <Text>记录当时所见或收到的行动结果。</Text>}
    {conversation && <Text>对话内容不能证明行动已完成，也不能单独确定当前状态。</Text>}
    <Inline>
      {item.is_removed && <Badge tone="warn">旧版停用</Badge>}
      <Badge>{item.is_enabled ? '已启用' : '已停用'}</Badge>
      <Badge tone={item.is_recallable ? 'ok' : 'neutral'}>{item.is_recallable ? '参与召回' : '未参与召回'}</Badge>
      {item.status && (category === 'fact_claims' || item.status === 'superseded') && <Badge>{historical ? '仅供回顾' : validity[item.status]}</Badge>}
    </Inline>
    {item.status === 'conflicted' && <Text>核实前不作为当前事实使用。</Text>}
    {historical && <Text>仅用于历史查询。</Text>}
    <Fields fields={[
      ['关联对象', hash || conversation ? null : item.actor_label || null],
      [item.lived_episode ? '事件时间' : '记录时间', conversation ? null : profileTime(item.recorded_at)],
      ['首条消息时间', conversation ? eventTime(item.valid_from) : null],
      ['末条消息时间', conversation ? eventTime(item.valid_to) : null],
      ['整理时间', conversation ? eventTime(item.received_at) : null],
      ['来源', item.lived_episode ? '本地时间线' : sourceLabel(item.source)],
      ['事实标识', category === 'fact_claims' ? '#' + item.entry_id : null],
      ['对象标识', hash],
      ['监控与预览来源编号', item.source_id],
      ['生效时间', !conversation && item.valid_from ? profileTime(item.valid_from) : null],
      ['结束时间', !conversation && item.valid_to ? profileTime(item.valid_to) : null],
      ['更正为', item.superseded_by ? `#${item.superseded_by}` : null],
      ['疑似重复', item.possible_duplicates?.map(id => `#${id}`).join('、') || null],
      ['关系状态', item.source?.table === 'relations' ? item.is_frozen ? '已冻结' : item.is_protected ? '受保护' : '正常' : null],
    ]} />
    {item.supports?.length ? <SupportGroups groups={item.supports} source={item.source} /> :
      evidence?.length ? <RecordList label="关联证据">{evidence.map((entry, index) => <ListRow key={index}>
        <Stack gap="xs">
          <Fields fields={[
            ['证据类型', entry.kind],
            ['来源', entry.source && entry.source.role !== 'platform' ? sourceLabel(entry.source) : entry.reference],
            ['状态', entry.status],
          ]} />
          <EvidenceLinks source={item.source} entries={[entry]} />
        </Stack>
      </ListRow>)}</RecordList> : null}
    {original && <Disclosure summary="查看原件">
      <Text preserve>{original}</Text>
    </Disclosure>}
  </>
}

function DetailActions({ item, seeGraph, choose, close, remove }: {
  item: TextMemory; seeGraph?: (search: string) => void; choose: (mode: EditorMode) => void; close: () => void; remove: () => void
}) {
  const term = [item.actor_label, item.person_key, readableText(item.text, item.labels[0])]
    .map(value => value?.trim().split(/\s+/)[0])
    .find(word => word && (item.labels[0] !== 'fact_claims' || !factHash(word)))
  return <Inline justify="between" role="group" aria-label="记忆操作">
    <Inline gap="xs">
      {seeGraph && <IconButton icon="graph" label="图谱" variant="ghost" onClick={() => {
        close()
        seeGraph(term?.slice(0, 60) ?? '')
      }} />}
      {isGuided(item) && item.source && <IconButton icon="history" label="纠错历史" variant="ghost" onClick={() => choose('history')} />}
    </Inline>
    <Inline gap="xs">
      {item.is_removed ? <IconButton icon="undo" label="恢复" variant="primary" onClick={() => choose('restore')} /> : <>
        <IconButton icon="trash" label="永久移除" disabled={!removable(item)} title={removalHint} onClick={remove} />
        <IconButton icon="edit" label="编辑" variant="primary" onClick={() => choose('correct')} />
      </>}
    </Inline>
  </Inline>
}

function History({ source, run, busy, changed }: { source: MemorySource; run: Run; busy: boolean; changed: Change }) {
  const [offset, setOffset] = useState(0)
  const [revision, setRevision] = useState(0)
  const { query: result, page: shownOffset } = usePageQuery({ queryKey: [...textMemoryKey, 'history', sourceKey(source), revision, offset],
    queryFn: ({ signal }) => lifecycleHistory(source, offset, signal), staleTime: 0, gcTime: 0 })
  if (result.error) return <Text role="alert">{result.error.message}</Text>
  if (!result.data) return <LoadingDots label="正在读取纠错历史…" />
  const { items, total } = result.data
  const disabled = busy || result.isPlaceholderData
  return <>
    <Text role="status">{total ? `${shownOffset + 1}–${shownOffset + items.length} / ${total} 项` : '没有已执行的操作'}</Text>
    {items.map(operation => <Stack gap="xs" key={operation.plan_id}>
      <Fields fields={[
        [lifecycleLabels[operation.action], profileTime(operation.applied_at)],
        ['撤销日期', operation.undone_at && profileTime(operation.undone_at)],
      ]} />
      {operation.can_undo && <IconButton icon="undo" label="撤销此操作" type="button" disabled={disabled} onClick={() => run(signal => changeLifecycle(operation.plan_id, 'undo', signal), () => {
        setRevision(previous => previous + 1); changed('已撤销')
      })} />}
    </Stack>)}
    <Inline role="group" aria-label="纠错历史分页">
      <IconButton icon="chevronLeft" label="上一页" type="button" disabled={disabled || shownOffset === 0} onClick={() => setOffset(offset - historyPageSize)} />
      <IconButton icon="chevronRight" label="下一页" type="button" disabled={disabled || shownOffset + historyPageSize >= total} onClick={() => setOffset(offset + historyPageSize)} />
    </Inline>
  </>
}

export function TextEditor({ action, item, close, changed, openGraph, remove }: {
  action: TextEditorTarget['action']; item: TextMemory; close: () => void; changed: Change; remove: () => void; openGraph?: (search: string) => void
}) {
  const editFormId = useId()
  const body = useRef<HTMLDivElement>(null)
  const editor = useRef<HTMLTextAreaElement>(null)
  const controller = useRef<AbortController>(undefined)
  const [mode, setMode] = useState<EditorMode>(action)
  const [draft, setDraft] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [blocked, setBlocked] = useState(false)
  const summarySource = item.kind === 'summary' ? item.source : null
  const summary = useQuery({ queryKey: [...textMemoryKey, 'fact', summarySource && sourceKey(summarySource)],
    queryFn: ({ signal }) => readSummary(summarySource!, signal), enabled: !!summarySource, staleTime: 0, gcTime: 0 })
  const detailed = blocked || summary.error ? undefined
    : summarySource ? summary.data && { ...item, ...summary.data, entry_id: item.entry_id } : item
  const original = readableText(detailed?.text, item.labels[0])
  const value = draft ?? original
  useEffect(() => {
    if (summary.error instanceof ApiError && [403, 404].includes(summary.error.status)) changed()
  }, [summary.error])
  useEffect(() => () => controller.current?.abort(), [])
  const ready = !!detailed
  useLayoutEffect(() => {
    const panel = body.current
    if (!panel) return
    panel.scrollTop = 0
    if (editor.current && !error) editor.current.focus()
    else panel.focus()
  }, [mode, ready, error])

  const run: Run = (operation, apply) => {
    if (controller.current) return
    const request = new AbortController()
    controller.current = request
    setBusy(true)
    setError('')
    void runActiveRequest(() => operation(request.signal), 'save').then(result => {
      if (!request.signal.aborted) apply(result)
    }).catch((failure: unknown) => {
      if (request.signal.aborted) return
      setError(failure instanceof Error ? failure.message : String(failure))
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) {
        setBlocked(true)
        changed()
      }
    }).finally(() => {
      if (controller.current === request) controller.current = undefined
      if (!request.signal.aborted) setBusy(false)
    })
  }
  const type = item.kind === 'summary' ? '会话事实' : memoryLabel(item)
  const label = { correct: '编辑记忆', restore: '恢复记忆', history: '纠错历史', detail: `${type}详情` }[mode]
  const nested = action === 'detail' && mode !== 'detail'
  function choose(next: EditorMode) { setError(''); setMode(next) }
  const actions = detailed && (mode === 'detail'
    ? <DetailActions item={detailed} seeGraph={openGraph} close={close} choose={choose} remove={remove} />
    : <>
      {nested && mode !== 'restore'
        ? <IconButton icon="chevronLeft" label="返回详情" disabled={busy} onClick={() => choose('detail')} />
        : <DecisionButton choice="cancel" label={nested ? '返回详情' : '取消'} disabled={busy}
          onClick={nested ? () => choose('detail') : close} />}
      {mode === 'correct' && <IconButton icon="save" label="保存" type="submit" form={editFormId} variant="primary"
        disabled={busy || !value.trim() || value === original} />}
      {mode === 'restore' &&
        <DecisionButton choice="confirm" label="确认恢复" variant="primary" disabled={busy}
          onClick={() => run(signal => writeMemory(detailed, mode, signal), () => {
            changed('已撤销旧版停用'); close()
          })} />}
    </>)
  return <Dialog open title={label} size="wide" bodyLabel={label} bodyRef={body} dismissible={!busy} onOpenChange={close}
    headerAction={<IconButton icon="close" label="关闭" variant="ghost" disabled={busy} onClick={close} />}
    actions={actions}>
    <Stack>
        {error && <Text role="alert">{error}</Text>}
        {blocked ? <Text>此资料或登录状态已不可用。</Text> : summary.error
          ? <Text role="alert">{summary.error instanceof ApiError && summary.error.status === 404 ? '没有此事实，或当前不可见。' : summary.error.message}</Text>
          : !detailed ? <LoadingDots label="正在复核事实来源…" /> : <>
            {mode === 'detail' && <Details item={detailed} />}
            {mode === 'correct' && <Form label="编辑记忆" id={editFormId} onSubmit={() => {
              run(signal => writeMemory(detailed, 'correct', signal, value), () => { changed('记忆已保存'); close() })
            }}>
              <Field label="记忆正文"><Textarea ref={editor} required maxLength={20000} rows={8} value={value} disabled={busy}
                onChange={event => setDraft(event.currentTarget.value)} /></Field>
            </Form>}
            {mode === 'restore' && <>
              <Text>恢复后沿用这条记忆原有的启停设置。</Text>
              <Text preserve>{original}</Text>
            </>}
            {mode === 'history' && detailed.source && <History source={detailed.source} run={run} busy={busy} changed={changed} />}
          </>}
    </Stack>
  </Dialog>
}
