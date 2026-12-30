import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import {
  LoadingDots, Button, Drawer, EmptyState, Facts, IconButton, Inline, MediaCanvas, MediaCard, MediaGrid,
  MediaImage, MediaPager, Pager, RegionFeedback, SearchField, SearchForm, Select, Stack, Text, WorkbenchFeedback, type MediaSize,
} from '../../ui'
import { useMediaLayout } from '../../ui/MediaGrid'
import { usePageQuery } from '../../lib/pagination'
import { ApiError } from '../../lib/api'
import { mediaOrigins } from '../inbox/inbox-data'
import { browsePictures, pictureIdentity, pictureIndexStatus, pictureMedia, pictureQueryKey, pictureSource,
  pictureStatus, pictureTitle, type PictureAvailability, type PictureEntry, type PictureSelection } from './picture-data'
import { MemoryPanel } from './memory-page'
import { useReadingPosition } from '../../ui/reading'
import { ImageDirectory } from './image-directory'

function PictureImage({ item, full = false }: { item: PictureEntry; full?: boolean }) {
  const source = full || item.digest ? pictureMedia(item) : undefined
  const [failed, setFailed] = useState(false)
  if (!source || failed) return source ? '原图暂不可用' : '仅有引用'
  return full ? <MediaCanvas src={source} label="原图" onError={() => setFailed(true)} />
    : <MediaImage src={source} alt="" onError={() => setFailed(true)} />
}

function PictureDetails({ item, close, similar }: {
  item: PictureEntry; close: () => void; similar: (id: number) => void;
}) {
  const source = pictureSource(item)
  const caption = item.origin || (item.conversation && item.text !== item.conversation) ? item.text : undefined
  const status = pictureIndexStatus(item)
  const id = item.id
  const date = item.timestamp ? pictureTime(item.timestamp) : null
  return <Drawer open title={caption ? '图片详情' : pictureTitle(item)} onOpenChange={close}
    headerAction={<IconButton icon="close" label="关闭图片详情" autoFocus onClick={close} />}>
    <Stack>
      {item.digest && <PictureImage key={item.digest} item={item} full />}
      <Facts items={[
        { label: mediaOrigins[item.origin ?? 'legacy'], value: caption },
        { label: '时间', value: date },
        { label: '来源', value: source && <Text preserve>{source}</Text> },
        { label: '状态', value: item.status && pictureStatus(item.status) },
        { label: '归档状态', value: !item.digest ? '仅有引用' : undefined },
        { label: '相似度', value: item.score?.toFixed(3) },
        { label: '相似图片', value: status },
      ]} />
      {item.score !== undefined && <Text>画面相似，无法据此确认是同一张图片。</Text>}
      {!status && item.kind === 'inbox' && id != null && item.score === undefined &&
        <IconButton icon="search" label="查找相似图片" onClick={() => similar(id)} />}
    </Stack>
  </Drawer>
}

function pictureTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const minutes = String(date.getMinutes()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  return `${date.getMonth() + 1}月${date.getDate()}日 ${hours}:${minutes}`
}

export default function PictureMemoryView() {
  return <MemoryPanel title="图片记忆">
    <ImageDirectory catalog={retry => <PictureCatalog retry={retry} />} />
  </MemoryPanel>
}

function PictureCatalog({ retry }: { retry?: () => void }) {
  const client = useQueryClient()
  const grid = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<MediaSize>('medium')
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState<string>()
  const [selection, setSelection] = useState<PictureSelection>({ search: '', availability: '', page: 0, limit: 0, similarTo: null })
  const queryKey = [...pictureQueryKey, selection] as const
  const { query: result, page: shownPage } = usePageQuery({ queryKey, queryFn: ({ signal }) => browsePictures(selection, signal), enabled: selection.limit > 0 })
  const denied = result.error instanceof ApiError && [401, 403, 404, 503].includes(result.error.status)
  useReadingPosition(grid, denied || !selection.limit ? undefined : JSON.stringify(queryKey))
  const loading = result.isPending || result.isPlaceholderData
  const data = denied ? undefined : result.data
  const selected = data?.enabled ? data.items.find(item => pictureIdentity(item) === editing) : undefined
  const pages = data?.total === undefined ? null : Math.ceil(data.total / selection.limit)
  const showPager = !denied && data?.enabled === true && pages !== null && pages > 0

  useEffect(() => {
    if (editing !== undefined && !selected) setEditing(undefined)
  }, [editing, selected])

  useMediaLayout(grid, true, size, ({ capacity }) => {
    setSelection(current => current.limit === capacity ? current : { ...current, limit: capacity })
  })

  useEffect(() => {
    if (!denied) return
    setEditing(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: pictureQueryKey, type: 'inactive', predicate: query => query !== active })
  }, [client, denied, result.error])

  useEffect(() => {
    if (!result.isPlaceholderData && pages !== null && selection.page > 0 && selection.page >= pages) {
      setSelection(current => ({ ...current, page: Math.max(0, pages - 1) }))
    }
  }, [pages, selection.page, result.isPlaceholderData])

  function select(next: PictureSelection) {
    setEditing(undefined)
    if (JSON.stringify(next) === JSON.stringify(selection)) void result.refetch()
    else setSelection(next)
  }

  return <>
    <SearchForm label="查询原图" onSubmit={() => {
      if (selection.similarTo === null) select({ ...selection, search: draft.trim(), page: 0 })
    }}>
      {selection.similarTo === null ? <>
        <SearchField aria-label="搜索图片" maxLength={200} value={draft} placeholder="搜索描述、会话或附件"
          onChange={event => setDraft(event.currentTarget.value)} />
        <IconButton type="submit" variant="primary" icon="search" label="查询图片记忆" />
        <Select aria-label="原图可用性" value={selection.availability} onChange={event => {
          select({ ...selection, search: draft.trim(), availability: event.currentTarget.value as PictureAvailability, page: 0 })
        }} options={[
          { value: '', label: '全部图片' }, { value: 'archived', label: '原图已归档' }, { value: 'reference', label: '仅有引用' },
        ]} />
      </> : <IconButton icon="chevronLeft" label="返回图片列表" onClick={() => select({ ...selection, similarTo: null, page: 0 })} />}
      {retry && <Inline gap="xs">仅原图目录
        <IconButton icon="refresh" size="sm" onClick={retry} title="图片记忆服务未连接，点击重试"
          label="图片记忆未连接，重试图片记忆" />
      </Inline>}
      <Inline gap="xs" role="group" aria-label="缩略图大小">
        缩略图
        {(['small', 'medium', 'large'] as const).map((value, index) => <Button key={value} aria-pressed={size === value}
          variant={size === value ? 'primary' : 'default'} onClick={() => setSize(value)}>{['小', '中', '大'][index]}</Button>)}
      </Inline>
    </SearchForm>
    <WorkbenchFeedback>
      <RegionFeedback operation="读取原图目录" phase={result.error ? 'error' : loading ? 'pending' : 'idle'}
        announcement={result.error ? 'alert' : 'status'}
        message={result.error?.message || (result.isPlaceholderData ? <LoadingDots inline label="正在读取图片…" /> : '')}
        action={result.error ? { label: '重新读取', onClick: () => void result.refetch() } : undefined} />
    </WorkbenchFeedback>
    <MediaGrid grid={grid} size={size} label="图片结果" busy={result.isFetching}>
      {result.isPending && <LoadingDots label="正在读取图片…" />}
      {data && !data.enabled && <Text>此功能当前关闭。</Text>}
      {data?.enabled && !data.items.length && <EmptyState
        title={selection.similarTo !== null ? '没有找到相似图片' : selection.search || selection.availability ? '没有符合条件的图片' : '还没有图片记忆'}
        description={selection.similarTo !== null ? '试试换一张图片。' : selection.search || selection.availability ? '清空搜索或原图筛选后再试。' : undefined}
      />}
      {data?.enabled && data.items.map(item => <MediaCard key={pictureIdentity(item)}
        disabled={result.isPlaceholderData} title={pictureTitle(item)} preview={<PictureImage key={item.digest} item={item} />}
        onOpen={() => setEditing(pictureIdentity(item))} />)}
    </MediaGrid>
    {selection.similarTo === null && <MediaPager visible={showPager}>
      <Pager jumpLabel="图片记忆分页" page={shownPage + 1} disabled={result.isPlaceholderData} totalPages={showPager ? pages : 1}
        hasPrev={shownPage > 0} hasNext={showPager && shownPage + 1 < pages}
        onPageChange={page => select({ ...selection, page: page - 1 })} />
    </MediaPager>}
    {selected && <PictureDetails key={pictureIdentity(selected)} item={selected} close={() => setEditing(undefined)}
      similar={id => select({ ...selection, similarTo: id, page: 0 })} />}
  </>
}
