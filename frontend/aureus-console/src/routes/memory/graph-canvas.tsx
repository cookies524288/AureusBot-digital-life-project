import { lazy, Suspense, useMemo } from 'react'

import { LoadingDots } from '../../ui'
import type { NetworkItem } from '../../ui/network-layout'
import { graphLabel, type GraphItem } from './graph-data'

const Network = lazy(() => import('../../ui/Network').then(module => ({ default: module.Network })))

function node(item: { source: string; name: string }) {
  return { id: item.source, name: item.name }
}

export function GraphCanvas({ items, open }: { items: GraphItem[]; open(source: string): void }) {
  const drawing = useMemo(() => items.map((item): NetworkItem => item.kind === 'entity' ? node(item) : {
    id: item.source, name: item.predicate, from: node(item.subject), to: node(item.object), label: graphLabel(item),
  }), [items])
  return <Suspense fallback={<LoadingDots label="正在加载关系图…" />}>
    <Network label="当前页关系图" items={drawing} onOpen={open} />
  </Suspense>
}
