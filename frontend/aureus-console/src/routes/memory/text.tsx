import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useInitialReadWait } from '../../lib/wait'
import { profileTime } from './profile-data'
import { TextEditor, type TextEditorTarget } from './text-editor'
import {
  browseText, categories, displayText, factHash, isGuided, memoryId, sourceLabel, textCatalogKey, textMemoryKey,
  type TextMemory, type TextSelection,
} from './text-data'
import './text.css'

export { TEXT_MEMORY_PATH } from './paths'

const initialSelection: TextSelection = { search: '', category: '', showDisabled: false, removed: false, page: 0 }

export default function TextMemoryView({ focusSearch = true, hideHeading = false, homeView = false, openGraph }: {
  focusSearch?: boolean; hideHeading?: boolean; homeView?: boolean; openGraph?: (search: string) => void
}) {
  const client = useQueryClient()
  const searchInput = useRef<HTMLInputElement>(null)
  const selectAll = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const pageCapacity = useRef(4)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState(initialSelection)
  const [pageSize, setPageSize] = useState(4)
  const [checked, setChecked] = useState<string[]>([])
  const [jump, setJump] = useState('')
  const [target, setTarget] = useState<TextEditorTarget>()
  const [planReceipt, setPlanReceipt] = useState(false)
  const [receipt, setReceipt] = useState('')
  const queryKey = [...textCatalogKey, selection, pageSize] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browseText(selection, signal, pageSize) })
  const denied = result.error instanceof ApiError && [401, 403, 409].includes(result.error.status)
  const data = denied ? undefined : result.data
  const items = data?.items ?? []
  const selectable = items.filter(item => !isGuided(item))
  const selected = selectable.filter(item => checked.includes(memoryId(item)))
  const current = target?.kind === 'detail' ? items.find(item => memoryId(item) === target.id) : undefined
  const pages = Math.ceil((data?.total ?? 0) / pageSize)
  useInitialReadWait(result.isFetching, data !== undefined)

  useEffect(() => { if (focusSearch) searchInput.current?.focus() }, [focusSearch])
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
    if (selectAll.current) selectAll.current.indeterminate = selected.length > 0 && selected.length < selectable.length
  }, [selected.length, selectable.length])
  useEffect(() => {
    if (!denied) return
    setTarget(undefined)
    setChecked([])
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: textMemoryKey, predicate: query => query !== active })
    active?.setState({ data: undefined, dataUpdatedAt: 0 })
  }, [client, denied, result.error])
  useEffect(() => { if (target?.kind === 'detail' && !current && !planReceipt) setTarget(undefined) }, [target, current, planReceipt])
  useEffect(() => {
    if (!data || selection.page < pages) return
    setSelection(previous => ({ ...previous, page: Math.max(0, pages - 1) }))
  }, [data?.total, pageSize, pages, selection.page])

  function select(next: TextSelection) {
    setTarget(undefined)
    setPlanReceipt(false)
    setChecked([])
    setJump('')
    setReceipt('')
    if (list.current) list.current.scrollTop = 0
    if (Object.keys(next).every(key => next[key as keyof TextSelection] === selection[key as keyof TextSelection])) {
      void result.refetch()
    } else setSelection(next)
  }

  function search(changes: Partial<TextSelection> = {}) {
    select({ ...selection, search: draft.trim(), page: 0, ...changes })
  }

  const showHeading = !hideHeading && !homeView
  return <section className="console-text-memory" aria-labelledby={showHeading ? 'console-text-title' : undefined}>
    {showHeading && <h1 id="console-text-title">文字记忆</h1>}
    <div className="console-text-toolbar console-memory-query-toolbar">
      <form className="console-text-controls console-text-search" onSubmit={event => { event.preventDefault(); search() }}>
        <input ref={searchInput} value={draft} type="search" aria-label="搜索文字记忆" maxLength={200}
          placeholder="搜索内容、名称、关系、事实、情节或 ID" onChange={event => setDraft(event.currentTarget.value)} />
        <select aria-label="记忆类型" value={selection.category}
          onChange={event => search({ category: event.currentTarget.value as TextSelection['category'] })}>
          <option value="">全部类型</option>
          {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <label><input type="checkbox" checked={selection.showDisabled} disabled={selection.removed}
          onChange={event => search({ showDisabled: event.currentTarget.checked })} />显示停用</label>
        <label><input type="checkbox" checked={selection.removed} onChange={event => search({ removed: event.currentTarget.checked })} />查看已移除</label>
        <button type="button" onClick={() => search()}>刷新</button>
        <button type="submit" className="console-primary">查询</button>
      </form>
      {data?.enabled && <p className="console-text-counts console-memory-stats" role="status">{Object.entries(categories).flatMap(([key, label]) => {
        const count = data.counts[key as keyof typeof categories]
        return count === undefined ? [] : [`${label} ${count}`]
      }).join('　')}</p>}
    </div>
    <div className="console-text-controls" role="group" aria-label="所选文字记忆">
      <label><input type="checkbox" ref={selectAll} checked={selectable.length > 0 && selected.length === selectable.length}
        disabled={!selectable.length} onChange={event => setChecked(event.currentTarget.checked ? selectable.map(memoryId) : [])} />全选本页</label>
      <button type="button" disabled={selection.removed || !selected.length} onClick={() => {
        setReceipt(''); setTarget({ kind: 'correct', items: selected })
      }}>修正所选</button>
      <button type="button" disabled={!selected.length} onClick={() => {
        setReceipt(''); setTarget({ kind: 'remove', items: selected, removed: !selection.removed })
      }}>{selection.removed ? '恢复所选' : '移除所选'}</button>
      <span role="status">{selected.length ? `已选 ${selected.length} 条` : ''}</span>
    </div>
    {receipt && <p role="status">{receipt}</p>}
    {result.isPending && <p role="status">正在读取文字记忆…</p>}
    {result.error && <div role="alert"><p>{result.error.message}</p>
      <button type="button" onClick={() => void result.refetch()}>重新读取</button></div>}
    {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
    {data?.enabled && !items.length && <p>{selection.removed ? '没有已移除的文字记忆。'
      : '没有符合条件的文字记忆。可以先在私聊里聊几句，或调整筛选条件后查询。'}</p>}
    <div ref={list} className="console-text-list" aria-label="文字记忆结果" aria-busy={result.isFetching}>
      {items.map(item => <TextCard key={memoryId(item)} item={item} checked={checked.includes(memoryId(item))} select={value => {
        const id = memoryId(item)
        setChecked(previous => value ? [...previous, id] : previous.filter(key => key !== id))
      }} open={() => { setReceipt(''); setTarget({ kind: 'detail', id: memoryId(item) }) }} />)}
    </div>
    {data?.enabled && <form className="console-text-controls" aria-label="文字记忆分页" onSubmit={event => {
      event.preventDefault()
      if (/^\d+$/.test(jump.trim()) && Number(jump) >= 1 && Number(jump) <= pages) select({ ...selection, page: Number(jump) - 1 })
    }}>
      <button type="button" disabled={selection.page === 0} onClick={() => select({ ...selection, page: selection.page - 1 })}>上一页</button>
      <span role="status">第 {pages ? selection.page + 1 : 0} / {pages} 页</span>
      <input type="text" inputMode="numeric" enterKeyHint="go" pattern="[0-9]+" aria-label="跳转页码（输入后按回车）"
        placeholder="跳页" disabled={pages <= 1} value={jump} onChange={event => {
          const field = event.currentTarget
          field.setCustomValidity(field.value && (Number(field.value) < 1 || Number(field.value) > pages) ? `请输入 1 到 ${pages} 之间的页码。` : '')
          setJump(field.value)
        }} />
      <button type="button" disabled={data.next_offset === null} onClick={() => select({ ...selection, page: selection.page + 1 })}>下一页</button>
    </form>}
    {!denied && target && (target.kind !== 'detail' || current || planReceipt) && <TextEditor target={target} item={current} openGraph={openGraph}
      close={() => { setTarget(undefined); setPlanReceipt(false) }} changed={(message, keepPlan) => {
        if (keepPlan) setPlanReceipt(true)
        if (message) setReceipt(message)
        setChecked([])
        void client.invalidateQueries({ queryKey: textCatalogKey })
        if (message) {
          void client.invalidateQueries({ queryKey: queryKeys.memoryOperations, refetchType: 'none' })
          void client.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' })
        }
      }} />}
  </section>
}

function TextCard({ item, checked, select, open }: { item: TextMemory; checked: boolean; select: (value: boolean) => void; open: () => void }) {
  const category = item.labels[0]
  const fact = category === 'fact_claims'
  const type = categories[category]
  const actor = fact && factHash(item.actor_label) ? null : item.actor_label
  const text = displayText(item.text)
  const summary = (fact && factHash(text) ? '' : text) || (fact ? item.status === 'superseded' ? '已更正的事实' : '没有证据的事实' : '空文本')
  const source = item.source ? `${item.source.instance} · ${categories[item.source.table as keyof typeof categories] ?? item.source.table}` : '本地经历'
  const time = item.recorded_at ? new Date(item.recorded_at).toLocaleString('zh-CN', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : ''
  return <article data-memory-id={memoryId(item)} data-removed={item.is_removed || undefined}>
      <input type="checkbox" aria-label={`选择${type}`} disabled={isGuided(item)} checked={checked}
        title={isGuided(item) ? '此类型在详情中修正或移除' : undefined} onChange={event => select(event.currentTarget.checked)} />
      <div className="console-text-card-main">
        <div className="console-text-card-head">
          <span className="console-text-type" data-type={category}>{type}</span>
          <button type="button" onClick={open}>{actor || type}</button>
          {item.is_removed ? <span className="console-text-card-status">已移除</span> : !item.is_recallable && <span className="console-text-card-status">未参与召回</span>}
        </div>
        <p>{summary}</p>
        <small><span className="console-text-source" title={sourceLabel(item.source)}>{source}</span>{item.recorded_at && <time dateTime={item.recorded_at} title={profileTime(item.recorded_at)}>{time}</time>}</small>
      </div>
  </article>
}
