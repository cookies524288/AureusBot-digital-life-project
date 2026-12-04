import type { QueryClient, QueryKey } from '@tanstack/react-query'

import { ApiError } from './api'
import { queryKeys } from './query'
import type { LiveEvent } from './ws'

const REFRESH_DELAY_MS = 250
const REFRESH_MAX_WAIT_MS = 2_000

const memoryKeys: readonly QueryKey[] = [
  queryKeys.profiles,
  queryKeys.pictures,
  queryKeys.textMemory,
  queryKeys.memoryFlow,
  queryKeys.memoryOperations,
]

const consoleSectionKeys = new Map<string, readonly QueryKey[]>([
  ['power', [queryKeys.overview, queryKeys.monitor]],
  ['config', [queryKeys.config, queryKeys.overview]],
  ['models', [queryKeys.models, queryKeys.overview]],
  ['organs', [queryKeys.organs, queryKeys.overview]],
  ['keys', [queryKeys.keys, queryKeys.models, queryKeys.overview]],
  ['persona', [queryKeys.persona, queryKeys.overview]],
  ['prompts', [queryKeys.prompts, queryKeys.overview]],
  ['people', [queryKeys.people, queryKeys.profiles, queryKeys.overview]],
  ['plugins', [queryKeys.plugins, queryKeys.overview]],
  ['recall_tuning', [queryKeys.config, queryKeys.overview]],
])

const topicKeys = new Map<string, readonly QueryKey[]>([
  ['timeline', [queryKeys.timeline, queryKeys.overview]],
  ['inbox', [[...queryKeys.timeline, 'overview-recent'], queryKeys.inbox]],
  ['round', [queryKeys.overview]],
  ['resources', memoryKeys],
  ['resync', [queryKeys.timeline, queryKeys.overview, queryKeys.inbox, queryKeys.monitor,
    queryKeys.config, queryKeys.models, queryKeys.organs, queryKeys.keys, queryKeys.persona,
    queryKeys.prompts, queryKeys.people, queryKeys.plugins, ...memoryKeys]],
])

const LEARNING_RESOURCES = new Set(['language', 'expression', 'emoji'])

function resolveEventKeys(event: LiveEvent): readonly QueryKey[] | undefined {
  if (event.topic === 'console') {
    const section = event.data && typeof event.data === 'object' ? (event.data as { section?: unknown }).section : undefined
    return typeof section === 'string' ? consoleSectionKeys.get(section) : undefined
  }
  if (event.topic === 'resources') {
    const resource = event.data && typeof event.data === 'object' ? (event.data as { resource?: unknown }).resource : undefined
    // 语言/表达/表情包资源变更只通知学习工作台，避免冲掉主控制台记忆页与图谱弹窗。
    if (typeof resource === 'string' && LEARNING_RESOURCES.has(resource)) {
      if (typeof window !== 'undefined' && typeof CustomEvent !== 'undefined') {
        window.dispatchEvent(new CustomEvent('aureus-learning-refresh', { detail: { resource } }))
      }
      return undefined
    }
    return memoryKeys
  }
  return topicKeys.get(event.topic)
}

export function createLiveQueryUpdates(client: QueryClient) {
  const changed = new Map<string, QueryKey>()
  const changedDuringRead = new Set<string>()
  let timer: ReturnType<typeof setTimeout> | undefined
  let started: number | undefined

  function schedule() {
    if (document.hidden) return
    clearTimeout(timer)
    const now = performance.now()
    started ??= now
    timer = setTimeout(flush, Math.min(REFRESH_DELAY_MS, Math.max(0, started + REFRESH_MAX_WAIT_MS - now)))
  }

  function flush() {
    clearTimeout(timer)
    timer = undefined
    started = undefined
    if (document.hidden) return
    for (const queryKey of changed.values()) {
      void client.refetchQueries({
        queryKey, type: 'active', predicate: query => query.state.isInvalidated && query.state.fetchStatus === 'idle'
          && !(query.state.error instanceof ApiError && [401, 403].includes(query.state.error.status)),
      }, { cancelRefetch: false })
    }
    changed.clear()
  }

  function onEvent(event: LiveEvent) {
    const keys = resolveEventKeys(event)
    if (!keys) return
    for (const queryKey of keys) {
      for (const query of client.getQueryCache().findAll({ queryKey })) {
        if (query.state.fetchStatus === 'fetching') changedDuringRead.add(query.queryHash)
      }
      void client.invalidateQueries({ queryKey, refetchType: 'none' })
      changed.set(JSON.stringify(queryKey), queryKey)
    }
    schedule()
  }

  const unsubscribe = client.getQueryCache().subscribe(event => {
    const { query } = event
    if (event.type === 'removed' || (event.type === 'updated' && event.action.type === 'error')) {
      changedDuringRead.delete(query.queryHash)
    } else if (event.type === 'updated' && event.action.type === 'success' && changedDuringRead.delete(query.queryHash)) {
      void client.invalidateQueries({ queryKey: query.queryKey, exact: true, refetchType: 'none' })
      changed.set(JSON.stringify(query.queryKey), query.queryKey)
      schedule()
    }
  })

  const onVisibility = () => { if (changed.size) flush() }
  document.addEventListener('visibilitychange', onVisibility)
  return {
    onEvent,
    stop() {
      clearTimeout(timer)
      unsubscribe()
      document.removeEventListener('visibilitychange', onVisibility)
    },
  }
}
