import type { QueryClient } from '@tanstack/react-query'

import { isAccessDenied } from './inbox-data'

const activityRefreshDelay = 200

export function activityAccessError(...failures: unknown[]) {
  return failures.find(isAccessDenied)
}

export function activityKeys(identity: string) {
  return [['inbox', 'activity', identity], ['inbox', 'live-round', identity]] as const
}

export function createActivityRefresh(client: QueryClient, identity: string) {
  const keys = activityKeys(identity)
  const dirty = new Set<string>()
  let timer: ReturnType<typeof setTimeout> | undefined

  function schedule() {
    if (timer !== undefined || !dirty.size || document.hidden || !navigator.onLine) return
    timer = setTimeout(() => {
      timer = undefined
      if (document.hidden || !navigator.onLine) return
      for (const queryKey of keys) {
        const query = client.getQueryCache().find({ queryKey })
        if (!query || !dirty.has(query.queryHash) || query.state.fetchStatus !== 'idle') continue
        dirty.delete(query.queryHash)
        if (query.isActive() && !isAccessDenied(query.state.error)) {
          void client.refetchQueries({ queryKey, exact: true, type: 'active' }, { cancelRefetch: false })
        }
      }
    }, activityRefreshDelay)
  }

  function refresh() {
    for (const queryKey of keys) {
      const query = client.getQueryCache().find({ queryKey })
      if (!query || isAccessDenied(query.state.error)) continue
      if (query.isActive()) dirty.add(query.queryHash)
      void client.invalidateQueries({ queryKey, exact: true, refetchType: 'none' })
    }
    schedule()
  }

  const unsubscribe = client.getQueryCache().subscribe(event => {
    const { query } = event
    if (!dirty.has(query.queryHash)) return
    if (event.type === 'removed' || (event.type === 'updated' && isAccessDenied(query.state.error))) {
      dirty.delete(query.queryHash)
    } else if (event.type === 'updated' && query.state.fetchStatus === 'idle') {
      schedule()
    }
  })
  document.addEventListener('visibilitychange', schedule)
  window.addEventListener('online', schedule)
  return { refresh, stop() {
    clearTimeout(timer)
    dirty.clear()
    unsubscribe()
    document.removeEventListener('visibilitychange', schedule)
    window.removeEventListener('online', schedule)
  } }
}
