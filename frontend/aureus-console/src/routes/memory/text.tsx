import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { Badge, Button, ConfirmDialog, IconButton, ScrollEdge, SearchField, Select, Switch } from '../../ui'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { profileTime } from './profile-data'
import { TextEditor, type TextEditorTarget } from './text-editor'
import {
  browseText, categories, factHash, memoryId, permanentlyRemove, readableText, removable, removalHint, recallScopes, sourceLabel, textCatalogKey, textMemoryKey,
  memoryLabel, textPageSize, writeMemory,
  type TextMemory, type TextSelection,
} from './text-data'
import './text.css'

export { TEXT_MEMORY_PATH } from './paths'

const initialSelection: TextSelection = { search: '', category: '', scope: 'enabled', page: 0 }
const categoryTones = { paragraphs: 'accent', episodes: 'danger', fact_claims: 'ok' } as const

export default function TextMemoryView({ focusSearch = true, hideHeading = false, openGraph }: {
  focusSearch?: boolean; hideHeading?: boolean; openGraph?: (search: string) => void
}) {
  const client = useQueryClient()
  const searchInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState(initialSelection)
  const [target, setTarget] = useState<TextEditorTarget>()
  const [checked, setChecked] = useState<TextMemory[]>([])
  const [confirmation, setConfirmation] = useState<TextMemory[]>([])
  const [receipt, setReceipt] = useState('')
  const queryKey = [...textCatalogKey, selection] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browseText(selection, signal) })
  const denied = result.error instanceof ApiError && [401, 403, 409].includes(result.error.status)
  const data = denied ? undefined : result.data
  const items = data?.items ?? []
  const legacy = data?.enabled && data.has_legacy_removals
  const visible = (item: TextMemory) => items.some(row =>
    memoryId(row) === memoryId(item) && row.removal_version === item.removal_version)
  const selected = checked.filter(visible)
  const current = target && items.find(item => memoryId(item) === target.id)
  const pages = Math.ceil((data?.total ?? 0) / textPageSize)
  const pendingSearch = draft.trim() !== selection.search
  const filtered = selection.search || selection.category || selection.scope !== initialSelection.scope
  useInitialReadWait(result.isFetching, data !== undefined)

  useEffect(() => {
    if (focusSearch && searchInput.current) return focusAfterRouteEntrance(searchInput.current)
  }, [focusSearch])
  useEffect(() => {
    if (!denied) return
    setTarget(undefined)
    setChecked([])
    setConfirmation([])
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: textMemoryKey, predicate: query => query !== active })
    active?.setState({ data: undefined, dataUpdatedAt: 0 })
  }, [client, denied, result.error])
  useEffect(() => {
    if (!data) return
    if (selection.scope === 'removed' && !legacy) {
      setSelection(previous => ({ ...previous, scope: 'all', page: 0 }))
      return
    }
    if (!selection.page || selection.page < pages) return
    setSelection(previous => ({ ...previous, page: Math.max(0, pages - 1) }))
  }, [data, legacy, pages, selection.page, selection.scope])

  function select(next: TextSelection) {
    setTarget(undefined)
    setChecked([])
    setConfirmation([])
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
    setChecked([])
    if (message) setReceipt(message)
    await Promise.all([
      client.invalidateQueries({ queryKey: textMemoryKey }),
      client.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' }),
    ])
  }
  return <section className="console-text-memory" aria-label="文字记忆">
    {!hideHeading && <h1>文字记忆</h1>}
    <form className="console-text-search" onSubmit={event => { event.preventDefault(); search() }}>
      <SearchField className="memory-search" ref={searchInput} value={draft} aria-label="搜索文字记忆" maxLength={200}
        placeholder="搜索文字记忆" onChange={event => setDraft(event.currentTarget.value)} />
      <Select className="memory-select" aria-label="记忆类型" value={selection.category}
        onChange={event => search({ category: event.currentTarget.value as TextSelection['category'] })}>
        <option value="">全部类型</option>
        {Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </Select>
      <IconButton type="submit" variant="primary" icon="search" label="查询文字记忆" />
      <IconButton icon="refresh" label="刷新文字记忆" disabled={result.isFetching} onClick={() => select(selection)} />
      <Button disabled={!draft && !filtered && !selection.page} onClick={() => {
        setDraft('')
        select(initialSelection)
      }}>重置</Button>
    </form>
    <div className="console-text-filters">
      <div role="group" aria-label="召回状态" className="console-text-scopes">
        {Object.entries(recallScopes).filter(([scope]) => scope !== 'removed' || legacy).map(([scope, label]) => <Button key={scope}
          variant={selection.scope === scope ? 'primary' : 'ghost'} aria-pressed={selection.scope === scope}
          onClick={() => search({ scope: scope as TextSelection['scope'] })}>{label}</Button>)}
      </div>
      {selected.length > 0 && <Button title={removalHint} onClick={() => setConfirmation(selected)}>
        永久移除所选 {selected.length} 条
      </Button>}
      <div className="console-text-counts" role="status">
        {pendingSearch && <span className="console-text-pending" title={selection.search}>
          {selection.search ? `仍显示“${selection.search}”的结果` : '关键词尚未查询'}
        </span>}
        {data?.enabled && <>
          <strong>当前 {data.total} 条</strong>
          {!selection.category && Object.entries(categories).map(([key, label]) => {
            const count = data.counts[key as keyof typeof categories]
            return count === undefined ? null : <span key={key}>{label} {count}</span>
          })}
        </>}
      </div>
    </div>
    {legacy && selection.scope === 'removed' && <p className="console-text-receipt">
      这里仅列出旧版客户端暂时移出的记忆。恢复后沿用原来的启停设置。永久移除的记忆无法恢复。
    </p>}
    {receipt && <p className="console-text-receipt" role="status">{receipt}</p>}
    {result.error && <div className="console-text-error" role="alert">{result.error.message}
      <Button onClick={() => void result.refetch()}>重新读取</Button></div>}
    <ScrollEdge fill className="console-text-viewport"><div ref={list} className="console-text-list" role="region"
      tabIndex={0} aria-label="文字记忆结果" aria-busy={result.isFetching}>
      {result.isPending && <p role="status">正在读取文字记忆…</p>}
      {data && !data.enabled && <p>长期记忆功能当前关闭。</p>}
      {data?.enabled && !data.total && <EmptyState
        title="没有符合条件的文字记忆"
        description={filtered ? '调整筛选条件，或重置后重新查看。' : '可以查看全部记忆，或先在私聊里聊几句。'}
      />}
      {items.map(item => <TextCard key={memoryId(item)} item={item} changed={changed}
        checked={selected.some(row => memoryId(row) === memoryId(item))} remove={() => setConfirmation([item])}
        check={value => setChecked(previous => {
          const others = previous.filter(row => visible(row) && memoryId(row) !== memoryId(item))
          return value ? [...others, item] : others
        })}
        open={action => {
        setReceipt(''); setTarget({ id: memoryId(item), action })
      }} />)}
    </div></ScrollEdge>
    <div className="console-text-pagination">{data?.enabled && pages > 0 && <Pager
      jumpLabel="文字记忆分页"
      page={selection.page + 1}
      totalPages={pages}
      hasPrev={selection.page > 0}
      hasNext={data.next_offset !== null}
      onPageChange={page => select({ ...selection, page: page - 1 })}
    />}</div>
    {!denied && current && target && <TextEditor key={target.id} action={target.action} item={current} openGraph={openGraph}
      remove={() => { setTarget(undefined); setConfirmation([current]) }}
      close={() => setTarget(undefined)} changed={changed} />}
    {confirmation.length > 0 && !denied && <RemovalDialog items={confirmation}
      stale={!confirmation.every(visible)} close={() => setConfirmation([])} changed={message => {
        if (message) client.removeQueries({ queryKey: textMemoryKey, type: 'inactive' })
        return changed(message)
      }} />}
  </section>
}

function RemovalDialog({ items, stale, close, changed }: {
  items: TextMemory[]; stale: boolean; close: () => void; changed: (message?: string) => Promise<void>
}) {
  const mutation = useMutation({
    mutationFn: () => permanentlyRemove(items, new AbortController().signal),
    onSuccess: async () => { close(); await changed('已永久移除所选 ' + items.length + ' 条记忆') },
    onError: () => changed(),
  })
  const label = '永久移除 ' + items.length + ' 条记忆'
  return <ConfirmDialog open danger title={label} confirmLabel={stale ? '返回核对' : '确认' + label}
    pending={mutation.isPending} onConfirm={() => stale ? close() : mutation.mutate()} onCancel={close}
    message={stale ? <p role="alert">所选记忆已变化，请重新核对。</p> : <>
      <p>{removalHint}</p>
      <p>保留原始聊天、时间线和操作记录。同一来源不会重新生成这些记忆。</p>
      {items.some(item => item.kind === 'summary') && <p>包含所选事实的会话摘要也将移除，其他事实保留。</p>}
      <ol className="console-text-selection">{items.map(item => <li key={memoryId(item)}>
        {categories[item.labels[0]]} · {readableText(item.text, item.labels[0]) || sourceLabel(item.source)}
      </li>)}</ol>
      {mutation.error && <p role="alert">{mutation.error.message}</p>}
    </>} />
}

function TextCard({ item, open, changed, checked, check, remove }: {
  checked: boolean; check: (value: boolean) => void; remove: () => void
  item: TextMemory; open: (action: TextEditorTarget['action']) => void; changed: (message?: string) => Promise<void>
}) {
  const toggle = useMutation({
    mutationFn: () => writeMemory(item, item.is_enabled ? 'disable' : 'enable', new AbortController().signal),
    onSuccess: () => changed(item.is_enabled ? '记忆已停用' : '记忆已启用'),
    onError: () => changed(),
  })
  const category = item.labels[0]
  const fact = category === 'fact_claims'
  const type = memoryLabel(item)
  const actor = fact && factHash(item.actor_label?.trim()) ? null : item.actor_label
  const summary = readableText(item.text, category) || (fact && item.status === 'superseded' ? '已更正的事实' : '暂无正文')
  const source = item.source?.instance ?? (item.lived_episode ? '时间线' : '本地经历')
  const status = item.is_removed ? '旧版停用' : !item.is_enabled ? '已停用' : !item.is_recallable ? '未参与召回' : ''
  return <article className="ui-card console-text-card" data-memory-id={memoryId(item)}>
    <button className="ui-nav-item console-text-read" type="button" aria-haspopup="dialog"
      disabled={toggle.isPending} onClick={() => open('detail')}>
      <span className="console-text-meta">
        <Badge tone={categoryTones[category]} data-type={category}>{type}</Badge>
        {actor && <strong title={actor}>{actor}</strong>}
        {status ? <Badge tone="warn">{status}</Badge> : category === 'episodes' && <Badge tone="ok">参与召回</Badge>}
        <span className="console-text-source" title={sourceLabel(item.source)}>{source}</span>
        {item.recorded_at && <time dateTime={item.recorded_at}>{profileTime(item.recorded_at)}</time>}
      </span>
      <span className="console-text-excerpt">{summary}</span>
    </button>
    <div className="console-text-card-actions">
      {item.is_removed ? <Button size="sm" onClick={() => open('restore')}>恢复</Button> : <>
        <Button size="sm" variant={checked ? 'primary' : 'ghost'} title="选择此记忆，核对后批量永久移除"
          aria-pressed={checked} disabled={!removable(item) || toggle.isPending} onClick={() => check(!checked)}>
          {checked ? '已选' : '选择'}
        </Button>
        <span title={item.is_enabled ? '停用召回，保留正文，可随时恢复' : '恢复召回，重新使用这条记忆'}>
          <Switch aria-label="启用记忆" checked={item.is_enabled} disabled={toggle.isPending} onChange={() => toggle.mutate()} />
        </span>
        <IconButton size="sm" label="编辑记忆" icon="edit" disabled={toggle.isPending} onClick={() => open('correct')} />
        <IconButton size="sm" label="永久移除记忆" title={removalHint} icon="trash" disabled={toggle.isPending || !removable(item)} onClick={remove} />
      </>}
    </div>
    {toggle.error && <p role="alert">{toggle.error.message}</p>}
  </article>
}
