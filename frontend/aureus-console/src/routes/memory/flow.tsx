import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { Button, IconButton, Disclosure, Field, Input, ScrollEdge, Select } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { CorrectionOperations } from './correction-operations'
import { CurationReports } from './curation-reports'
import './audit.css'
import { auditPageSize, eventNames, localDateTime, readFlow, type FlowEvent, type FlowFilters } from './audit-data'
import { AuditPager } from './audit-pager'
import { displayText, sourceKey } from './text-data'
import { profileTime } from './profile-data'
import { MemoryPageHeader } from './memory-page'
import '../console-pages.css'

const emptyFilters: FlowFilters = { type: '', start: '', end: '' }
const shortcuts = [[24, '最近24小时'], [168, '最近7天'], [720, '最近30天']] as const
const flowKey = (filters: FlowFilters, page: number) => [...queryKeys.memoryFlow, filters, page] as const
const eventKey = (entry: FlowEvent) => JSON.stringify([entry.source && sourceKey(entry.source), entry.event_type, entry.recorded_at, entry.summary])

function EventDetail({ entry, close, opener }: { entry: FlowEvent; close(): void; opener: HTMLElement | null }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog closedby="any" ref={dialog} className="ui-dialog console-audit-dialog" aria-labelledby="memory-event-title" onClose={() => { close(); opener?.focus() }}>
    <h2 id="memory-event-title">{eventNames[entry.event_type]}</h2>
    {entry.recorded_at ? <time dateTime={entry.recorded_at}>{profileTime(entry.recorded_at)}</time> : <p>时间未记录</p>}
    <p>{displayText(entry.summary)}</p>
    {entry.conversations.length > 0 && <p>聊天流：{entry.conversations.join(' · ')}</p>}
    <form method="dialog"><IconButton type="submit" icon="close" label="关闭详情" /></form>
  </dialog>
}

export default function MemoryFlowView() {
  const client = useQueryClient()
  const [reportsOpen, setReportsOpen] = useState(false)
  const [draft, setDraft] = useState(emptyFilters)
  const [selection, setSelection] = useState({ filters: emptyFilters, page: 0 })
  const [preset, setPreset] = useState<{ hours: number; generation: number; draftRevision: number }>()
  const [opened, setOpened] = useState<string>()
  const [opener, setOpener] = useState<HTMLElement | null>(null)
  const [error, setError] = useState('')
  const revision = useRef(0)
  const presetGeneration = useRef(0)
  const { filters, page } = selection
  const key = preset ? [...flowKey(filters, page), 'preset', preset.generation] : flowKey(filters, page)
  const result = useQuery({ queryKey: key,
    queryFn: ({ signal }) => readFlow(filters, page, signal, preset?.hours), gcTime: preset ? 0 : undefined })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  const current = data?.items.find(item => eventKey(item) === opened)
  useInitialReadWait(result.isFetching, data !== undefined)
  useEffect(() => {
    if (!denied) return
    setOpened(undefined)
    setOpener(null)
    const active = client.getQueryCache().find({ queryKey: key, exact: true })
    client.removeQueries({ queryKey: queryKeys.memoryFlow, predicate: query => query !== active })
  }, [client, denied, result.error])

  useEffect(() => {
    if (!data) return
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
  }, [client, data, filters, page, preset])

  function changeDraft(change: Partial<FlowFilters>) {
    revision.current += 1
    setDraft(current => ({ ...current, ...change }))
  }

  function apply(hours?: number) {
    const next = { type: draft.type, start: '', end: '' } as FlowFilters
    if (!hours) {
      next.start = draft.start ? new Date(draft.start).toISOString() : ''
      next.end = draft.end ? new Date(draft.end).toISOString() : ''
    }
    if (next.start && next.end && next.start > next.end) { setError('开始时间须早于或等于结束时间。'); return }
    setError('')
    setOpened(undefined)
    setOpener(null)
    if (hours) setPreset({ hours, generation: ++presetGeneration.current, draftRevision: revision.current })
    else {
      setPreset(undefined)
      if (!preset && page === 0 && next.type === filters.type && next.start === filters.start && next.end === filters.end) void result.refetch()
    }
    setSelection({ filters: next, page: 0 })
  }

  return <section className="console-memory-flow-page" aria-label="记忆流">
    <MemoryPageHeader current="flow" subtitle="记忆流" />
    <section className="console-memory-flow-panel" aria-label="记忆流">
      <form className="console-memory-flow-filter-form" onSubmit={event => { event.preventDefault(); apply() }}>
        <fieldset className="console-memory-flow-filter-groups">
          <div className="console-memory-flow-filter-fields">
            <Field label="事件类型" className="memory-flow-field"><Select value={draft.type} onChange={event => changeDraft({ type: event.currentTarget.value as FlowFilters['type'] })}>
              <option value="">全部事件</option>
              {Object.entries(eventNames).map(([value, name]) => <option value={value} key={value}>{name}</option>)}
            </Select></Field>
            <Field label="开始时间" className="memory-flow-field"><Input name="start" type="datetime-local" step={1} value={draft.start} onChange={event => changeDraft({ start: event.currentTarget.value })} /></Field>
            <Field label="结束时间" className="memory-flow-field"><Input name="end" type="datetime-local" step={1} value={draft.end} onChange={event => changeDraft({ end: event.currentTarget.value })} /></Field>
            <Button type="submit" variant="primary">筛选</Button>
          </div>
          <div className="console-memory-flow-shortcuts">
            {shortcuts.map(([hours, name]) => <Button key={hours} type="button" onClick={() => apply(hours)}>{name}</Button>)}
            <span role="status">{data?.enabled && `全部会话中符合条件的事件共 ${data.total} 条`}</span>
          </div>
        </fieldset>
      </form>
    {error && <p role="alert">{error}</p>}
    {result.isPending && <p role="status">正在读取记忆流…</p>}
    {result.error && <div role="alert">{result.error.message} <Button type="button" onClick={() => { void result.refetch() }}>重新读取</Button></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && <>
      {!data.items.length ? <EmptyState
        title="没有符合条件的记忆事件"
        description="调整时间范围或事件类型后再试。"
      /> : <ScrollEdge fill className="console-memory-flow-viewport"><div className="console-audit-list" role="region" aria-label="记忆流事件" aria-busy={result.isFetching} tabIndex={0}>
        {data.items.map(item => <Button className="console-audit-event" key={eventKey(item)} type="button" onClick={event => { setOpener(event.currentTarget); setOpened(eventKey(item)) }}>
          <span>{displayText(item.summary)}</span>
          <small>{eventNames[item.event_type]} · {item.recorded_at ? profileTime(item.recorded_at) : '时间未记录'}</small>
        </Button>)}
      </div></ScrollEdge>}
      <AuditPager label="记忆流分页" page={page} total={data.total} move={target => {
        setOpened(undefined); setSelection({ filters, page: target })
      }} />
    </>}
    {current && <EventDetail entry={current} opener={opener} close={() => { setOpened(undefined); setOpener(null) }} />}
    </section>
    <Disclosure summary="纠错记录与语料报告" open={reportsOpen}
      onToggle={event => setReportsOpen(event.currentTarget.open)}>
      {reportsOpen && <><CorrectionOperations /><CurationReports /></>}
    </Disclosure>
  </section>
}
