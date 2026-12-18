import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { Button, IconButton, Field, ScrollEdge, SearchField, Select } from '../../ui'
import { ApiError } from '../../lib/api'
import { useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
import { browsePictures, pictureCapacity, pictureIdentity, pictureIndexStatus, pictureMedia, pictureQueryKey, pictureSizes, pictureSource,
  pictureStatus, pictureTitle, type PictureAvailability, type PictureEntry, type PictureSelection, type PictureSize } from './picture-data'
import './pictures.css'
import { MemoryPageHeader } from './memory-page'

function PictureImage({ item, full = false }: { item: PictureEntry; full?: boolean }) {
  const source = full || item.digest ? pictureMedia(item) : undefined
  const [failed, setFailed] = useState(false)
  if (!source || failed) return <span className="console-picture-placeholder">
    {source ? '原图暂不可用' : '仅有引用'}
  </span>
  return <img src={source} alt={full ? '原图' : ''} loading={full ? 'eager' : 'lazy'} onError={() => setFailed(true)} />
}

function PictureDetails({ item, close, similar }: {
  item: PictureEntry; close: () => void; similar: (id: number) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const source = pictureSource(item)
  const caption = item.conversation && item.text !== item.conversation ? item.text : undefined
  const status = pictureIndexStatus(item)
  const id = item.id
  const date = item.timestamp ? pictureTime(item.timestamp) : null
  return <dialog ref={dialog} className="ui-drawer console-picture-dialog" closedby="any"
    aria-labelledby="console-picture-title" onClose={close}>
    <header className="ui-dialog-head console-picture-dialog-head">
      <h3 id="console-picture-title">{caption ? '图片详情' : pictureTitle(item)}</h3>
      <form method="dialog"><Button type="submit" iconOnly aria-label="关闭图片详情" autoFocus><ShellIcon name="close" /></Button></form>
    </header>
    <div className="ui-dialog-body console-picture-dialog-body">
      <div className="console-picture-detail">
        {item.digest && <PictureImage key={item.digest} item={item} full />}
        {caption && <p><strong>图片说明：</strong>{caption}</p>}
        {date && <p><strong>时间：</strong>{date}</p>}
        {source && <p><strong>来源：</strong>{source}</p>}
        {item.status && <p><strong>状态：</strong>{pictureStatus(item.status)}</p>}
        {!item.digest && <p><strong>归档状态：</strong>仅有引用</p>}
        {item.score !== undefined && <p><strong>相似度：</strong>{item.score.toFixed(3)}</p>}
        {status && <p><strong>相似图片：</strong>{status}</p>}
        {!status && item.kind === 'inbox' && id != null && item.score === undefined &&
          <Button type="button" className="console-picture-similar" onClick={() => similar(id)}>查找相似图片</Button>}
      </div>
    </div>
  </dialog>
}

function pictureTime(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const minutes = String(date.getMinutes()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  return `${date.getMonth() + 1}月${date.getDate()}日 ${hours}:${minutes}`
}

export default function PictureMemoryView() {
  const client = useQueryClient()
  const grid = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<PictureSize>('medium')
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState<string>()
  const [selection, setSelection] = useState<PictureSelection>({ search: '', availability: '', page: 0, limit: 0, similarTo: null })
  const queryKey = [...pictureQueryKey, selection] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browsePictures(selection, signal), enabled: selection.limit > 0 })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  const selected = data?.enabled ? data.items.find(item => pictureIdentity(item) === editing) : undefined
  const pages = data?.total === undefined ? null : Math.ceil(data.total / selection.limit)
  const showPager = !denied && data?.enabled === true && pages !== null && pages > 0
  useInitialReadWait(result.isFetching, data !== undefined)

  useEffect(() => {
    if (editing !== undefined && !selected) setEditing(undefined)
  }, [editing, selected])

  useEffect(() => {
    const element = grid.current
    if (!element) return
    const measure = () => {
      const style = getComputedStyle(element)
      const capacity = pictureCapacity(element.clientWidth, element.clientHeight, pictureSizes[size], parseFloat(style.rowGap))
      // 异步 ResizeObserver 只同步每页容量，不重置用户当前页码；越界由下方 pages 监听处理。
      setSelection(current => current.limit === capacity ? current : { ...current, limit: capacity })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    measure()
    return () => observer.disconnect()
  }, [size])

  useEffect(() => {
    if (!denied) return
    setEditing(undefined)
    const active = client.getQueryCache().find({ queryKey, exact: true })
    client.removeQueries({ queryKey: pictureQueryKey, predicate: query => query !== active })
  }, [client, denied, result.error])

  useEffect(() => {
    if (pages !== null && selection.page > 0 && selection.page >= pages) {
      setSelection(current => ({ ...current, page: Math.max(0, pages - 1) }))
    }
  }, [pages, selection.page])

  function select(next: PictureSelection) {
    setEditing(undefined)
    if (grid.current) grid.current.scrollTop = 0
    if (JSON.stringify(next) === JSON.stringify(selection)) void result.refetch()
    else setSelection(next)
  }

  return <section className="console-memory-home console-memory-subpage" aria-labelledby="console-pictures-heading">
    <MemoryPageHeader current="pictures" subtitle="图片记忆" />
    <section className="console-memory-panel" aria-labelledby="console-pictures-heading">
      <header className="memory-section-head"><div>
        <h3 id="console-pictures-heading">图片列表</h3>
        <p>按描述、会话或附件查找已归档的图片；点开卡片查看原图与来源。</p>
      </div></header>
      <div className="console-pictures">
        {selection.similarTo === null ? <form className="console-picture-search" onSubmit={event => {
          event.preventDefault()
          select({ ...selection, search: draft.trim(), page: 0 })
        }}>
          <SearchField className="memory-search" aria-label="搜索图片" maxLength={200} value={draft} placeholder="搜索描述、会话或附件"
            onChange={event => setDraft(event.currentTarget.value)} />
          <Field label="原图" className="memory-picture-source"><Select aria-label="原图可用性" value={selection.availability} onChange={event => {
            select({ ...selection, search: draft.trim(), availability: event.currentTarget.value as PictureAvailability, page: 0 })
          }}>
            <option value="">全部</option><option value="archived">已归档</option><option value="reference">仅有引用</option>
          </Select></Field>
          <IconButton type="submit" variant="primary" icon="search" label="查询图片记忆" />
        </form> : <Button type="button" className="console-picture-reset" onClick={() => select({ ...selection, similarTo: null, page: 0 })}>返回图片列表</Button>}
        <div className="console-picture-sizes" role="group" aria-label="缩略图大小">
          {(Object.keys(pictureSizes) as PictureSize[]).map((value, index) => <Button key={value} type="button" aria-pressed={size === value}
            variant={size === value ? 'primary' : 'default'}
            onClick={() => setSize(value)}>{['小', '中', '大'][index]}</Button>)}
        </div>
        {result.error && <div role="alert"><p>{result.error.message}</p><Button type="button" onClick={() => void result.refetch()}>重新读取</Button></div>}
        <ScrollEdge fill className="console-picture-viewport"><div className="console-picture-grid" ref={grid} data-size={size} aria-label="图片结果" aria-busy={result.isFetching}>
          {result.isPending && <p role="status">正在读取图片…</p>}
          {data && !data.enabled && <p>此功能当前关闭。</p>}
          {data?.enabled && !data.items.length && <EmptyState
            title={selection.similarTo !== null ? '没有找到相似图片' : selection.search || selection.availability ? '没有符合条件的图片' : '还没有图片记忆'}
            description={selection.similarTo !== null ? '试试换一张图片或放宽条件。' : selection.search || selection.availability ? '试试清空搜索或原图筛选。' : '聊天中收到并归档图片后会显示在这里。'}
          />}
          {data?.enabled && data.items.map(item => <Button key={pictureIdentity(item)} type="button" className="console-picture-tile"
            aria-label={pictureTitle(item)} aria-haspopup="dialog" onClick={() => setEditing(pictureIdentity(item))}>
            <PictureImage key={item.digest} item={item} /><span>{pictureTitle(item)}</span>
          </Button>)}
        </div></ScrollEdge>
        {selection.similarTo === null && <div className="console-picture-pagination" inert={!showPager}>
          {/* 查询切换期间保留分页区域的高度，避免网格容量反复改变查询。 */}
          <Pager
            jumpLabel="图片记忆分页"
            className="console-picture-pager"
            page={selection.page + 1}
            totalPages={showPager ? pages : 1}
            hasPrev={selection.page > 0}
            hasNext={showPager && selection.page + 1 < pages}
            onPageChange={page => select({ ...selection, page: page - 1 })}
          />
        </div>}
      </div>
      {selected && <PictureDetails key={pictureIdentity(selected)} item={selected} close={() => setEditing(undefined)}
        similar={id => select({ ...selection, similarTo: id, page: 0 })} />}
    </section>
  </section>
}
