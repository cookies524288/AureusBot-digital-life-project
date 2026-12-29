import { useLayoutEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import type { ConsoleLive } from '../../lib/console-live'
import {
  browseGraph, graphAccessInterval, graphGrantChannel, graphPageSize, pageSources, readGraphDetail, readGraphRevision,
  type GraphItem, type GraphSelection,
} from './graph-data'

type Snapshot = Awaited<ReturnType<typeof browseGraph>>
type Reading = { loading?: boolean; snapshot?: Snapshot; error?: string; detail?: GraphItem; detailLoading?: boolean; detailError?: string }
const empty: Reading = {}
const message = (error: unknown) => error instanceof Error ? error.message : '暂时无法读取图谱。'

export function useGraphReading(selection: GraphSelection, resetAnchor: () => void,
  clampOffset: (offset: number) => void, live?: ConsoleLive) {
  const [reading, setReading] = useState<Reading>(empty)
  const effect = useRef<{ open(source: string): void; close(): void; refresh(): void }>(null)

  useLayoutEffect(() => {
    let hidden = document.hidden
    let timer: number | undefined
    let page: AbortController | undefined
    let detail: AbortController | undefined
    let access: AbortController | undefined
    let snapshot: Snapshot | undefined
    let sources = new Set<string>()
    let refreshQueued = false

    function clear() {
      window.clearTimeout(timer)
      page?.abort(); detail?.abort(); access?.abort()
      page = detail = access = undefined
      snapshot = undefined
      sources = new Set()
      refreshQueued = false
      setReading(empty)
    }

    async function load(preserveDetail = false) {
      if (preserveDetail) {
        window.clearTimeout(timer)
        page?.abort(); access?.abort()
        page = access = undefined
        refreshQueued = false
      } else {
        clear()
      }
      if (hidden) return
      const request = new AbortController()
      page = request
      setReading(current => preserveDetail ? { ...current, loading: true, error: undefined } : { loading: true })
      try {
        const current = await browseGraph(selection, request.signal)
        if (page !== request) return
        if (current.data.covered && selection.offset > 0 && selection.offset >= current.data.total) {
          clampOffset(Math.max(0, Math.ceil(current.data.total / graphPageSize) - 1) * graphPageSize)
          return
        }
        snapshot = current
        sources = pageSources(current.data.items)
        setReading(prev => preserveDetail && prev.detail && sources.has(prev.detail.source)
          ? { ...prev, snapshot: current, loading: false, error: undefined }
          : { snapshot: current })
        timer = window.setTimeout(verifyAccess, graphAccessInterval)
      } catch (error) {
        if (page !== request) return
        if (selection.anchor && error instanceof ApiError && [403, 409].includes(error.status)) resetAnchor()
        else if (error instanceof ApiError && [401, 403, 404, 409].includes(error.status)) {
          clear()
          setReading({ error: message(error) })
        } else {
          // A failed refresh can keep the last plot visible. Its grants still need periodic checks.
          if (snapshot) timer = window.setTimeout(verifyAccess, graphAccessInterval)
          setReading(prev => preserveDetail ? { ...prev, loading: false, error: message(error) } : { error: message(error) })
        }
      } finally {
        if (page === request) { page = undefined; finishRefresh() }
      }
    }

    function accessChanged() {
      clear()
      if (hidden) return
      if (selection.anchor) resetAnchor()
      else void load()
    }

    async function checkAccess(reload: boolean) {
      if (!snapshot || access) return
      window.clearTimeout(timer)
      const request = new AbortController()
      access = request
      try {
        const revision = await readGraphRevision(request.signal)
        if (access !== request) return
        if (revision !== snapshot?.revision) accessChanged()
        else if (reload) void load(true)
        else timer = window.setTimeout(verifyAccess, graphAccessInterval)
      } catch (error) {
        if (access !== request) return
        clear()
        if (selection.anchor) resetAnchor()
        else setReading({ error: message(error) })
      } finally {
        if (access === request) { access = undefined; finishRefresh() }
      }
    }

    function verifyAccess() { void checkAccess(false) }

    function refresh() {
      if (hidden) return
      if (page || access) { refreshQueued = true; return }
      if (snapshot) void checkAccess(true)
      else void load()
    }

    function finishRefresh() {
      if (!refreshQueued || page || access) return
      refreshQueued = false
      refresh()
    }

    function close() {
      detail?.abort()
      detail = undefined
      setReading(current => ({ ...current, detail: undefined, detailLoading: false, detailError: undefined }))
    }

    async function open(source: string) {
      if (!snapshot || !sources.has(source)) return
      close()
      const request = new AbortController()
      detail = request
      setReading(current => ({ ...current, detailLoading: true }))
      try {
        const item = await readGraphDetail(source, snapshot.revision, request.signal)
        if (detail === request) setReading(current => ({ ...current, detail: item, detailLoading: false }))
      } catch (error) {
        if (detail !== request) return
        if (error instanceof ApiError && [401, 403, 404, 409].includes(error.status)) accessChanged()
        else setReading(current => ({ ...current, detailLoading: false, detailError: message(error) }))
      } finally {
        if (detail === request) detail = undefined
      }
    }

    function suspend() { hidden = true; clear() }
    function resume() {
      if (!hidden || document.hidden) return
      hidden = false
      void load()
    }
    function visibility() { if (document.hidden) suspend(); else resume() }

    const updates = new BroadcastChannel(graphGrantChannel)
    updates.addEventListener('message', accessChanged)
    const unsubscribe = live?.subscribe({ onEvent(event) {
      if (event.topic === 'resync') refresh()
      else if (event.topic === 'resources') {
        const resource = event.data && typeof event.data === 'object' ? (event.data as { resource?: unknown }).resource : undefined
        if (resource === 'memory') refresh()
      }
    } })
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', suspend)
    window.addEventListener('pageshow', resume)
    window.addEventListener('focus', verifyAccess)
    effect.current = { open: source => { void open(source) }, close, refresh }
    void load()
    return () => {
      effect.current = null
      unsubscribe?.()
      updates.close()
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('pagehide', suspend)
      window.removeEventListener('pageshow', resume)
      window.removeEventListener('focus', verifyAccess)
      clear()
    }
  }, [selection, resetAnchor, clampOffset, live])

  return {
    ...reading,
    open: (source: string) => effect.current?.open(source),
    close: () => effect.current?.close(),
    refresh: () => effect.current?.refresh(),
  }
}
