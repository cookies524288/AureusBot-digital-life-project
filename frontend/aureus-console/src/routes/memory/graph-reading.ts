import { useLayoutEffect, useRef, useState } from 'react'

import { ApiError } from '../../lib/api'
import {
  browseGraph, graphAccessInterval, graphGrantChannel, pageSources, readGraphDetail, readGraphRevision,
  type GraphItem, type GraphSelection,
} from './graph-data'

type Snapshot = Awaited<ReturnType<typeof browseGraph>>
type Reading = { loading?: boolean; snapshot?: Snapshot; error?: string; detail?: GraphItem; detailLoading?: boolean; detailError?: string }
const empty: Reading = {}
const message = (error: unknown) => error instanceof Error ? error.message : '暂时无法读取图谱。'

export function useGraphReading(selection: GraphSelection, enabled: boolean, resetAnchor: () => void) {
  const [reading, setReading] = useState<Reading>(empty)
  const effect = useRef<{ refresh(): void; open(source: string): void; close(): void }>(null)

  useLayoutEffect(() => {
    if (!enabled) { setReading(empty); return }
    let hidden = document.hidden
    let timer: number | undefined
    let page: AbortController | undefined
    let detail: AbortController | undefined
    let access: AbortController | undefined
    let snapshot: Snapshot | undefined
    let sources = new Set<string>()

    function clear() {
      window.clearTimeout(timer)
      page?.abort(); detail?.abort(); access?.abort()
      page = detail = access = undefined
      snapshot = undefined
      sources = new Set()
      setReading(empty)
    }

    async function load() {
      clear()
      if (hidden) return
      const request = new AbortController()
      page = request
      setReading({ loading: true })
      try {
        const current = await browseGraph(selection, request.signal)
        if (page !== request) return
        snapshot = current
        sources = pageSources(current.data.items)
        setReading({ snapshot: current })
        timer = window.setTimeout(checkAccess, graphAccessInterval)
      } catch (error) {
        if (page !== request) return
        if (selection.anchor && error instanceof ApiError && [403, 409].includes(error.status)) resetAnchor()
        else setReading({ error: message(error) })
      } finally {
        if (page === request) page = undefined
      }
    }

    function accessChanged() {
      clear()
      if (hidden) return
      if (selection.anchor) resetAnchor()
      else void load()
    }

    async function checkAccess() {
      if (!snapshot || access) return
      window.clearTimeout(timer)
      const request = new AbortController()
      access = request
      try {
        const revision = await readGraphRevision(request.signal)
        if (access !== request) return
        if (revision !== snapshot?.revision) accessChanged()
        else timer = window.setTimeout(checkAccess, graphAccessInterval)
      } catch (error) {
        if (access !== request) return
        clear()
        if (selection.anchor) resetAnchor()
        else setReading({ error: message(error) })
      } finally {
        if (access === request) access = undefined
      }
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
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', suspend)
    window.addEventListener('pageshow', resume)
    window.addEventListener('focus', checkAccess)
    effect.current = { refresh: accessChanged, open: source => { void open(source) }, close }
    void load()
    return () => {
      effect.current = null
      updates.close()
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('pagehide', suspend)
      window.removeEventListener('pageshow', resume)
      window.removeEventListener('focus', checkAccess)
      clear()
    }
  }, [selection, enabled, resetAnchor])

  return {
    ...reading,
    refresh: () => effect.current?.refresh(),
    open: (source: string) => effect.current?.open(source),
    close: () => effect.current?.close(),
  }
}
