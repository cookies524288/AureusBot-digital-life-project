import type { NoticeKind } from '../ui/NoticeCard'

export const CONNECTION_NOTICE_CATEGORY = 'connection'
export const MAX_VISIBLE_TOASTS = 3

export interface Toast {
  id: number
  message: string
  kind: NoticeKind
  category: string | null
  operation: string
  count: number
  permanent: boolean
  leaving: boolean
}

let toasts: readonly Toast[] = []
let sequence = 0
const listeners = new Set<() => void>()

function publish(next: readonly Toast[]) {
  toasts = next
  for (const listener of listeners) listener()
}

export function subscribeToasts(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function getToasts() {
  return toasts
}

/** Category identifies the owner. Unscoped receipts retain message-based deduplication. */
export function pushToast(message: string, kind: NoticeKind = '', category: string | null = null,
  operation = category === CONNECTION_NOTICE_CATEGORY ? 'live' : kind + ':' + message, permanent = false) {
  if (!message.trim()) return
  const existing = toasts.find(item => !item.leaving && item.category === category && item.operation === operation)
  if (existing) {
    publish(toasts.map(item => item !== existing ? item : {
      ...item, message, kind, permanent, count: item.kind === kind && item.message === message ? item.count + 1 : 1,
    }))
    return
  }
  const entry = { id: ++sequence, message, kind, category, operation, permanent, count: 1, leaving: false }
  publish([...toasts, entry])
}

function dismiss(match: (item: Toast) => boolean) {
  if (!toasts.some(item => !item.leaving && match(item))) return
  publish(toasts.map(item => !item.leaving && match(item) ? { ...item, leaving: true } : item))
}

export function markToastLeaving(id: number) {
  dismiss(item => item.id === id)
}

export function removeToast(id: number) {
  const next = toasts.filter(item => item.id !== id)
  if (next.length !== toasts.length) publish(next)
}

export function dismissNotices(category: string, operation?: string) {
  dismiss(item => item.category === category && (operation === undefined || item.operation === operation))
}

export function clearToasts() {
  if (toasts.length) publish([])
}
