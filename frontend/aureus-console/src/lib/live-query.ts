import type { QueryClient, QueryKey } from '@tanstack/react-query'

import { ApiError } from './api'
import { coverageKeys, learningResourceKeys, queryKeys } from './query'
import { THEME_PACK_QUERY_KEY } from './theme-pack'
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

const modelKeys = [queryKeys.models, queryKeys.organs, coverageKeys.emoji, queryKeys.prompts, queryKeys.overview]

const consoleSectionKeys = new Map<string, readonly QueryKey[]>([
  ['power', [queryKeys.overview, queryKeys.monitor]],
  ['config', [queryKeys.config, queryKeys.qzoneStatus, queryKeys.overview, queryKeys.models]],
  ['theme-packs', [THEME_PACK_QUERY_KEY]],
  ['models', modelKeys],
  ['organs', modelKeys],
  ['keys', [queryKeys.keys, queryKeys.models, queryKeys.overview]],
  ['persona', [queryKeys.persona, queryKeys.overview]],
  ['prompts', [queryKeys.prompts, queryKeys.overview]],
  ['people', [queryKeys.people, queryKeys.profiles, queryKeys.overview]],
  ['plugins', [queryKeys.plugins, queryKeys.overview]],
  ['memos', [queryKeys.overview, queryKeys.monitor]],
  ['recall_tuning', [queryKeys.config, queryKeys.overview]],
])

const inboxKeys = [[...queryKeys.timeline, 'overview-recent'], queryKeys.inbox, [...queryKeys.overview, 'snapshot'], [...queryKeys.monitor, 'pseudo-cli']]
const languageKeys = [learningResourceKeys.jargon, learningResourceKeys.expression]
const sessionKeys = [...inboxKeys, queryKeys.sessionSettings, ...languageKeys]

const timelineKeys = [queryKeys.timeline, queryKeys.overview, [...queryKeys.monitor, 'pseudo-cli']]
const topicKeys = new Map<string, readonly QueryKey[]>([
  ['timeline', timelineKeys],
  ['inbox', inboxKeys],
  ['round', [queryKeys.overview, [...queryKeys.monitor, 'status'], [...queryKeys.monitor, 'pseudo-cli']]],
  ['viewport', [[...queryKeys.monitor, 'pseudo-cli']]],
  ['resources', memoryKeys],
  ['resync', [queryKeys.timeline, queryKeys.overview, queryKeys.inbox, queryKeys.sessionSettings, queryKeys.monitor,
    queryKeys.config, queryKeys.qzoneStatus, THEME_PACK_QUERY_KEY, queryKeys.models, queryKeys.organs, queryKeys.keys, queryKeys.persona,
    queryKeys.prompts, queryKeys.people, queryKeys.plugins, queryKeys.learning, ...memoryKeys]],
])

const learningEventKeys = new Map<string, readonly QueryKey[]>([
  ['language', languageKeys],
  ['expression', [learningResourceKeys.expression]],
  ['emoji', [learningResourceKeys.emoji, coverageKeys.organs]],
])

function resolveEventKeys(event: LiveEvent): readonly QueryKey[] | undefined {
  if (event.topic === 'timeline') {
    const type = (event.data as { event_type?: unknown } | undefined)?.event_type
    if (type === 'qzone_action' || type === 'qzone_feed_read') {
      return [...timelineKeys, queryKeys.qqStatus, queryKeys.qzoneStatus]
    }
  }
  if (event.topic === 'inbox' && (event.data as { session_settings?: unknown } | undefined)?.session_settings === true) {
    return sessionKeys
  }
  if (event.topic === 'console') {
    const section = event.data && typeof event.data === 'object' ? (event.data as { section?: unknown }).section : undefined
    return typeof section === 'string' ? consoleSectionKeys.get(section) : undefined
  }
  if (event.topic === 'resources') {
    const resource = event.data && typeof event.data === 'object' ? (event.data as { resource?: unknown }).resource : undefined
    // 学习资源更新精确失效工作台查询，保持主控制台记忆页与图谱弹窗的原有刷新范围。
    return typeof resource === 'string' ? learningEventKeys.get(resource) ?? memoryKeys : memoryKeys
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
    if (keys === modelKeys || event.topic === 'resync') {
      // A response from the previous model generation must never populate a new snapshot.
      for (const queryKey of Object.values(coverageKeys)) {
        for (const query of client.getQueryCache().findAll({ queryKey, type: 'active' })) {
          if (query.state.error instanceof ApiError && [401, 403].includes(query.state.error.status)) continue
          changedDuringRead.delete(query.queryHash)
          query.reset()
        }
      }
    }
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
