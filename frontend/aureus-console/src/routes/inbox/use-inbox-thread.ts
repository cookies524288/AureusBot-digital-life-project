import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { apiData } from '../../lib/api'
import type { ConsoleLive } from '../../lib/console-live'
import { runActiveRequest, useInitialReadWait } from '../../lib/wait'
import { initialThreadKeys, initialThreadOptions, isAccessDenied, mediaChanges, mergeLatest, mergeOlder, removeConversationQueries, threadChanges, threadPagePath } from './inbox-data'
import type { ConversationEntry, InitialThread, ThreadPage } from './inbox-data'

const refreshDelay = 180
const maximumDelay = 2000
const warmLifetime = 60_000

export function useInboxThread(entry: ConversationEntry, live: ConsoleLive) {
  const client = useQueryClient()
  const options = initialThreadOptions(entry)
  const query = useQuery(options)
  const key = options.queryKey
  const identity = key[2]
  const [error, setError] = useState<unknown>(null)
  const [denied, setDenied] = useState(false)
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [olderFailed, setOlderFailed] = useState(false)
  const [mediaRevision, setMediaRevision] = useState(0)
  const epoch = useRef(0)
  const oldRequest = useRef<AbortController>(null)
  const liveRequest = useRef<AbortController>(null)
  const warmed = useRef(new Map<string, { page: ThreadPage; expiry: number }>())
  const warmRequest = useRef<AbortController>(null)
  const accessDenied = denied || isAccessDenied(query.error)
  const data = accessDenied ? undefined : query.data
  useInitialReadWait(query.isFetching, data !== undefined)

  const interrupt = useCallback(() => {
    epoch.current += 1
    oldRequest.current?.abort(); oldRequest.current = null
    warmRequest.current?.abort(); warmRequest.current = null
    warmed.current.clear()
    liveRequest.current?.abort(); liveRequest.current = null
  }, [])
  useEffect(() => interrupt, [interrupt])

  const rejectAccess = useCallback((reason: unknown) => {
    interrupt()
    setDenied(true)
    setError(reason)
    setLoadingOlder(false)
    const currentKey = [...initialThreadKeys, identity]
    const original = client.getQueryCache().find({ queryKey: currentKey, exact: true })
    removeConversationQueries(client, identity, false)
    void client.cancelQueries({ queryKey: currentKey, exact: true }).then(() => {
      if (original && original === client.getQueryCache().find({ queryKey: currentKey, exact: true })) {
        original.setState({ data: undefined, dataUpdatedAt: 0, status: 'error', error: reason as Error })
      }
    })
  }, [client, identity, interrupt])

  useEffect(() => {
    if (isAccessDenied(query.error) && !denied) rejectAccess(query.error)
  }, [query.error, denied, rejectAccess])

  async function readOlder(beforeCommit: () => void) {
    if (!data?.older || oldRequest.current || query.isFetching) return
    const controller = new AbortController()
    const generation = epoch.current
    const original = client.getQueryCache().find({ queryKey: key, exact: true })
    if (!original) return
    const path = threadPagePath(entry, data.older)
    const cached = warmed.current.get(path)
    warmed.current.delete(path)
    oldRequest.current = controller
    setLoadingOlder(true)
    setOlderFailed(false)
    setError(null)
    try {
      const page = cached && cached.expiry > performance.now() ? cached.page :
        await runActiveRequest(() => apiData<ThreadPage>(path, { signal: controller.signal }))
      const current = client.getQueryData<InitialThread>(key)
      if (generation !== epoch.current || controller.signal.aborted || !current?.older ||
          threadPagePath(entry, current.older) !== path ||
          isAccessDenied(client.getQueryState(key)?.error) ||
          original !== client.getQueryCache().find({ queryKey: key, exact: true })) return
      beforeCommit()
      client.setQueryData(key, mergeOlder(current, page))
    } catch (failure) {
      if (controller.signal.aborted || epoch.current !== generation) return
      if (isAccessDenied(failure)) rejectAccess(failure)
      else { setError(failure); setOlderFailed(true) }
    } finally {
      if (oldRequest.current === controller) { oldRequest.current = null; setLoadingOlder(false) }
    }
  }

  async function warmOlder() {
    if (!data?.older || warmRequest.current || oldRequest.current || document.hidden || !navigator.onLine ||
        (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData) return
    const controller = new AbortController()
    warmRequest.current = controller
    try {
      let cursor = data.older
      for (let depth = 0; depth < 2; depth += 1) {
        const path = threadPagePath(entry, cursor)
        const cached = warmed.current.get(path)
        const page = cached && cached.expiry > performance.now() ? cached.page : await apiData<ThreadPage>(path, { signal: controller.signal })
        if (controller.signal.aborted || document.hidden) return
        warmed.current.set(path, { page, expiry: performance.now() + warmLifetime })
        if (page.next_before_id === null) break
        cursor = { beforeId: page.next_before_id, beforeSource: page.next_before_source }
      }
    } catch (failure) {
      if (!controller.signal.aborted && isAccessDenied(failure)) rejectAccess(failure)
    } finally {
      if (warmRequest.current === controller) warmRequest.current = null
    }
  }

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let queuedAt = 0
    let reconnect = false
    let refreshMedia = false
    let waiting = false
    const threadKey = initialThreadOptions(entry).queryKey
    async function refreshLatest() {
      timer = undefined; queuedAt = 0
      if (document.hidden || !navigator.onLine) return
      if (liveRequest.current) { waiting = true; return }
      if (client.getQueryState(threadKey)?.fetchStatus === 'fetching') { queue(); return }
      waiting = false
      const original = client.getQueryCache().find({ queryKey: threadKey, exact: true })
      const controller = new AbortController()
      liveRequest.current = controller
      const generation = epoch.current
      try {
        if (refreshMedia) {
          refreshMedia = false
          setMediaRevision(value => value + 1)
          await client.refetchQueries({ queryKey: threadKey, exact: true, type: 'active' })
          return
        }
        const latest = await apiData<ThreadPage>(threadPagePath(entry), { signal: controller.signal })
        const current = client.getQueryData<InitialThread>(threadKey)
        if (controller.signal.aborted || epoch.current !== generation ||
            original !== client.getQueryCache().find({ queryKey: threadKey, exact: true })) return
        if (!current || isAccessDenied(client.getQueryState(threadKey)?.error)) return
        const merged = mergeLatest(current, latest)
        if (!merged || (!merged.messages.length && merged.older === null)) {
          interrupt(); setLoadingOlder(false)
        }
        if (!merged) {
          await client.refetchQueries({ queryKey: threadKey, exact: true, type: 'active' })
        } else client.setQueryData(threadKey, merged)
      } catch (failure) {
        if (controller.signal.aborted || generation !== epoch.current) return
        if (isAccessDenied(failure)) rejectAccess(failure)
        else setError(failure)
      } finally {
        if (liveRequest.current === controller) liveRequest.current = null
        if (waiting && !controller.signal.aborted) queue()
      }
    }
    function queue() {
      waiting = true
      if (document.hidden || !navigator.onLine) return
      queuedAt ||= performance.now()
      clearTimeout(timer)
      timer = setTimeout(() => void refreshLatest(), Math.min(refreshDelay, Math.max(0, queuedAt + maximumDelay - performance.now())))
    }
    function visibility() {
      if (document.hidden || !navigator.onLine) {
        clearTimeout(timer); timer = undefined; queuedAt = 0
        warmRequest.current?.abort()
      } else if (waiting) queue()
    }
    const unsubscribe = live.subscribe({
      onConnection(connected) {
        if (!connected) reconnect = true
        else if (reconnect) { refreshMedia = true; reconnect = false; queue() }
      },
      onEvent(event) {
        if (!threadChanges(entry, event)) return
        if (mediaChanges(entry, event)) {
          refreshMedia = true
          oldRequest.current?.abort()
          oldRequest.current = null
          setLoadingOlder(false)
        }
        warmed.current.clear(); warmRequest.current?.abort(); queue()
      },
    })
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('online', visibility)
    window.addEventListener('offline', visibility)
    return () => {
      clearTimeout(timer); unsubscribe()
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('online', visibility)
      window.removeEventListener('offline', visibility)
    }
  }, [client, identity, interrupt, live, rejectAccess])

  async function refresh() {
    interrupt(); setLoadingOlder(false); setError(null); setOlderFailed(false)
    const result = await runActiveRequest(() => query.refetch())
    if (isAccessDenied(result.error)) rejectAccess(result.error)
    else if (!result.error) setDenied(false)
  }

  return { data, mediaRevision, error: error ?? query.error ?? data?.secondPageError, refreshing: query.isFetching,
    loading: query.isPending, loadingOlder, olderFailed, accessDenied, refresh, readOlder, warmOlder, rejectAccess }
}
