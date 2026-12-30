import { LoadingDots, Badge, Board, Button, Inline, CardHeading, Dialog, EmptyState, Facts, FixedToolbar, IconButton,
  Pager, RegionFeedback, SearchField, Stack, Text } from '../../ui'
import { SearchForm } from '../../ui/Forms'
import { useCallback, useRef, useState } from 'react'
import { useReadingPosition } from '../../ui/reading'

import type { ConsoleLive } from '../../lib/console-live'
import { GraphCanvas } from './graph-canvas'
import { graphLabel, graphPageSize, graphSourceLabel, type GraphItem, type GraphSelection } from './graph-data'
import { useGraphReading } from './graph-reading'

function GraphDetail({ item, close, browse, open }: {
  item: GraphItem; close(): void; browse(source: string): void; open(source: string): void
}) {
  const endpoints = item.kind === 'entity' ? [item] : item.subject.source === item.object.source
    ? [item.subject] : [item.subject, item.object]
  const sourceText = (source: string) => <Text preserve>{graphSourceLabel(source)}</Text>
  return <Dialog open title="关系图详情" bodyLabel="图谱资料" onOpenChange={close}
    headerAction={<IconButton icon="close" label="关闭详情" onClick={close} />}>
    <Stack>
      <Facts items={[
        { label: item.kind === 'entity' ? '实体' : '关系', value: graphLabel(item) },
        { label: '来源', value: sourceText(item.source) },
        { label: '起点来源', value: item.kind === 'relation' ? sourceText(item.subject.source) : null },
        { label: '终点来源', value: item.kind === 'relation' ? sourceText(item.object.source) : null },
        ...item.evidence.map(source => ({ label: '证据来源', value: sourceText(source) })),
      ]} />
      {endpoints.map((node, index) => <CardHeading key={node.source} level={4} title={node.name} actions={
        <Inline gap="xs" wrap={false}>
          <IconButton icon="graph" label={`浏览 ${node.name} 的一跳关系`} onClick={() => browse(node.source)} />
          {item.kind === 'relation' && <IconButton icon="eye" label={`查看${index === 0 ? '起点' : '终点'}实体：${node.name}`}
            onClick={() => open(node.source)} />}
        </Inline>
      } />)}
    </Stack>
  </Dialog>
}

interface GraphViewProps {
  initialQuery?: string
  live?: ConsoleLive
  onReturnToText?: () => void
}

export default function GraphMemoryView({ initialQuery = '', live, onReturnToText }: GraphViewProps) {
  const [draft, setDraft] = useState(initialQuery)
  const [selection, setSelection] = useState<GraphSelection>({ query: initialQuery, anchor: null, offset: 0 })
  const resetAnchor = useCallback(() => {
    setDraft('')
    setSelection({ query: '', anchor: null, offset: 0 })
  }, [])
  const clampOffset = useCallback((offset: number) => {
    setSelection(current => ({ ...current, offset }))
  }, [])
  const reading = useGraphReading(selection, resetAnchor, clampOffset, live)
  const data = reading.snapshot?.data
  const list = useRef<HTMLDivElement>(null)
  useReadingPosition(list, data?.covered && data.items.length ? JSON.stringify(['graph', selection]) : undefined)
  const pages = Math.ceil((data?.total ?? 0) / graphPageSize)
  const current = Math.floor(selection.offset / graphPageSize) + 1
  const detailStatus = reading.error ?? (reading.detailLoading ? <LoadingDots inline label="正在读取关系图详情…" /> : reading.detailError)
  const countStatus = data?.covered ? `共 ${data.total} 项可见资料`
    : data ? '当前没有获准的图谱资料。' : ''

  function browse(anchor: string) {
    setDraft('')
    setSelection({ query: '', anchor, offset: 0 })
  }

  function move(page: number) {
    setSelection({ ...selection, offset: (page - 1) * graphPageSize })
  }

  return <Stack>
    <SearchForm label="关系图" onSubmit={() => setSelection({ ...selection, query: draft.trim(), offset: 0 })}>
      <SearchField value={draft} maxLength={200} placeholder="搜索实体名称或关系" aria-label="搜索关系图"
        onChange={event => setDraft(event.currentTarget.value)} />
      <Inline gap="xs" wrap={false}>
        <IconButton type="submit" variant="primary" icon="search" label="查询关系图" />
        <IconButton icon="refresh" label="刷新关系图" onClick={reading.refresh} disabled={reading.loading} />
        {selection.anchor && <IconButton icon="reset" label="返回全部图谱" onClick={resetAnchor} />}
        {onReturnToText && <IconButton icon="chevronLeft" label="返回文字记忆" onClick={onReturnToText} />}
      </Inline>
    </SearchForm>
    <RegionFeedback compact operation="图谱" announcement={reading.error || reading.detailError ? 'alert' : 'status'}
      phase={reading.error || reading.detailError ? 'error' : reading.loading || reading.detailLoading ? 'pending' : 'idle'}
      message={detailStatus || countStatus} />
    {reading.loading && !data && <LoadingDots label="正在读取关系图…" />}
    {data?.covered && data.items.length === 0 && <EmptyState title={selection.query ? '没有符合条件的图谱资料' : '当前没有可见的图谱资料'} />}
    {data?.covered && data.items.length > 0 && <Board>
      <GraphCanvas items={data.items} open={reading.open} />
      <FixedToolbar label="当前页图谱列表" bodyRef={list} toolbar={<CardHeading title="当前页图谱列表" />}
        footer={<Pager page={current} totalPages={pages} hasPrev={current > 1}
          hasNext={data.next_offset !== null} onPageChange={move} />}>
        <Stack gap="xs">
          {data.items.map(item => <Button key={item.source} onClick={() => reading.open(item.source)}
            aria-label={graphLabel(item) + ' 来源 ' + graphSourceLabel(item.source)} aria-haspopup="dialog">
            {graphLabel(item)}
            <Badge>{item.kind === 'relation' ? '关系' : '实体'}</Badge>
          </Button>)}
        </Stack>
      </FixedToolbar>
    </Board>}
    {reading.detail && <GraphDetail item={reading.detail} close={reading.close} browse={browse} open={reading.open} />}
  </Stack>
}
