import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { usePageQuery } from '../../lib/pagination'
import { ApiError } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { useReadingPosition } from '../../ui/reading'
import {
  LoadingDots, Badge, Button, EmptyState, Field, Form, Grid, IconButton, Inline, Input, MediaAttributes, MediaBrowser, MediaCard,
  MediaGrid, Pager, RegionFeedback, SearchField, SearchForm, Select, Text, WorkbenchFeedback,
} from '../../ui'
import { ImageDetailDrawer, ImagePreview, itemOrigin, itemTitle } from './image-detail'
import {
  imageKey, imageLimit, imagePage, indexLabels, kindLabels, sourceLabels, stateLabels,
  type Filters, type ImageItem, type ImagePage, type View,
} from './image-memory-data'
import { profileTime } from './profile-data'

const modes = { assets: '按图片', occurrences: '按出现记录', catalog: '原图目录' } as const
const availability = { available: '有原图', missing: '缺少原图' }

export function ImageCard({ item, open, checking = false }: { checking?: boolean; item: ImageItem; open: () => void }) {
  return <MediaCard checking={checking} onOpen={open} title={itemTitle(item)} preview={<ImagePreview item={item} />}
    description={<>
      <MediaAttributes values={itemOrigin(item)} truncate={1} />
      <MediaAttributes values={[item.last_seen ? profileTime(item.last_seen) : '时间未知']} />
      <MediaAttributes values={[
        <Badge tone={item.state === 'active' ? 'ok' : 'warn'}>{stateLabels[item.state]}</Badge>,
        <Badge>{indexLabels[item.index_status]}</Badge>,
      ]} />
      <MediaAttributes values={[`${item.occurrences} 次出现`, `${item.observations} 条观察`, `${item.links} 条关联`]} />
    </>} />
}

function FilterFields({ value, edit, data }: {
  value: Filters; edit: (value: Filters) => void; data?: ImagePage
}) {
  function select(key: keyof Filters, title: string, choices: Record<string, string>) {
    const selected = value[key] || ''
    return <Field label={title}><Select value={selected}
      onChange={event => edit({ ...value, [key]: event.currentTarget.value || undefined })}
      options={[{ value: '', label: '全部' },
        ...(selected && !(selected in choices) ? [{ value: selected, label: '已选' + title }] : []),
        ...Object.entries(choices).map(([value, label]) => ({ value, label })),
      ]} /></Field>
  }
  const choices = (items: ImagePage['senders'] = []) => Object.fromEntries(items.map(row => [row.key, row.label]))
  return <Grid minItemWidth="10rem" gap="sm" id="image-memory-fields">
    {select('source', '图片来源', sourceLabels)}
    {select('kind', '图片类型', kindLabels)}
    {select('conversation', '会话', choices(data?.conversations))}
    {select('sender', '发送者', choices(data?.senders))}
    {select('availability', '原图可用性', availability)}
    {select('state', '记录状态', stateLabels)}
    <Field label="起始日期"><Input type="date" value={value.from_date || ''}
      onChange={event => edit({ ...value, from_date: event.currentTarget.value || undefined })} /></Field>
    <Field label="截止日期（不含）"><Input type="date" value={value.before_date || ''}
      onChange={event => edit({ ...value, before_date: event.currentTarget.value || undefined })} /></Field>
  </Grid>
}

export function ImageTotals({ data }: { data: ImagePage }) {
  const { counts } = data
  if (!data.total && data.write_enabled && data.recall_enabled) return null
  return <Inline gap="sm" role="status" aria-label="筛选结果">
    {data.total > 0 && <>
      <Badge>图片 {counts.assets}</Badge><Badge>出现 {counts.occurrences}</Badge>
      <Badge>观察 {counts.observations}</Badge><Badge>关联 {counts.links}</Badge>
    </>}
    {!data.write_enabled && <Badge tone="warn">自动写入已关闭</Badge>}
    {!data.recall_enabled && <Badge tone="warn">图片召回已关闭</Badge>}
  </Inline>
}

export function ImageDirectory({ catalog }: { catalog: (retry?: () => void) => ReactNode }) {
  const client = useQueryClient()
  const [mode, setMode] = useState<keyof typeof modes>('assets')
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState<Filters>({})
  const [draft, setDraft] = useState<Filters>({})
  const [expanded, setExpanded] = useState(false)
  const [selected, setSelected] = useState<string>()
  const [message, setMessage] = useState('')
  const grid = useRef<HTMLDivElement>(null)
  const view: View = mode === 'catalog' ? 'assets' : mode
  const queryKey = [...imageKey, 'list', view, filters, page] as const
  const { query, page: shownPage } = usePageQuery({
    queryKey, queryFn: ({ signal }) => imagePage(view, filters, page, signal),
    enabled: state => mode !== 'catalog' && !(state.state.error instanceof ApiError &&
      [401, 403, 503].includes(state.state.error.status)),
    gcTime: 0, staleTime: 0, retry: false, refetchOnWindowFocus: true,
  })
  const error = mode === 'catalog' ? null : query.error
  const denied = error instanceof ApiError && [401, 403].includes(error.status)
  const unavailable = error instanceof ApiError && error.status === 503
  useReadingPosition(grid, denied || unavailable || mode === 'catalog' ? undefined : JSON.stringify(queryKey))
  const data = error || mode === 'catalog' ? undefined : query.data
  const checking = query.isFetching || query.isPlaceholderData
  const pages = data && Math.max(1, Math.ceil(data.total / imageLimit))
  const current = data?.items.find(row => row.handle === selected)
  const filtered = Object.values(filters).some(Boolean)
  const invalidRange = draft.from_date && draft.before_date && draft.from_date >= draft.before_date

  useEffect(() => {
    if (!query.isPlaceholderData && pages && page > pages) setPage(pages)
    if (selected && !current) setSelected(undefined)
  }, [current, selected, page, pages, query.isPlaceholderData])

  useEffect(() => {
    if (denied) {
      setDraft({})
      setMessage('')
      client.removeQueries({ queryKey: imageKey, predicate: query => !query.getObserversCount() })
    }
  }, [client, denied])

  function move(next: number) {
    setPage(next)
    setMessage('')
    setSelected(undefined)
  }
  function search(value: Filters) {
    if (page === 1 && Object.keys({ ...value, ...filters }).every(key => value[key as keyof Filters] === filters[key as keyof Filters])) {
      void query.refetch()
    }
    setFilters(value)
    move(1)
    setExpanded(false)
  }
  function apply() {
    if (!invalidRange) search({ ...draft, q: draft.q?.trim() || undefined })
  }
  function refresh(notice: string) {
    setMessage(notice)
    setSelected(undefined)
    void client.invalidateQueries({ queryKey: queryKeys.pictures })
    void client.invalidateQueries({ queryKey: queryKeys.memoryFlow, refetchType: 'none' })
  }

  return <MediaBrowser label="图片列表">
    {!unavailable && <Inline gap="xs" role="group" aria-label="图片浏览方式">
      {(Object.keys(modes) as (keyof typeof modes)[]).map(key =>
        <Button key={key} size="sm" variant={mode === key ? 'primary' : 'default'}
          aria-pressed={mode === key} disabled={denied}
          onClick={() => { setMode(key); move(1) }}>{modes[key]}</Button>)}
    </Inline>}
    {mode === 'catalog' || unavailable ? catalog(unavailable ? () => void query.refetch() : undefined)
      : <>
        {!denied && <SearchForm label="查询图片记忆" onSubmit={apply}>
          <SearchField aria-label="搜索图片记忆" maxLength={256} value={draft.q ?? ''} placeholder="搜索图片观察或来源"
            onChange={event => setDraft({ ...draft, q: event.currentTarget.value })} />
          <Inline gap="xs" wrap={false}>
            <IconButton icon="search" variant="primary" type="submit" label="查询图片记忆" />
            <IconButton icon="filter" label="筛选" aria-expanded={expanded} aria-controls={expanded ? 'image-memory-fields' : undefined}
              onClick={() => setExpanded(!expanded)} />
            {(expanded || filtered) && <IconButton icon="reset" label="清除" onClick={() => { setDraft({}); search({}) }} />}
          </Inline>
        </SearchForm>}
        {!denied && expanded && <Form label="筛选图片" onSubmit={apply}>
          <FilterFields data={checking ? undefined : data} value={draft} edit={setDraft} />
          {invalidRange && <Text role="alert">截止日期须晚于起始日期。</Text>}
          <Inline justify="end">
            <IconButton icon="check" label="应用筛选" type="submit" variant="primary" disabled={!!invalidRange} />
          </Inline>
        </Form>}
        {data && <ImageTotals data={data} />}
        <WorkbenchFeedback>
          <RegionFeedback operation="读取图片记忆" phase={error ? 'error' : query.isFetching ? 'pending' : 'idle'}
            announcement={error ? 'alert' : 'status'}
            message={error?.message || (checking && data ? <LoadingDots inline label="正在核对图片权限…" /> : undefined)}
            action={error ? { label: '重试图片记忆', onClick: () => denied ? search({}) : void query.refetch() } : undefined} />
        </WorkbenchFeedback>
        <MediaGrid grid={grid} label="图片记忆结果" busy={query.isFetching}>
          {query.isPending && <LoadingDots label="正在读取图片记忆…" />}
          {data && !data.total && <EmptyState title={filtered ? '没有符合条件的图片记忆' : '还没有图片记忆'}
            description={filtered ? '清除筛选或调整日期范围后再试。' : '可以在原图目录查看已有图片。'} />}
          {data?.items.map(item => <ImageCard checking={checking} key={item.handle} item={item}
            open={() => { setMessage(''); setSelected(item.handle) }} />)}
        </MediaGrid>
        <Pager unknownPages={pages === undefined} page={shownPage} disabled={checking} totalPages={pages}
          jumpLabel="图片记忆分页" onPageChange={move} />
        {current && <ImageDetailDrawer key={current.handle} initial={current.handle} checkingList={checking}
          close={() => setSelected(undefined)} changed={refresh} />}
      </>}
    {!denied && message && <Text role="status">{message}</Text>}
  </MediaBrowser>
}
