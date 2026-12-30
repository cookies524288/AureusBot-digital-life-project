import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { LoadingDots, Badge, Button, ButtonGroup, ButtonLabel, Checkbox, ConfirmDialog, FixedToolbar, IconButton, Inline, ListRow, RecordList,
  RegionFeedback, SearchField, Select, Stack, Switch, Text, Timestamp, WorkbenchFeedback } from '../../ui'
import { SearchForm } from '../../ui/Forms'
import { useReadingPosition } from '../../ui/reading'
import { PreviewCard, PreviewList } from '../../ui/PreviewCard'
import { usePageQuery } from '../../lib/pagination'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { focusAfterRouteEntrance } from '../../lib/route-focus'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { profileTime } from './profile-data'
import { TextEditor, type TextEditorTarget } from './text-editor'
import {
  browseText, categories, factHash, memoryId, permanentlyRemove, readableText, removable, removalHint, recallScopes, sourceLabel, textCatalogKey, textMemoryKey,
  memoryLabel, textPageSize, writeMemory,
  type TextMemory, type TextSelection,
} from './text-data'

export { TEXT_MEMORY_PATH } from './paths'

const initialSelection: TextSelection = { search: '', category: '', scope: 'enabled', page: 0 }
const categoryTones = { paragraphs: 'accent', episodes: 'danger', fact_claims: 'ok' } as const

export default function TextMemoryView({ focusSearch = true, openGraph }: {
  focusSearch?: boolean; openGraph?: (search: string) => void
}) {
  const client = useQueryClient()
  const searchInput = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [draft, setDraft] = useState('')
  const [selection, setSelection] = useState(initialSelection)
  const [target, setTarget] = useState<TextEditorTarget>()
  const [checked, setChecked] = useState<TextMemory[]>([])
  const [confirmation, setConfirmation] = useState<TextMemory[]>([])
  const [toggleFailure, setToggleFailure] = useState('')
  const [receipt, setReceipt] = useState('')
  const queryKey = [...textCatalogKey, selection] as const
  const { query: result, page: shownPage } = usePageQuery({ queryKey, queryFn: ({ signal }) => browseText(selection, signal) })
  const denied = result.error instanceof ApiError && [401, 403, 404, 409, 503].includes(result.error.status)
  useReadingPosition(list, denied ? undefined : JSON.stringify(queryKey))
  const loading = result.isPending || result.isPlaceholderData
  const data = denied ? undefined : result.data
  const items = data?.enabled ? data.items : []
  const legacy = data?.enabled && data.has_legacy_removals
  const visible = (item: TextMemory) => items.some(row =>
    memoryId(row) === memoryId(item) && row.removal_version === item.removal_version)
  const selected = checked.filter(visible)
  const current = !result.isPlaceholderData && target && items.find(item => memoryId(item) === target.id)
  const pages = Math.ceil((data?.total ?? 0) / textPageSize)
  const pendingSearch = draft.trim() !== selection.search
  const filtered = selection.search || selection.category || selection.scope !== initialSelection.scope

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
    if (!data || result.isPlaceholderData) return
    if (selection.scope === 'removed' && !legacy) {
      setSelection(previous => ({ ...previous, scope: 'all', page: 0 }))
      return
    }
    if (!selection.page || selection.page < pages) return
    setSelection(previous => ({ ...previous, page: Math.max(0, pages - 1) }))
  }, [data, legacy, pages, selection.page, selection.scope, result.isPlaceholderData])

  function select(next: TextSelection) {
    setTarget(undefined)
    setChecked([])
    setConfirmation([])
    setReceipt('')
    setToggleFailure('')
    if (Object.keys(next).every(key => next[key as keyof TextSelection] === selection[key as keyof TextSelection])) {
      void result.refetch()
    } else setSelection(next)
  }

  function search(changes: Partial<TextSelection> = {}) {
    select({ ...selection, search: draft.trim(), page: 0, ...changes })
  }

  async function changed(message?: string) {
    setChecked([])
    if (message) { setReceipt(message); setToggleFailure('') }
    await Promise.all([
      client.invalidateQueries({ queryKey: textMemoryKey }),
      client.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' }),
    ])
  }
  const toolbar = <Stack gap="xs">
    <SearchForm label="筛选文字记忆" onSubmit={() => search()}>
      <SearchField ref={searchInput} value={draft} aria-label="搜索文字记忆" maxLength={200}
        placeholder="搜索文字记忆" onChange={event => setDraft(event.currentTarget.value)} />
      <Select aria-label="记忆类型" value={selection.category}
        options={[{ value: '', label: '全部类型' }, ...Object.entries(categories).map(([value, label]) => ({ value, label }))]}
        onChange={event => search({ category: event.currentTarget.value as TextSelection['category'] })} />
      <Inline role="group" aria-label="文字查询操作" gap="xs" wrap={false}>
        <IconButton type="submit" variant="primary" icon="search" label="查询文字记忆" />
        <IconButton icon="refresh" label="刷新文字记忆" disabled={result.isFetching} onClick={() => select(selection)} />
        <IconButton icon="reset" label="重置" disabled={!draft && !filtered && !selection.page} onClick={() => {
          setDraft('')
          select(initialSelection)
        }} />
      </Inline>
    </SearchForm>
    <Inline gap="xs" justify="between">
      <ButtonGroup aria-label="召回状态">
        {Object.entries(recallScopes).filter(([scope]) => scope !== 'removed' || legacy).map(([scope, label]) => <Button key={scope}
          variant={selection.scope === scope ? 'primary' : 'ghost'} aria-pressed={selection.scope === scope}
          onClick={() => search({ scope: scope as TextSelection['scope'] })}>{label}</Button>)}
      </ButtonGroup>
      {selection.scope !== 'removed' && <Inline gap="xs" wrap={false}>
        <IconButton icon="trash" label={selected.length ? `永久移除所选 ${selected.length} 条` : '永久移除所选'}
          title={removalHint} disabled={!selected.length || result.isPlaceholderData} onClick={() => setConfirmation(selected)} />
        <ButtonLabel reserve={[`已选 ${textPageSize} 条`]}>已选 {selected.length} 条</ButtonLabel>
      </Inline>}
      {data?.enabled && <Inline gap="xs" role="status">
        <Badge tone="accent">当前 {data.total} 条</Badge>
        {!selection.category && Object.entries(categories).map(([key, label]) => {
          const count = data.counts[key as keyof typeof categories]
          return count == null ? null : <Badge key={key}>{label} {count}</Badge>
        })}
      </Inline>}
    </Inline>
    {legacy && selection.scope === 'removed' && <Text>旧版停用记录可恢复原有启停设置。永久移除后无法恢复。</Text>}
    <WorkbenchFeedback>
      <RegionFeedback compact operation="文字记忆" announcement={result.error || toggleFailure ? 'alert' : 'status'}
        phase={result.error ? data ? 'stale' : 'error' : toggleFailure ? 'error' : loading ? 'pending' : receipt ? 'success' : 'idle'}
        message={[toggleFailure || receipt, result.error?.message,
          pendingSearch && (selection.search ? '仍显示“' + selection.search + '”的结果' : '关键词尚未查询')].filter(Boolean).join(' ') || (result.isPlaceholderData && <LoadingDots inline label="正在读取文字记忆…" />)}
        action={result.error ? { label: '重新读取', pending: result.isFetching, onClick: () => void result.refetch() } : undefined} />
    </WorkbenchFeedback>
  </Stack>
  const paging = (result.isPending || (data?.enabled && pages > 0)) && <Pager unknownPages={result.isPending} jumpLabel="文字记忆分页"
    page={shownPage + 1} disabled={result.isPlaceholderData} totalPages={pages} hasPrev={shownPage > 0} hasNext={data?.next_offset != null}
    onPageChange={page => select({ ...selection, page: page - 1 })} />
  return <>
    <FixedToolbar label="文字记忆结果" toolbar={toolbar} fill bodyRef={list} busy={result.isFetching} footer={paging}>
      {result.isPending && <LoadingDots label="正在读取文字记忆…" />}
      {data && !data.enabled && <Text>长期记忆功能当前关闭。</Text>}
      {data?.enabled && !data.total && <EmptyState title="没有符合条件的文字记忆" />}
      {!!items.length && <PreviewList label="文字记忆" cards>
        {items.map((item, index) => <TextCard disabled={result.isPlaceholderData} key={memoryId(item)} item={item} changed={changed} failed={setToggleFailure}
          position={shownPage * textPageSize + index + 1}
          checked={selected.some(row => memoryId(row) === memoryId(item))} remove={() => setConfirmation([item])}
          check={value => setChecked(previous => {
            const others = previous.filter(row => visible(row) && memoryId(row) !== memoryId(item))
            return value ? [...others, item] : others
          })}
          open={action => { setReceipt(''); setTarget({ id: memoryId(item), action }) }} />)}
      </PreviewList>}
    </FixedToolbar>
    {!denied && current && target && <TextEditor key={target.id} action={target.action} item={current} openGraph={openGraph}
      remove={() => { setTarget(undefined); setConfirmation([current]) }}
      close={() => setTarget(undefined)} changed={changed} />}
    {confirmation.length > 0 && !denied && <RemovalDialog items={confirmation}
      stale={result.isPlaceholderData || !confirmation.every(visible)} close={() => setConfirmation([])} changed={message => {
        if (message) client.removeQueries({ queryKey: textMemoryKey, type: 'inactive' })
        return changed(message)
      }} />}
  </>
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
    message={stale ? <Text role="alert">所选记忆已变化，请重新核对。</Text> : <Stack gap="sm">
      <Text>{removalHint}只想停止召回，请使用停用开关。</Text>
      <Text>保留原始聊天、时间线和操作记录。同一来源不会重新生成这些记忆。</Text>
      {items.some(item => item.kind === 'summary') && <Text>包含所选事实的会话摘要也将移除，其他事实保留。</Text>}
      <RecordList label="待移除的记忆">{items.map(item => <ListRow key={memoryId(item)}>
        <Badge>{categories[item.labels[0]]}</Badge>
        <Text preserve>{readableText(item.text, item.labels[0]) || sourceLabel(item.source)}</Text>
      </ListRow>)}</RecordList>
      {mutation.error && <Text role="alert">{mutation.error.message}</Text>}
    </Stack>} />
}

function TextCard({ item, position, open, changed, failed, checked, check, remove, disabled }: {
  position: number
  disabled: boolean
  failed: (message: string) => void
  checked: boolean; check: (value: boolean) => void; remove: () => void
  item: TextMemory; open: (action: TextEditorTarget['action']) => void; changed: (message?: string) => Promise<void>
}) {
  const toggle = useMutation({
    mutationFn: () => writeMemory(item, item.is_enabled ? 'disable' : 'enable', new AbortController().signal),
    onSuccess: () => changed(item.is_enabled ? '记忆已停用' : '记忆已启用'),
    onError: error => { failed(error.message); return changed() },
  })
  const category = item.labels[0]
  const fact = category === 'fact_claims'
  const type = memoryLabel(item)
  const actor = fact && factHash(item.actor_label?.trim()) ? null : item.actor_label
  const summary = readableText(item.text, category) || (fact && item.status === 'superseded' ? '已更正的事实' : '暂无正文')
  const source = item.source?.instance ?? (item.lived_episode ? '时间线' : '本地经历')
  const status = item.is_removed ? '旧版停用' : !item.is_enabled ? '已停用' : !item.is_recallable ? '未参与召回' : ''
  return <PreviewCard aria-haspopup="dialog" title={actor || undefined}
    disabled={disabled || toggle.isPending} onOpen={() => open('detail')} body={summary}
    badges={<>
      <Badge tone={categoryTones[category]} data-type={category}>{type}</Badge>
      {status ? <Badge tone="warn">{status}</Badge> : category === 'episodes' && <Badge tone="ok">参与召回</Badge>}
    </>}
    details={<>
      <Badge title={sourceLabel(item.source)} truncate>{source}</Badge>
      {item.recorded_at && <Timestamp value={item.recorded_at} label={profileTime(item.recorded_at)} />}
    </>}
    actions={<Inline gap="xs" justify="end">
      {item.is_removed ? <IconButton icon="undo" label="恢复" size="sm" disabled={disabled} onClick={() => open('restore')} /> : <>
        <Checkbox hideLabel label={`选择第 ${position} 条记忆`} title="选中后可核对并批量永久移除"
          checked={checked} disabled={disabled || !removable(item) || toggle.isPending} onCheckedChange={check} />
        <Switch aria-label="启用记忆" checked={item.is_enabled} disabled={disabled || toggle.isPending}
          title={item.is_enabled ? '停用后保留正文，可随时恢复召回' : '恢复这条记忆的召回'}
          onChange={() => toggle.mutate()} />
        <IconButton size="sm" label="编辑记忆" icon="edit" disabled={disabled || toggle.isPending} onClick={() => open('correct')} />
        <IconButton size="sm" label="永久移除记忆" title={removalHint} icon="trash" disabled={disabled || toggle.isPending || !removable(item)} onClick={remove} />
      </>}
    </Inline>} />
}
