import { useState } from 'react'

const SLOW_SECONDS = 3

type WaitKind = 'read' | 'save'
const pending = new Map<symbol, number>()
const listeners = new Set<() => void>()
let snapshot = ''
let timer: ReturnType<typeof setTimeout> | undefined

function updateWait() {
  clearTimeout(timer)
  timer = undefined
  const start = pending.values().next().value
  const elapsed = start === undefined ? 0 : (performance.now() - start) / 1000
  const seconds = Math.floor(elapsed)
  const message = seconds < SLOW_SECONDS ? '' : `正在保存（已 ${seconds} 秒）`
  if (snapshot !== message) {
    snapshot = message
    for (const listener of listeners) listener()
  }
  if (start !== undefined) timer = setTimeout(updateWait, Math.ceil((Math.max(SLOW_SECONDS, seconds + 1) - elapsed) * 1000))
}

/** Reads only have local loading feedback, even when a save overlaps. */
export function beginActiveRequest(kind: WaitKind = 'read') {
  if (kind === 'read') return () => {}
  const id = Symbol()
  pending.set(id, performance.now())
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

/** Join an in-flight sample. Only an explicit read changes the control's busy state. */
export function useReadAction(owner: string, retry: boolean, refetch: (options: { cancelRefetch: false }) => Promise<unknown>) {
  const [pending, setPending] = useState(false)
  const label = (retry ? '重试' : '刷新') + owner
  return { label, pending, icon: retry ? undefined : 'refresh' as const, onClick() {
    setPending(true)
    void runActiveRequest(() => refetch({ cancelRefetch: false })).finally(() => setPending(false))
  } }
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
