import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { LoadingDots, Badge, Button, Dialog, Field, FixedToolbar, Form, Grid, IconButton, Inline, Input,
  ListRow, RecordList, RegionFeedback, Select, SelectableRow, Stack, Text, Timestamp } from '../../ui'
import { usePageQuery } from '../../lib/pagination'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useReadingPosition } from '../../ui/reading'
import { EmptyState } from '../../ui/EmptyState'
import { auditPageSize, eventNames, localDateTime, readFlow, type FlowEvent, type FlowFilters } from './audit-data'
import { AuditPager } from './audit-pager'
import { displayText, sourceKey } from './text-data'
import { profileTime } from './profile-data'
import { MemoryPanel } from './memory-page'

const emptyFilters: FlowFilters = { conversation: '', type: '', start: '', end: '' }
const summaryLimit = 52
const shortcuts = [[24, '最近24小时'], [168, '最近7天'], [720, '最近30天']] as const
const flowKey = (filters: FlowFilters, page: number) => [...queryKeys.memoryFlow, filters, page] as const
const eventKey = (entry: FlowEvent) => JSON.stringify([entry.source && sourceKey(entry.source), entry.event_type, entry.recorded_at, entry.summary])

function eventSummary(entry: FlowEvent) {
  const summary = displayText(entry.summary).trim().replace(/\s+/g, ' ')
  const characters = Array.from(summary)
  return characters.length > summaryLimit ? characters.slice(0, summaryLimit).join('') + '…' : summary
}

function EventDetail({ entry, close }: { entry: FlowEvent; close(): void }) {
  const summary = displayText(entry.summary).trim()
  return <Dialog open title={eventNames[entry.event_type]} onOpenChange={close}
    headerAction={<IconButton icon="close" autoFocus label="关闭详情" onClick={close} />}>
    <Stack>
      {entry.recorded_at ? <Timestamp value={entry.recorded_at} label={profileTime(entry.recorded_at)} /> : <Text>时间未记录</Text>}
      {summary && summary !== eventNames[entry.event_type] && <Text preserve>{summary}</Text>}
      {entry.conversations.length > 0 && <Text preserve>聊天流{'\n'}{entry.conversations.join('\n')}</Text>}
    </Stack>
  </Dialog>
}

export default function MemoryFlowView() {
  const client = useQueryClient()
  const [draft, setDraft] = useState(emptyFilters)
  const [choices, setChoices] = useState<string[]>([])
  const [accessError, setAccessError] = useState<ApiError>()
  const [selection, setSelection] = useState({ filters: emptyFilters, page: 0 })
  const [preset, setPreset] = useState<{ hours: number; generation: number; draftRevision: number }>()
  const [opened, setOpened] = useState<string>()
  const [error, setError] = useState('')
  const revision = useRef(0)
  const presetGeneration = useRef(0)
  const { filters, page } = selection
  const key = preset ? [...queryKeys.memoryFlow, 'preset', preset.generation, filters, page] as const : flowKey(filters, page)
  const { query: result, page: shownPage } = usePageQuery({ queryKey: key, enabled: !accessError,
    queryFn: ({ signal }) => readFlow(filters, page, signal, preset?.hours), gcTime: preset ? 0 : undefined })
  const failure = accessError ?? result.error
  const denied = failure instanceof ApiError && [401, 403, 404, 503].includes(failure.status)
  const loading = !denied && (result.isPending || result.isPlaceholderData)
  const data = denied ? undefined : result.data
  const list = useRef<HTMLDivElement>(null)
  useReadingPosition(list, loading || data?.enabled ? JSON.stringify(key) : undefined)
  const conversations = denied || data?.enabled === false ? [] : data?.conversations ?? choices
  const current = data?.enabled ? data.items.find(item => eventKey(item) === opened) : undefined
  useEffect(() => {
    if (!denied || accessError) return
    setAccessError(failure)
    setDraft(emptyFilters)
    setChoices([])
    setPreset(undefined)
    setSelection({ filters: emptyFilters, page: 0 })
    setError('')
    setOpened(undefined)
    client.removeQueries({ queryKey: queryKeys.memoryFlow })
  }, [client, denied, accessError, failure])

  useEffect(() => {
    if (!data || result.isPlaceholderData) return
    setChoices(data.enabled ? data.conversations : [])
    if (preset && data.start && data.end) {
      const fixed = { ...filters, start: data.start, end: data.end }
      client.setQueryData(flowKey(fixed, 0), data)
      if (preset.draftRevision === revision.current) {
        setDraft({ ...fixed, start: localDateTime(data.start), end: localDateTime(data.end) })
      }
      setPreset(undefined)
      setSelection({ filters: fixed, page: 0 })
    } else if (page > 0 && page * auditPageSize >= data.total) {
      setSelection({ filters, page: Math.max(0, Math.ceil(data.total / auditPageSize) - 1) })
    }
  }, [client, data, filters, page, preset, result.isPlaceholderData])

  function changeDraft(change: Partial<FlowFilters>) {
    revision.current += 1
    setDraft(current => ({ ...current, ...change }))
  }

  function apply(hours?: number) {
    const next = { ...draft, start: '', end: '' }
    if (!hours) {
      next.start = draft.start ? new Date(draft.start).toISOString() : ''
      next.end = draft.end ? new Date(draft.end).toISOString() : ''
    }
    if (next.start && next.end && next.start > next.end) { setError('开始时间须早于或等于结束时间。'); return }
    setError('')
    setAccessError(undefined)
    setOpened(undefined)
    if (hours) setPreset({ hours, generation: ++presetGeneration.current, draftRevision: revision.current })
    else {
      setPreset(undefined)
      if (!accessError && !preset && page === 0 && next.conversation === filters.conversation &&
          next.type === filters.type && next.start === filters.start && next.end === filters.end) void result.refetch()
    }
    setSelection({ filters: next, page: 0 })
  }

  return <MemoryPanel title="记忆流">
    <Form label="筛选记忆流" onSubmit={apply}>
      <Grid minItemWidth="14rem" gap="sm">
        <Field label="聊天流"><Select value={draft.conversation}
          onChange={event => changeDraft({ conversation: event.currentTarget.value })}
          options={[{ value: '', label: '全部聊天流' }, ...conversations.map(name => ({ value: name, label: name }))]} /></Field>
        <Field label="事件类型"><Select value={draft.type}
          onChange={event => changeDraft({ type: event.currentTarget.value as FlowFilters['type'] })}
          options={[{ value: '', label: '全部关键事件' }, ...Object.entries(eventNames).map(([value, label]) => ({ value, label }))]} /></Field>
        <Field label="开始时间"><Input name="start" type="datetime-local" step={1} value={draft.start}
          onChange={event => changeDraft({ start: event.currentTarget.value })} /></Field>
        <Field label="结束时间"><Input name="end" type="datetime-local" step={1} value={draft.end}
          onChange={event => changeDraft({ end: event.currentTarget.value })} /></Field>
      </Grid>
      <Inline gap="xs">
        <IconButton icon="filter" label="筛选" type="submit" variant="primary" />
        {shortcuts.map(([hours, name]) => <Button key={hours} onClick={() => apply(hours)}>{name}</Button>)}
      </Inline>
    </Form>
    <RegionFeedback operation="读取记忆流" phase={error || failure ? 'error' : loading ? 'pending' : 'idle'}
      announcement={error || failure ? 'alert' : 'status'}
      message={error || failure?.message || (result.isPending ? undefined
        : data?.enabled ? `共 ${data.total} 条事件` : '长期记忆功能当前关闭。')}
      action={failure ? { label: '重新读取', onClick: () => accessError ? setAccessError(undefined) : void result.refetch() } : undefined} />
    {(loading || data?.enabled) && <FixedToolbar label="记忆流事件" fill bodyRef={list} busy={result.isFetching} toolbar={null}
      footer={<AuditPager label="记忆流分页" page={shownPage} disabled={result.isPlaceholderData} total={data?.total} move={target => {
        setOpened(undefined); setSelection({ filters, page: target })
      }} />}>
      {!data ? <LoadingDots label="正在读取记忆流…" /> : !data.items.length ? <EmptyState title="没有符合条件的记忆事件" />
        : <RecordList label="事件">
          {data.items.map(item => {
            const id = eventKey(item)
            const type = eventNames[item.event_type]
            const label = eventSummary(item) || type
            return <ListRow key={id}>
              <SelectableRow disabled={result.isPlaceholderData} label={label}
                description={item.recorded_at ? profileTime(item.recorded_at) : '时间未记录'}
                status={label !== type && <Badge>{type}</Badge>}
                selected={id === opened} onSelect={() => setOpened(id)} />
            </ListRow>
          })}
        </RecordList>}
    </FixedToolbar>}
    {current && <EventDetail entry={current} close={() => setOpened(undefined)} />}
  </MemoryPanel>
}
