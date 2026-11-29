import type { QueryClient, QueryKey } from '@tanstack/react-query'

import { ApiError } from './api'
import { queryKeys } from './query'
import type { LiveEvent } from './ws'

const REFRESH_DELAY_MS = 250
const REFRESH_MAX_WAIT_MS = 2_000

const topicKeys = new Map<string, readonly QueryKey[]>([
  ['timeline', [queryKeys.timeline, queryKeys.overview]],
  ['inbox', [[...queryKeys.timeline, 'overview-recent']]],
  ['round', [queryKeys.overview]],
  ['resources', [queryKeys.profiles, queryKeys.pictures, queryKeys.textMemory, queryKeys.memoryFlow, queryKeys.memoryOperations]],
  ['resync', [queryKeys.timeline, queryKeys.overview, queryKeys.profiles, queryKeys.pictures, queryKeys.textMemory,
    queryKeys.memoryFlow, queryKeys.memoryOperations]],
])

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
    const keys = topicKeys.get(event.topic)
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
