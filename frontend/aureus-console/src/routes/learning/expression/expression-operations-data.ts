import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { usePageQuery } from '../../../lib/pagination'
import { useLearningSearchParams } from '../learning-search'
import { clusterSize, deleteSpace, expressionKey, getBuildProgress, getClusters, getMembers, getQuality, getSpaces,
  memberSize, previewQuality, saveQuality, type Cluster, type QualityAction, type QualityFilters } from './expression-api'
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
  const { query: list, page: shownPage } = usePageQuery({ queryKey: [...expressionKey, 'quality', filters], queryFn: ({ signal }) => getQuality(filters, signal) })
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
  return { filters, move, list, shownPage, preview, write }
}

export const clusterKey = (item: Cluster) => `${item.embedding_profile_marker}:${item.cluster_id}`
const clusterSearchDelayMs = 300

export function useExpressionClusters() {
  const [params, update] = useLearningSearchParams()
  const search = (params.get('expressionClusterSearch') ?? '').slice(0, 200)
  const [settledSearch, setSettledSearch] = useState(search)
  const typing = search !== settledSearch
  useEffect(() => {
    if (!typing) return
    const timer = window.setTimeout(() => setSettledSearch(search), clusterSearchDelayMs)
    return () => window.clearTimeout(timer)
  }, [search, typing])
  const multiOnly = params.get('expressionClusterMulti') === 'true'
  const selection = params.get('expressionClusterSelection') ?? ''
  const memberTarget = readExpressionPage(params.get('expressionMemberPage'))
  const [previous, setPrevious] = useState({ selection, memberTarget })
  const page = readExpressionPage(params.get('expressionClusterPage'))
  const { query: clusters, page: shownPage } = usePageQuery({ queryKey: [...expressionKey, 'clusters', search, multiOnly, page],
    enabled: !typing,
    queryFn: ({ signal }) => getClusters(search, multiOnly, page, signal),
  })
  const listing = !typing && clusters.isSuccess ? clusters.data : undefined
  // Changing cluster pages also resets the URL's selection. Keep its old detail paired with the old list.
  if (!clusters.isPlaceholderData && (selection !== previous.selection || memberTarget !== previous.memberTarget)) {
    setPrevious({ selection, memberTarget })
  }
  const selected = clusters.isPlaceholderData ? previous.selection : selection
  const active = listing?.clusters.find(cluster => clusterKey(cluster) === selected) ?? listing?.clusters[0]
  const activeKey = active ? clusterKey(active) : ''
  const memberPage = active && selected === activeKey
    ? Math.min(clusters.isPlaceholderData ? previous.memberTarget : memberTarget, Math.ceil(active.size / memberSize)) : 1
  const lastPage = listing && Math.max(1, Math.ceil(listing.total_clusters / clusterSize))
  useEffect(() => {
    if (!lastPage || page <= lastPage || clusters.isFetching) return
    update(next => {
      next.set('expressionClusterPage', String(lastPage))
      next.delete('expressionClusterSelection')
      next.delete('expressionMemberPage')
    }, true)
  }, [page, lastPage, clusters.isFetching, update])
  const { query: member, page: shownMemberPage } = usePageQuery({ queryKey: [...expressionKey, 'members', activeKey, memberPage], queryFn: ({ signal }) => getMembers(active!, memberPage, signal), enabled: !!active && !clusters.isPlaceholderData, meta: { clearOnNotFound: true } })
  const move = (key: string, value: string) => update(next => {
    if (value) next.set(key, value)
    else next.delete(key)
    if (key !== 'expressionMemberPage') next.delete('expressionMemberPage')
    if (key === 'expressionMemberPage') next.set('expressionClusterSelection', activeKey)
    if (key === 'expressionClusterPage') next.delete('expressionClusterSelection')
    if (key === 'expressionClusterSearch' || key === 'expressionClusterMulti') {
      next.delete('expressionClusterPage')
      next.delete('expressionClusterSelection')
    }
  }, key === 'expressionClusterSearch')
  return { search, typing, multiOnly, page: shownPage, memberPage: shownMemberPage, active, activeKey, move, clusters, listing, member }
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
