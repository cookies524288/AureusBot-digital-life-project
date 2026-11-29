import { useEffect, useRef } from 'react'

const SLOW_SECONDS = 3
const STALLED_SECONDS = 60

type WaitKind = 'read' | 'save'
const pending = new Map<symbol, { kind: WaitKind; start: number }>()
const listeners = new Set<() => void>()
let snapshot = ''
let timer: ReturnType<typeof setTimeout> | undefined

function updateWait() {
  clearTimeout(timer)
  timer = undefined
  const request = pending.values().next().value
  const elapsed = request ? (performance.now() - request.start) / 1000 : 0
  const seconds = Math.floor(elapsed)
  const message = seconds < SLOW_SECONDS ? '' : seconds >= STALLED_SECONDS
    ? `后端长时间没有响应（已 ${seconds} 秒），可以刷新页面重试。`
    : `${request?.kind === 'save' ? '正在保存' : '后端忙，仍在加载'}（已 ${seconds} 秒）`
  if (snapshot !== message) {
    snapshot = message
    for (const listener of listeners) listener()
  }
  if (request) timer = setTimeout(updateWait, Math.ceil((Math.max(SLOW_SECONDS, seconds + 1) - elapsed) * 1000))
}

export function beginActiveRequest(kind: WaitKind = 'read') {
  const id = Symbol()
  pending.set(id, { kind, start: performance.now() })
  updateWait()
  return () => {
    if (pending.delete(id)) updateWait()
  }
}

export async function runActiveRequest<Result>(request: () => Promise<Result>, kind: WaitKind = 'read') {
  const finish = beginActiveRequest(kind)
  try {
    return await request()
  } finally {
    finish()
  }
}

export function clearActiveRequests() {
  pending.clear()
  updateWait()
}

export function subscribeWait(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function getWaitMessage() {
  return snapshot
}

export function useInitialReadWait(isFetching: boolean, hasData: boolean) {
  const firstRead = useRef(!hasData)
  useEffect(() => {
    if (!firstRead.current) return
    if (!isFetching || hasData) {
      firstRead.current = false
      return
    }
    return beginActiveRequest()
  }, [isFetching, hasData])
}
