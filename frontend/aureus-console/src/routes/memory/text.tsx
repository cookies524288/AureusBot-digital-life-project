import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'

import { Badge, Button, IconButton, Input, ScrollEdge, SearchField, Select, Switch } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { profileTime } from './profile-data'
import { TextEditor, type TextEditorTarget } from './text-editor'
import {
  browseText, categories, displayText, factHash, writeMemory, memoryId, sourceLabel, textCatalogKey, textMemoryKey,
  type TextMemory, type TextSelection,
} from './text-data'
import './text.css'

export { TEXT_MEMORY_PATH } from './paths'

const initialSelection: TextSelection = { search: '', category: '', showDisabled: false, removed: false, page: 0 }
const categoryTones = { paragraphs: 'accent', episodes: 'danger', fact_claims: 'ok' } as const

export default function TextMemoryView({ focusSearch = true, hideHeading = false, homeView = false, openGraph }: {
  focusSearch?: boolean; hideHeading?: boolean; homeView?: boolean; openGraph?: (search: string) => void
}) {
  const client = useQueryClient()
  const searchInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const pageCapacity = useRef(4)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState(initialSelection)
  const [pageSize, setPageSize] = useState(4)
  const [target, setTarget] = useState<TextEditorTarget>()
  const [receipt, setReceipt] = useState('')
  const queryKey = [...textCatalogKey, selection, pageSize] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browseText(selection, signal, pageSize) })
  const denied = result.error instanceof ApiError && [401, 403, 409].includes(result.error.status)
  const data = denied ? undefined : result.data
  const items = data?.items ?? []
  const current = target && items.find(item => memoryId(item) === target.id)
  const pages = Math.ceil((data?.total ?? 0) / pageSize)
  useInitialReadWait(result.isFetching, data !== undefined)

  useEffect(() => {
    if (focusSearch && searchInput.current) return focusAfterRouteEntrance(searchInput.current)
  }, [focusSearch])
  const updateCapacity = useCallback(() => {
    const node = list.current
    if (!node?.clientHeight) return
    const gap = Number.parseFloat(getComputedStyle(node).rowGap) || 0
    const rowHeight = Number.parseFloat(getComputedStyle(node).getPropertyValue('--console-text-row')) || 104
    const next = Math.max(1, Math.min(100, Math.floor((node.clientHeight + gap) / (rowHeight + gap))))
    if (next === pageCapacity.current) return
    pageCapacity.current = next
    // 容量变化只调整每页数量；页码越界由下面的 pages 修正处理，
    // 避免异步布局变化把用户刚翻到的页重置回第一页。
    setPageSize(next)
  }, [])
  useEffect(() => {
    const node = list.current
    if (!node) return
    const observer = new ResizeObserver(updateCapacity)
    observer.observe(node)
    const frame = requestAnimationFrame(updateCapacity)
    return () => { observer.disconnect(); cancelAnimationFrame(frame) }
  }, [updateCapacity])
  useEffect(() => {
    if (!denied) return
    setTarget(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: textMemoryKey, predicate: query => query !== active })
    active?.setState({ data: undefined, dataUpdatedAt: 0 })
  }, [client, denied, result.error])
  useEffect(() => {
    if (!data || selection.page < pages) return
    setSelection(previous => ({ ...previous, page: Math.max(0, pages - 1) }))
  }, [data?.total, pageSize, pages, selection.page])

  function select(next: TextSelection) {
    setTarget(undefined)
    setReceipt('')
    if (list.current) list.current.scrollTop = 0
    if (Object.keys(next).every(key => next[key as keyof TextSelection] === selection[key as keyof TextSelection])) {
      void result.refetch()
    } else setSelection(next)
  }

  function search(changes: Partial<TextSelection> = {}) {
    select({ ...selection, search: draft.trim(), page: 0, ...changes })
  }

  async function changed(message?: string) {
    if (message) setReceipt(message)
    await Promise.all([
      client.invalidateQueries({ queryKey: textMemoryKey }),
      client.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' }),
    ])
  }
  const showHeading = !hideHeading && !homeView
  return <section className="console-text-memory" aria-labelledby={showHeading ? 'console-text-title' : undefined}>
    {showHeading && <h1 id="console-text-title">文字记忆</h1>}
    <div className="console-text-toolbar console-memory-query-toolbar">
      <form className="console-text-controls console-text-search" onSubmit={event => { event.preventDefault(); search() }}>
        <SearchField className="memory-search" ref={searchInput} value={draft} aria-label="搜索文字记忆" maxLength={200}
          placeholder="搜索文字记忆" onChange={event => setDraft(event.currentTarget.value)} />
        <Select className="memory-select" aria-label="记忆类型" value={selection.category}
          onChange={event => search({ category: event.currentTarget.value as TextSelection['category'] })}>
          <option value="">全部类型</option>
          {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </Select>
        <label><Input type="checkbox" checked={selection.showDisabled} disabled={selection.removed}
          onChange={event => search({ showDisabled: event.currentTarget.checked })} />显示停用</label>
        <label><Input type="checkbox" checked={selection.removed} onChange={event => search({ removed: event.currentTarget.checked })} />查看已移除</label>
        <IconButton icon="refresh" label="刷新文字记忆" disabled={result.isFetching} onClick={() => select({ ...selection })} />
        <IconButton type="submit" variant="primary" icon="search" label="查询文字记忆" />
      </form>
      {data?.enabled && <p className="console-text-counts console-memory-stats" role="status">{Object.entries(categories).flatMap(([key, label]) => {
        const count = data.counts[key as keyof typeof categories]
        return count === undefined ? [] : [`${label} ${count}`]
      }).join('　')}</p>}
    </div>
    {receipt && <p role="status">{receipt}</p>}
    {result.isPending && <p role="status">正在读取文字记忆…</p>}
    {result.error && <div role="alert"><p>{result.error.message}</p>
      <Button type="button" onClick={() => void result.refetch()}>重新读取</Button></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && !items.length && <EmptyState
      title={selection.removed ? '没有已移除的文字记忆' : '没有符合条件的文字记忆'}
      description={selection.removed ? undefined : '可以先在私聊里聊几句，或调整筛选条件后查询。'}
    />}
    <ScrollEdge><div ref={list} className="console-text-list" aria-label="文字记忆结果" aria-busy={result.isFetching}>
      {items.map(item => <TextCard key={memoryId(item)} item={item} changed={changed} open={action => {
        setReceipt(''); setTarget({ id: memoryId(item), action })
      }} />)}
    </div></ScrollEdge>
    {data?.enabled && pages > 0 && <Pager
      jumpLabel="文字记忆分页"
      page={selection.page + 1}
      totalPages={pages}
      hasPrev={selection.page > 0}
      hasNext={data.next_offset !== null}
      onPageChange={page => select({ ...selection, page: page - 1 })}
    />}
    {!denied && current && target && <TextEditor key={target.id} action={target.action} item={current} openGraph={openGraph}
      close={() => setTarget(undefined)} changed={changed} />}
  </section>
}

function TextCard({ item, open, changed }: {
  item: TextMemory; open: (action: TextEditorTarget['action']) => void; changed: (message?: string) => Promise<void>
}) {
  const toggle = useMutation({
    mutationFn: () => writeMemory(item, item.is_enabled ? 'disable' : 'enable', new AbortController().signal),
    onSuccess: () => changed(item.is_enabled ? '记忆已停用' : '记忆已启用'),
    onError: () => changed(),
  })
  const category = item.labels[0]
  const fact = category === 'fact_claims'
  const type = categories[category]
  const actor = fact && factHash(item.actor_label) ? null : item.actor_label
  const text = displayText(item.text)
  const summary = (fact && factHash(text) ? '' : text) || (fact ? item.status === 'superseded' ? '已更正的事实' : '没有证据的事实' : '空文本')
  const source = item.source ? `${item.source.instance} · ${categories[item.source.table as keyof typeof categories] ?? item.source.table}` : '本地经历'
  const time = item.recorded_at ? new Date(item.recorded_at).toLocaleString('zh-CN', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : ''
  return <article className="ui-card" data-memory-id={memoryId(item)} data-removed={item.is_removed || undefined}>
      <div className="console-text-card-main">
        <div className="console-text-card-head">
          <Badge tone={categoryTones[category]} data-type={category}>{type}</Badge>
          <button className="ui-nav-item" type="button" onClick={() => open('detail')}>{actor || type}</button>
          {item.is_removed ? <span className="console-text-card-status">已移除</span> : !item.is_recallable && <span className="console-text-card-status">未参与召回</span>}
        </div>
        <p>{summary}</p>
        <small><Badge truncate title={sourceLabel(item.source)}>{source}</Badge>{item.recorded_at && <time dateTime={item.recorded_at} title={profileTime(item.recorded_at)}>{time}</time>}</small>
      </div>
      <div className="console-text-card-actions">
        {item.is_removed ? <Button size="sm" onClick={() => open('restore')}>恢复</Button> : <>
          <Button size="sm" iconOnly aria-label="编辑记忆" title="编辑记忆" disabled={toggle.isPending} onClick={() => open('correct')}><Icon name="edit" /></Button>
          <Button size="sm" iconOnly aria-label="删除记忆" title="删除记忆" disabled={toggle.isPending} onClick={() => open('remove')}><Icon name="trash" /></Button>
          <Switch aria-label="启用记忆" title={item.is_enabled ? '停用记忆' : '启用记忆'}
            checked={item.is_enabled} disabled={toggle.isPending} onChange={() => toggle.mutate()} />
        </>}
      </div>
      {toggle.error && <p role="alert">{toggle.error.message}</p>}
  </article>
}
