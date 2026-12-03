import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import { useInitialReadWait } from '../../lib/wait'
import { ShellIcon } from '../../shell-icons'
import { browsePictures, pictureCapacity, pictureMedia, pictureQueryKey, pictureSizes, pictureSource,
  pictureStatus, pictureTitle, type PictureAvailability, type PictureEntry, type PictureSelection, type PictureSize } from './picture-data'
import './pictures.css'
import { MemoryPageHeader } from './memory-page'

const pictureIdentity = (item: PictureEntry) => `${item.kind ?? 'inbox'}-${item.id}`

function PictureImage({ item, full = false }: { item: PictureEntry; full?: boolean }) {
  const source = pictureMedia(item)
  const [failed, setFailed] = useState(false)
  if (!source || failed) return <span className="console-picture-placeholder">
    {source ? '原图暂不可用' : '原图未归档'}
  </span>
  return <img src={source} alt={full ? '原图' : ''} loading={full ? 'eager' : 'lazy'} onError={() => setFailed(true)} />
}

function PictureDetails({ item, close, similar }: {
  item: PictureEntry; close: () => void; similar: (id: number) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const source = pictureSource(item)
  const date = item.timestamp ? pictureTime(item.timestamp) : null
  return <dialog ref={dialog} className="console-picture-dialog" closedby="any"
    aria-labelledby="console-picture-title" onClose={close}>
    <header className="console-picture-dialog-head">
      <h3 id="console-picture-title">{pictureTitle(item)}</h3>
      <form method="dialog"><button type="submit" aria-label="关闭图片详情" autoFocus><ShellIcon name="close" /></button></form>
    </header>
    <div className="console-picture-dialog-body">
      <div className="console-picture-detail">
        {item.digest && <PictureImage key={item.digest} item={item} full />}
        {date && <p><strong>时间：</strong>{date}</p>}
        {source && <p><strong>来源：</strong>{source}</p>}
        {item.status && <p><strong>状态：</strong>{pictureStatus(item.status)}</p>}
        {!item.digest && <p><strong>原图：</strong>未归档</p>}
        {item.score !== undefined && <p><strong>相似度：</strong>{item.score.toFixed(3)}</p>}
        {item.kind === 'inbox' && item.score === undefined && <button type="button" className="console-picture-similar"
          onClick={() => similar(item.id)}>查找相似图片</button>}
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
  const [jump, setJump] = useState('')
  const [editing, setEditing] = useState<string>()
  const [selection, setSelection] = useState<PictureSelection>({ search: '', availability: '', page: 0, limit: 0, similarTo: null })
  const queryKey = [...pictureQueryKey, selection] as const
  const result = useQuery({ queryKey, queryFn: ({ signal }) => browsePictures(selection, signal), enabled: selection.limit > 0 })
  const denied = result.error instanceof ApiError && [401, 403].includes(result.error.status)
  const data = denied ? undefined : result.data
  const selected = data?.enabled ? data.items.find(item => pictureIdentity(item) === editing) : undefined
  const pages = data?.total === undefined ? null : Math.ceil(data.total / selection.limit)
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
      setSelection(current => current.limit === capacity ? current : { ...current, limit: capacity, page: 0 })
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
    setJump('')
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
          <input type="search" aria-label="搜索图片" maxLength={200} value={draft} placeholder="搜索描述、会话或附件"
            onChange={event => setDraft(event.currentTarget.value)} />
          <label>原图 <select aria-label="原图可用性" value={selection.availability} onChange={event => {
            select({ ...selection, search: draft.trim(), availability: event.currentTarget.value as PictureAvailability, page: 0 })
          }}>
            <option value="">全部</option><option value="archived">已归档</option><option value="reference">仅有引用</option>
          </select></label>
          <button type="submit" className="console-primary">查询</button>
        </form> : <button type="button" className="console-picture-reset" onClick={() => select({ ...selection, similarTo: null, page: 0 })}>返回图片列表</button>}
        <div className="console-picture-sizes" role="group" aria-label="缩略图大小">
          {(Object.keys(pictureSizes) as PictureSize[]).map((value, index) => <button key={value} type="button" aria-pressed={size === value}
            className={size === value ? 'console-primary' : undefined}
            onClick={() => setSize(value)}>{['小', '中', '大'][index]}</button>)}
        </div>
        {result.error && <div role="alert"><p>{result.error.message}</p><button type="button" onClick={() => void result.refetch()}>重新读取</button></div>}
        <div className="console-picture-grid" ref={grid} data-size={size} aria-label="图片结果" aria-busy={result.isFetching}>
          {result.isPending && <p role="status">正在读取图片…</p>}
          {data && !data.enabled && <p>此功能当前关闭。</p>}
          {data?.enabled && !data.items.length && <p>{selection.similarTo !== null ? '没有找到相似图片，试试换一张图片或放宽条件。'
            : selection.search || selection.availability ? '没有符合条件的图片，试试清空搜索或原图筛选。'
            : '还没有图片记忆。聊天中收到并归档图片后会显示在这里。'}</p>}
          {data?.enabled && data.items.map(item => <button key={pictureIdentity(item)} type="button" className="console-picture-tile"
            aria-label={pictureTitle(item)} aria-haspopup="dialog" onClick={() => setEditing(pictureIdentity(item))}>
            <PictureImage key={item.digest} item={item} /><span>{pictureTitle(item)}</span>
          </button>)}
        </div>
        {!denied && <form className="console-picture-pager" aria-label="图片分页" onSubmit={event => {
          event.preventDefault()
          if (pages !== null && /^\d+$/.test(jump.trim()) && Number(jump) >= 1 && Number(jump) <= pages) select({ ...selection, page: Number(jump) - 1 })
        }}>
          <button type="button" disabled={selection.page === 0} onClick={() => select({ ...selection, page: selection.page - 1 })}>上一页</button>
          <span role="status">第 {pages ? selection.page + 1 : 0} / {pages ?? 0} 页</span>
          <input type="text" inputMode="numeric" enterKeyHint="go" aria-label="跳转页码（输入后按回车）" placeholder="跳页"
            value={jump} disabled={pages === null || pages <= 1} pattern="[0-9]+" onChange={event => {
              const field = event.currentTarget
              const value = field.value
              field.setCustomValidity(pages !== null && value && (Number(value) < 1 || Number(value) > pages)
                ? `请输入 1 到 ${pages} 之间的页码。` : '')
              setJump(value)
            }} />
          <button type="button" disabled={pages === null || selection.page + 1 >= pages}
            onClick={() => select({ ...selection, page: selection.page + 1 })}>下一页</button>
        </form>}
      </div>
      {selected && <PictureDetails item={selected} close={() => setEditing(undefined)} similar={id => select({ ...selection, similarTo: id, page: 0 })} />}
    </section>
  </section>
}
