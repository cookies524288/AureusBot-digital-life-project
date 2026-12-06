import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { useLearningSearchParams } from '../learning-search'
import { deleteSpace, expressionKey, getBuildProgress, getClusters, getMembers, getQuality, getSpaces,
  previewQuality, saveQuality, type Cluster, type QualityAction, type QualityFilters } from './expression-api'
import { useExpressionRefresh } from './expression-data'

const qualityNames = { source: 'expressionQualitySource', status: 'expressionQualityStatus', start: 'expressionQualityStart', end: 'expressionQualityEnd', page: 'expressionQualityPage' } as const
export function readExpressionPage(value: string | null) {
  const page = Number(value)
  return Number.isSafeInteger(page) && page > 0 && page <= 1_000_000 ? page : 1
}

export function useExpressionQuality() {
  const [params, update] = useLearningSearchParams()
  const filters: QualityFilters = { page: readExpressionPage(params.get(qualityNames.page)),
    source: params.get(qualityNames.source) ?? '', status: params.get(qualityNames.status) ?? '',
    start: params.get(qualityNames.start) ?? '', end: params.get(qualityNames.end) ?? '',
  }
  const refresh = useExpressionRefresh()
  const list = useQuery({ queryKey: [...expressionKey, 'quality', filters], queryFn: ({ signal }) => getQuality(filters, signal) })
  const preview = useMutation({ mutationFn: async ({ id, action }: { id: number; action: QualityAction }) => ({ action, data: await previewQuality(id, action) }) })
  const write = useMutation({ mutationFn: ({ action, data }: NonNullable<typeof preview.data>) => saveQuality(data.id, action, data.version),
    onSuccess: () => { preview.reset(); return refresh() },
  })
  const move = (change: Partial<QualityFilters>) => update(search => {
    for (const [key, value] of Object.entries({ page: 1, ...change })) {
      const name = qualityNames[key as keyof QualityFilters]
      if (value === '') search.delete(name)
      else search.set(name, String(value))
    }
  })
  return { filters, move, list, preview, write }
}

export const clusterKey = (item: Cluster) => `${item.embedding_profile_marker}:${item.cluster_id}`
export function useExpressionClusters() {
  const [params, update] = useLearningSearchParams()
  const search = params.get('expressionClusterSearch') ?? ''
  const selection = params.get('expressionClusterSelection') ?? ''
  const page = readExpressionPage(params.get('expressionClusterPage'))
  const memberPage = readExpressionPage(params.get('expressionMemberPage'))
  const clusters = useQuery({ queryKey: [...expressionKey, 'clusters', search, page], queryFn: ({ signal }) => getClusters(search, page, signal) })
  const active = clusters.data?.clusters.find(cluster => clusterKey(cluster) === selection) ?? clusters.data?.clusters[0]
  const activeKey = active ? clusterKey(active) : ''
  const member = useQuery({ queryKey: [...expressionKey, 'members', activeKey, memberPage], queryFn: ({ signal }) => getMembers(active!, memberPage, signal), enabled: !!active })
  const move = (key: string, value: string) => update(next => {
    if (value) next.set(key, value)
    else next.delete(key)
    if (key !== 'expressionMemberPage') next.delete('expressionMemberPage')
    if (key === 'expressionClusterSearch') {
      next.delete('expressionClusterPage')
      next.delete('expressionClusterSelection')
    }
  })
  return { search, page, memberPage, active, activeKey, move, clusters, member }
}

const refreshIntervalMs = 30_000
export function useExpressionVectors() {
  const [open, setOpen] = useState(false)
  const refresh = useExpressionRefresh()
  const spaces = useQuery({ queryKey: [...expressionKey, 'vector-spaces'], queryFn: ({ signal }) => getSpaces(signal), enabled: open, refetchInterval: refreshIntervalMs })
  const progress = useQuery({ queryKey: [...expressionKey, 'vector-progress'], queryFn: ({ signal }) => getBuildProgress(signal), enabled: open, refetchInterval: refreshIntervalMs })
  const remove = useMutation({ mutationFn: deleteSpace, onSuccess: refresh })
  return { open, setOpen, spaces, progress, remove }
}
