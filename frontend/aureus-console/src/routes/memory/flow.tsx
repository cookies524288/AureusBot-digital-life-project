import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useInitialReadWait } from '../../lib/wait'
import { auditPageSize, eventNames, localDateTime, readFlow, type FlowEvent, type FlowFilters } from './audit-data'
import { AuditPager } from './audit-pager'
import { displayText, sourceKey } from './text-data'
import { profileTime } from './profile-data'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH,
  MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH,
} from './paths'
import '../console-pages.css'

const emptyFilters: FlowFilters = { type: '', start: '', end: '' }
const shortcuts = [[24, '最近24小时'], [168, '最近7天'], [720, '最近30天']] as const
const flowKey = (filters: FlowFilters, page: number) => [...queryKeys.memoryFlow, filters, page] as const
const eventKey = (entry: FlowEvent) => JSON.stringify([entry.source && sourceKey(entry.source), entry.event_type, entry.recorded_at, entry.summary])

function EventDetail({ entry, close, opener }: { entry: FlowEvent; close(): void; opener: HTMLElement | null }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="console-audit-dialog" aria-labelledby="memory-event-title" onClose={() => { close(); opener?.focus() }}>
    <h2 id="memory-event-title">{eventNames[entry.event_type]}</h2>
    {entry.recorded_at ? <time dateTime={entry.recorded_at}>{profileTime(entry.recorded_at)}</time> : <p>时间未记录</p>}
    <p>{displayText(entry.summary)}</p>
    {entry.conversations.length > 0 && <p>聊天流：{entry.conversations.join(' · ')}</p>}
    <form method="dialog"><button type="submit">关闭</button></form>
  </dialog>
}

export default function MemoryFlowView() {
  const client = useQueryClient()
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

  return <section className="console-memory-flow-page" aria-labelledby="memory-flow-title">
    <header className="console-memory-flow-heading"><h1 id="memory-flow-title">长期记忆</h1></header>
    <nav className="console-memory-flow-tabs" aria-label="长期记忆工作台">
      <Link preload={false} to={MEMORY_HOME_PATH}>记忆查询</Link>
      <Link preload={false} to={PICTURE_MEMORY_PATH}>图片记忆</Link>
      <Link preload={false} to={MEMORY_FLOW_PATH} aria-current="location">记忆流</Link>
      <Link preload={false} to={MEMORY_TRANSFER_PATH}>导入导出</Link>
      <span className="console-memory-flow-maintenance" role="group" aria-label="记忆维护">
        <Link preload={false} to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
        <Link preload={false} to={MEMORY_OPERATIONS_PATH}>记忆移除</Link>
      </span>
    </nav>
    <section className="console-memory-flow-panel" aria-label="记忆流">
      <div className="console-memory-flow-head"><div><h2>记忆流</h2><p>查看全局记忆事件，按事件类型和时间范围筛选；不区分聊天范围。</p></div></div>
      <form className="console-memory-flow-filter-form" onSubmit={event => { event.preventDefault(); apply() }}>
        <fieldset className="console-memory-flow-filter-groups">
          <div className="console-memory-flow-filter-fields">
            <label>事件类型<select value={draft.type} onChange={event => changeDraft({ type: event.currentTarget.value as FlowFilters['type'] })}>
              <option value="">全部事件</option>
              {Object.entries(eventNames).map(([value, name]) => <option value={value} key={value}>{name}</option>)}
            </select></label>
            <label>开始时间<input name="start" type="datetime-local" step={1} value={draft.start} onChange={event => changeDraft({ start: event.currentTarget.value })} /></label>
            <label>结束时间<input name="end" type="datetime-local" step={1} value={draft.end} onChange={event => changeDraft({ end: event.currentTarget.value })} /></label>
          </div>
          <div className="console-memory-flow-shortcuts">
            {shortcuts.map(([hours, name]) => <button key={hours} type="button" onClick={() => apply(hours)}>{name}</button>)}
            <button type="submit">刷新</button>
          </div>
        </fieldset>
      </form>
    {error && <p role="alert">{error}</p>}
    {result.isPending && <p role="status">正在读取记忆流…</p>}
    {result.error && <div role="alert">{result.error.message} <button type="button" onClick={() => { void result.refetch() }}>重新读取</button></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && <>
      {!data.items.length && <p>没有符合条件的记忆事件。调整时间范围或事件类型后再试。</p>}
      <div className="console-audit-list" role="region" aria-label="记忆流事件" aria-busy={result.isFetching} tabIndex={0}>
        {data.items.map(item => <button className="console-audit-event" key={eventKey(item)} type="button" onClick={event => { setOpener(event.currentTarget); setOpened(eventKey(item)) }}>
          <span>{displayText(item.summary)}</span>
          <small>{eventNames[item.event_type]} · {item.recorded_at ? profileTime(item.recorded_at) : '时间未记录'}</small>
        </button>)}
      </div>
      <AuditPager label="记忆流分页" page={page} total={data.total} move={target => {
        setOpened(undefined); setSelection({ filters, page: target })
      }} />
    </>}
    {current && <EventDetail entry={current} opener={opener} close={() => { setOpened(undefined); setOpener(null) }} />}
    </section>
  </section>
}
