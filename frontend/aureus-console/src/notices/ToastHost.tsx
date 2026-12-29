import { createContext, useCallback, useContext, useLayoutEffect, useState, useSyncExternalStore, type ReactElement, type ReactNode } from 'react'

import { getWaitMessage, subscribeWait } from '../lib/wait'
import { NoticeCard, NoticeDeck, NoticeGroup, NoticeWait, type NoticeCardProps } from '../ui/NoticeCard'
import { IconButton } from '../ui/Button'
import { CollectionNotices } from '../ui/Collection'
import {
  CONNECTION_NOTICE_CATEGORY, MAX_VISIBLE_TOASTS, clearToasts, getToasts, markToastLeaving, removeToast,
  dismissNotices, pushToast, subscribeToasts, type Toast,
} from './toast'

type ScopedCard = NoticeCardProps & { id: number }
type Group = { label: string; cards: ScopedCard[] }
const RouteNotices = createContext<((scope: Group | undefined) => void) | null>(null)

function publishReceipt(message: string, kind: 'ok' | 'error', category: string, operation: string) {
  pushToast(message, kind, category, operation)
  return () => dismissNotices(category)
}

/** Keep detail handlers scoped to the mounted route, out of the global store. */
export function ScopedNotices({ label, cards }: Group) {
  const show = useContext(RouteNotices)
  if (!show) throw new Error('ScopedNotices 必须在 ToastHost 内使用。')
  useLayoutEffect(() => {
    if (!cards.length) return
    show({ label, cards })
    return () => show(undefined)
  }, [show, label, cards])
  return null
}

type Slot = { key: string; leaving: boolean }
type Entry = Slot & { retire?: () => void; dismiss: () => void; render: (leaving: boolean) => ReactElement }

/** Preserve arrival order across the independent sources. Exits still occupy a
 * visual slot. Retire overflow permanently even if another card is dismissed. */
export function noticeSlots(previous: Slot[], entries: Slot[]): Slot[] {
  const incoming = new Map(entries.map(entry => [entry.key, entry]))
  const slots: Slot[] = []
  for (const { key, leaving } of previous) {
    const current = incoming.get(key)
    if (current) {
      slots.push({ key, leaving: leaving || current.leaving })
      incoming.delete(key)
    }
  }
  for (const { key, leaving } of incoming.values()) slots.push({ key, leaving })
  for (const slot of slots.filter(slot => !slot.leaving).slice(0, -MAX_VISIBLE_TOASTS)) slot.leaving = true
  return slots
}

function useCorner(entries: Entry[]) {
  const [previous, setPrevious] = useState<Slot[]>([])
  const slots = noticeSlots(previous, entries)
  if (slots.length !== previous.length || slots.some(({ key, leaving }, i) =>
    previous[i].key !== key || previous[i].leaving !== leaving)) setPrevious(slots)
  const byKey = new Map(entries.map(entry => [entry.key, entry]))
  useLayoutEffect(() => {
    for (const [i, { key, leaving }] of slots.entries()) {
      if (!leaving) continue
      const entry = byKey.get(key)!
      // Unmounted burst overflow has no exit callback.
      if (i >= MAX_VISIBLE_TOASTS) entry.dismiss()
      else if (!entry.leaving) entry.retire?.()
    }
  })
  return slots.slice(0, MAX_VISIBLE_TOASTS).map(({ key, leaving }) => byKey.get(key)!.render(leaving))
}

function ToastEntry({ toast, leaving }: { toast: Toast; leaving: boolean }) {
  const [collapsed, setCollapsed] = useState(false)
  if (collapsed && !leaving) {
    return <IconButton icon="warning" label="实时连接不可用，查看原因" onClick={() => setCollapsed(false)} />
  }
  return <NoticeCard message={toast.message} kind={toast.kind} category={toast.category} count={toast.count}
    persistent={toast.category === CONNECTION_NOTICE_CATEGORY} leaving={leaving}
    requestDismiss={() => toast.permanent ? setCollapsed(true) : markToastLeaving(toast.id)}
    onDismiss={() => removeToast(toast.id)} />
}

export function ToastHost({ children }: { children?: ReactNode }) {
  const [scope, show] = useState<Group>()
  const toasts = useSyncExternalStore(subscribeToasts, getToasts, getToasts)
  const wait = useSyncExternalStore(subscribeWait, getWaitMessage, getWaitMessage)
  const [waitDismissed, setWaitDismissed] = useState(false)
  const hideWait = useCallback(() => setWaitDismissed(true), [])
  if (!wait && waitDismissed) setWaitDismissed(false)
  useLayoutEffect(() => clearToasts, [])
  const top: Entry[] = [], bottom: Entry[] = []
  for (const toast of toasts) {
    const key = 'toast-' + toast.id
    const corner = toast.kind === 'error' ? bottom : top
    corner.push({ key, leaving: toast.leaving, dismiss: () => removeToast(toast.id),
      retire: () => markToastLeaving(toast.id),
      render: leaving => <ToastEntry key={key} toast={toast} leaving={leaving} /> })
  }
  if (scope) for (const { id, ...card } of scope.cards) {
    const key = 'report-' + id
    const corner = card.kind === 'error' ? bottom : top
    corner.push({ key, leaving: false, dismiss: card.onDismiss,
      render: leaving => <NoticeGroup key={key} label={scope.label}>
        <NoticeCard title={card.title} kind={card.kind} message={card.message} durationMs={card.durationMs}
          details={card.details} onDetails={card.onDetails} onDismiss={card.onDismiss} leaving={leaving || undefined} />
      </NoticeGroup> })
  }
  if (wait && !waitDismissed) top.push({
    key: 'wait', leaving: false, dismiss: hideWait,
    render: leaving => <NoticeWait key="wait" id="console-wait-status" message={wait} leaving={leaving} onDismiss={hideWait} />,
  })
  const notices = useCorner(top)
  const errors = useCorner(bottom)
  return <RouteNotices.Provider value={show}>
    <CollectionNotices.Provider value={publishReceipt}>{children}</CollectionNotices.Provider>
    <NoticeDeck active={Boolean(notices.length || errors.length)} errors={errors}>
      {notices}
      {!notices.some(node => node.key === 'wait')
        && <NoticeWait id="console-wait-status" message="" />}
    </NoticeDeck>
  </RouteNotices.Provider>
}
