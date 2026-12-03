import { useCallback, useLayoutEffect, useRef, useState } from 'react'

import type { ConsoleLive } from '../../lib/console-live'
import { useInitialReadWait } from '../../lib/wait'
import { GraphCanvas } from './graph-canvas'
import { graphLabel, graphPageSize, graphSourceLabel, type GraphItem, type GraphSelection } from './graph-data'
import { GraphGrantManager } from './graph-grants'
import { useGraphReading } from './graph-reading'
import './graph.css'

function GraphDetail({ item, close, browse, open }: {
  item: GraphItem; close(): void; browse(source: string): void; open(source: string): void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  const endpoints = item.kind === 'entity' ? [item] : item.subject.source === item.object.source
    ? [item.subject] : [item.subject, item.object]
  return <dialog ref={dialog} className="console-graph-dialog" aria-labelledby="graph-detail-title" onClose={close}>
    <h2 id="graph-detail-title">关系图详情</h2>
    <dl>
      <dt>资料</dt><dd>{graphLabel(item)}</dd>
      <dt>来源</dt><dd>{graphSourceLabel(item.source)}</dd>
      {item.kind === 'relation' && <>
        <dt>起点来源</dt><dd>{graphSourceLabel(item.subject.source)}</dd>
        <dt>终点来源</dt><dd>{graphSourceLabel(item.object.source)}</dd>
      </>}
      {item.evidence.map((source, index) => <div key={`${source}:${index}`}><dt>证据来源</dt><dd>{graphSourceLabel(source)}</dd></div>)}
    </dl>
    <div className="console-graph-actions">
      {endpoints.map(node => <button type="button" key={node.source} onClick={() => browse(node.source)}>浏览 {node.name} 的一跳关系</button>)}
      {item.kind === 'relation' && endpoints.map((node, index) => <button type="button" key={node.source}
        onClick={() => open(node.source)}>查看{index === 0 ? '起点' : '终点'}实体：{node.name}</button>)}
      <button type="button" onClick={() => dialog.current?.close()}>关闭</button>
    </div>
  </dialog>
}

interface GraphViewProps {
  initialQuery?: string
  live?: ConsoleLive
  onReturnToText?: () => void
}

export default function GraphMemoryView({ initialQuery = '', live, onReturnToText }: GraphViewProps) {
  const [draft, setDraft] = useState(initialQuery)
  const [selection, setSelection] = useState<GraphSelection>({ query: initialQuery, anchor: null, offset: 0 })
  const [jump, setJump] = useState('')
  const [saving, setSaving] = useState(false)
  const resetAnchor = useCallback(() => {
    setDraft('')
    setJump('')
    setSelection({ query: '', anchor: null, offset: 0 })
  }, [])
  const clampOffset = useCallback((offset: number) => {
    setJump('')
    setSelection(current => ({ ...current, offset }))
  }, [])
  const reading = useGraphReading(selection, !saving, resetAnchor, clampOffset, live)
  const grantState = useCallback((pending: boolean) => {
    if (!pending) resetAnchor()
    setSaving(pending)
  }, [resetAnchor])
  const data = reading.snapshot?.data
  const pages = Math.ceil((data?.total ?? 0) / graphPageSize)
  const current = Math.floor(selection.offset / graphPageSize) + 1
  useInitialReadWait(Boolean(reading.loading), data !== undefined)
  const detailStatus = reading.error ?? (reading.detailLoading ? '正在读取关系图详情…' : reading.detailError)
  const countStatus = data?.covered ? `共 ${data.total} 项可见资料（当前查询）${data.items.length === 0
    ? selection.query ? ' 没有符合条件的图谱资料，试试清空搜索。' : ' 当前没有可见的图谱资料。' : ''}`
    : data ? '当前没有获准的图谱资料。' : ''

  function browse(anchor: string) {
    setDraft('')
    setJump('')
    setSelection({ query: '', anchor, offset: 0 })
  }

  function move(page: number) {
    setJump('')
    setSelection({ ...selection, offset: (page - 1) * graphPageSize })
  }

  return <section className="console-graph" aria-label="关系图">
    <GraphGrantManager onSaving={grantState} />
    <form className="console-graph-search" onSubmit={event => {
      event.preventDefault()
      setJump('')
      setSelection({ ...selection, query: draft.trim(), offset: 0 })
    }}>
      <input type="search" value={draft} maxLength={200} placeholder="实体名或关系谓词" aria-label="搜索关系图"
        onChange={event => setDraft(event.currentTarget.value)} />
      <button type="button" onClick={() => setSelection({ ...selection })} disabled={reading.loading || saving}>刷新</button>
      {selection.anchor && <button type="button" onClick={resetAnchor}>返回全部图谱</button>}
      {onReturnToText && <button type="button" onClick={onReturnToText}>返回文字记录</button>}
      <button type="submit" className="console-primary">查询</button>
    </form>
    <span className="console-graph-status console-graph-count" role="status">{countStatus}</span>
    <span className="console-graph-status" role="status">{reading.error || reading.detailError ? <span role="alert">{detailStatus}</span> : detailStatus || null}</span>
    {data?.covered && data.items.length > 0 && <div className="console-graph-layout">
      <GraphCanvas items={data.items} open={reading.open} />
      <section className="console-graph-directory" aria-labelledby="graph-list-title">
        <h3 id="graph-list-title">当前页图谱列表</h3>
        <div className="console-graph-list" role="region" aria-label="当前页图谱列表" tabIndex={0}>
          {data.items.map(item => <button type="button" key={item.source} onClick={() => reading.open(item.source)}
            aria-label={`${graphLabel(item)} · 来源：${graphSourceLabel(item.source)}`} title={`${graphLabel(item)} · 来源：${graphSourceLabel(item.source)}`}>
            <span className="console-graph-label"><span className="console-graph-item-title">{graphLabel(item)}</span>
              <span className="console-graph-meta">{item.kind === 'relation' ? '关系' : '实体'}</span></span>
          </button>)}
        </div>
        <form className="console-graph-pager" aria-label="关系图分页" onSubmit={event => {
          event.preventDefault()
          const page = Number(jump)
          if (Number.isInteger(page) && page >= 1 && page <= pages) move(page)
        }}>
          <button type="button" disabled={current <= 1} onClick={() => move(current - 1)}>上一页</button>
          <span role="status">第 {current} / {pages} 页</span>
          <input type="text" inputMode="numeric" enterKeyHint="go" aria-label="跳转页码（输入后按回车）"
            placeholder="跳页" value={jump} disabled={pages <= 1}
            onChange={event => setJump(event.currentTarget.value)} />
          <button type="button" disabled={data.next_offset === null} onClick={() => move(current + 1)}>下一页</button>
        </form>
      </section>
    </div>}
    {reading.detail && <GraphDetail key={reading.detail.source} item={reading.detail} close={reading.close} browse={browse} open={reading.open} />}
  </section>
}
