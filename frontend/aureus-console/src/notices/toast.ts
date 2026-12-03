// 全局 toast 的极简外部存储：Shell 级临时消息通过它进入右下角提示区。
// 行为对齐旧壳 toast()/dismissNotices()（aureus/web/static/index.html）。
import type { NoticeKind } from './NoticeCard'

// 连接性提示的类别：连接恢复后按类别关闭（旧壳 D202 六）。
export const CONNECTION_NOTICE_CATEGORY = 'connection'

export interface Toast {
  id: number
  message: string
  kind: NoticeKind
  category: string | null
  leaving: boolean
}

let toasts: Toast[] = []
let sequence = 0
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

export function subscribeToasts(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function getToasts() {
  return toasts
}

export function pushToast(message: string, kind: NoticeKind = '', category: string | null = null) {
  if (!message) return
  // 旧壳按标题/正文/类型去重，正在退场的卡片不阻塞新提示。
  if (toasts.some(item => !item.leaving && item.message === message && item.kind === kind && item.category === category)) return
  toasts = [...toasts, { id: ++sequence, message, kind, category, leaving: false }]
  emit()
}

export function markToastLeaving(id: number) {
  let changed = false
  toasts = toasts.map(item => item.id === id && !item.leaving ? (changed = true, { ...item, leaving: true }) : item)
  if (changed) emit()
}

export function removeToast(id: number) {
  const next = toasts.filter(item => item.id !== id)
  if (next.length === toasts.length) return
  toasts = next
  emit()
}

/** 按类别关闭提示（例如连接恢复后关闭“连不上服务”），别的提示不受影响。 */
export function dismissNotices(category: string) {
  let changed = false
  toasts = toasts.map(item => item.category === category && !item.leaving ? (changed = true, { ...item, leaving: true }) : item)
  if (changed) emit()
}

/** 测试用：清空全局提示，避免用例之间互相影响。 */
export function clearToasts() {
  toasts = []
  emit()
}
