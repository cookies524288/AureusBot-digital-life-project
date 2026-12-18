import { Button, IconButton, Input, ScrollEdge } from '../../ui'
import { useCallback, useLayoutEffect, useRef, useState } from 'react'

import type { ConsoleLive } from '../../lib/console-live'
import { useInitialReadWait } from '../../lib/wait'
import { EmptyState } from '../../ui/EmptyState'
import { Pager } from '../../ui/Pager'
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
  return <dialog closedby="any" ref={dialog} className="ui-dialog console-graph-dialog" aria-labelledby="graph-detail-title" onClose={close}>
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
      {endpoints.map(node => <Button type="button" key={node.source} onClick={() => browse(node.source)}>浏览 {node.name} 的一跳关系</Button>)}
      {item.kind === 'relation' && endpoints.map((node, index) => <Button type="button" key={node.source}
        onClick={() => open(node.source)}>查看{index === 0 ? '起点' : '终点'}实体：{node.name}</Button>)}
      <IconButton icon="close" label="关闭详情" onClick={() => dialog.current?.close()} />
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
  const [saving, setSaving] = useState(false)
  const resetAnchor = useCallback(() => {
    setDraft('')
    setSelection({ query: '', anchor: null, offset: 0 })
  }, [])
  const clampOffset = useCallback((offset: number) => {
    setSelection(current => ({ ...current, offset }))
  }, [])
  const reading = useGraphReading(selection, !saving, resetAnchor, clampOffset, live)
  const grantState = useCallback((pending: boolean, changed = false) => {
    if (!pending && changed) resetAnchor()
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
    setSelection({ query: '', anchor, offset: 0 })
  }

  function move(page: number) {
    setSelection({ ...selection, offset: (page - 1) * graphPageSize })
  }

  return <section className="console-graph" aria-label="关系图">
    <GraphGrantManager onSaving={grantState} />
    <form className="console-graph-search" onSubmit={event => {
      event.preventDefault()
      setSelection({ ...selection, query: draft.trim(), offset: 0 })
    }}>
      <Input type="search" value={draft} maxLength={200} placeholder="实体名或关系谓词" aria-label="搜索关系图"
        onChange={event => setDraft(event.currentTarget.value)} />
      <IconButton icon="refresh" label="刷新关系图" onClick={() => setSelection({ ...selection })} disabled={reading.loading || saving} />
      {selection.anchor && <Button type="button" onClick={resetAnchor}>返回全部图谱</Button>}
      {onReturnToText && <Button type="button" onClick={onReturnToText}>返回文字记忆</Button>}
      <IconButton type="submit" variant="primary" icon="search" label="查询关系图" />
    </form>
    <span className="console-graph-status console-graph-count" role="status">{countStatus}</span>
    <span className="console-graph-status" role="status">{reading.error || reading.detailError ? <span role="alert">{detailStatus}</span> : detailStatus || null}</span>
    {data?.covered && data.items.length === 0 && <EmptyState
      title={selection.query ? '没有符合条件的图谱资料' : '当前没有可见的图谱资料'}
      description={selection.query ? '试试清空搜索词后重新查询。' : '在私聊积累记忆或调整图谱展示授权后会显示在这里。'}
    />}
    {data?.covered && data.items.length > 0 && <div className="console-graph-layout">
      <GraphCanvas items={data.items} open={reading.open} />
      <section className="console-graph-directory" aria-labelledby="graph-list-title">
        <h3 id="graph-list-title">当前页图谱列表</h3>
        <ScrollEdge><div className="console-graph-list" role="region" aria-label="当前页图谱列表" tabIndex={0}>
          {data.items.map(item => <Button type="button" key={item.source} onClick={() => reading.open(item.source)}
            aria-label={`${graphLabel(item)} · 来源：${graphSourceLabel(item.source)}`} title={`${graphLabel(item)} · 来源：${graphSourceLabel(item.source)}`}>
            <span className="console-graph-label"><span className="console-graph-item-title">{graphLabel(item)}</span>
              <span className="console-graph-meta">{item.kind === 'relation' ? '关系' : '实体'}</span></span>
          </Button>)}
        </div></ScrollEdge>
        <Pager
          className="console-graph-pager"
          page={current}
          totalPages={pages}
          hasPrev={current > 1}
          hasNext={data.next_offset !== null}
          onPageChange={move}
        />
      </section>
    </div>}
    {reading.detail && <GraphDetail key={reading.detail.source} item={reading.detail} close={reading.close} browse={browse} open={reading.open} />}
  </section>
}
