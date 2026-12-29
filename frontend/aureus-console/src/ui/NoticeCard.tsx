import { useCallback, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { IconButton } from './Button'
import { observeOverlayExit } from './motion/overlay'
import { useNoticeReflow } from './motion/updates'
import './notices.css'

export const NOTICE_DURATION_MS = 8_000
export const NOTICE_LEAVE_MS = 150

export type NoticeKind = 'error' | 'ok' | ''

const clocks = new WeakMap<Element, ReturnType<typeof startNoticeTimer>>()

function showDeck(deck: HTMLDivElement) {
  deck.showPopover()
  // Reattaching a removed dialog can restart CSS animations. Restore progress
  // before the first frame from the same paused clock that controls dismissal.
  for (const progress of deck.querySelectorAll('.notice-progress')) {
    const clock = clocks.get(progress)
    const animation = progress.getAnimations()[0]
    if (clock && animation) animation.currentTime = clock.elapsed()
  }
}

/** The browser makes every node outside the active modal inert, even a
 * top-layer popover. Move the same deck into that modal to keep card timers,
 * event handlers and keyboard access alive across dialog transitions. */
function mountDeck(deck: HTMLDivElement) {
  const home = deck.parentElement!
  function position() {
    // Focus tracks the frontmost modal, even when layered dialogs are siblings
    // in the opposite source order.
    const owner = document.activeElement?.closest('dialog:modal')
      ?? Array.from(document.querySelectorAll('dialog:modal')).at(-1) ?? home
    if (deck.parentElement !== owner) {
      // Atomic moves preserve running progress animations on supported browsers.
      if ('moveBefore' in owner && typeof owner.moveBefore === 'function' && deck.isConnected) owner.moveBefore(deck, null)
      else owner.append(deck)
      // A move preserves the old top-layer rank too. Reopen above the new modal.
      if (deck.matches(':popover-open')) deck.hidePopover()
    }
    if (!deck.matches(':popover-open')) showDeck(deck)
  }
  position()
  const changes = new MutationObserver(records => {
    if (!deck.isConnected || records.some(record => record.type === 'attributes'
      && record.target instanceof HTMLDialogElement)) position()
  })
  changes.observe(document.body, { subtree: true, childList: true, attributeFilter: ['open'] })
  function raise(event: Event) {
    const target = event.target
    if (target === deck || !(target instanceof HTMLElement) || !target.popover) return
    // A native popovertarget click flushes microtasks before the browser
    // promotes its popover. The next frame observes the final top-layer order.
    requestAnimationFrame(() => {
      if (target.matches(':popover-open') && deck.matches(':popover-open')) {
        deck.hidePopover()
        showDeck(deck)
      }
    })
  }
  document.addEventListener('beforetoggle', raise, true)
  return () => {
    changes.disconnect()
    document.removeEventListener('beforetoggle', raise, true)
    if (deck.matches(':popover-open')) deck.hidePopover()
    if (deck.parentElement !== home) home.append(deck)
  }
}

export function NoticeDeck({ children, errors, active }: { children: ReactNode; errors?: ReactNode; active: boolean }) {
  return <DeckPortal active={active}>
    <div className="notice-stack" data-corner="top">{children}</div>
    <div className="notice-stack" data-corner="bottom">{errors}</div>
  </DeckPortal>
}

/** Delegate events at the deck itself even when a dialog lives outside the React root. */
function DeckPortal({ children, active }: { children: ReactNode; active: boolean }) {
  const [target, setTarget] = useState<HTMLDivElement | null>(null)
  useLayoutEffect(() => {
    if (active && target) return mountDeck(target)
  }, [active, target])
  useNoticeReflow(target)
  return <div className="toast-host" popover={active ? 'manual' : undefined} ref={setTarget}>
    {target ? createPortal(children, target) : typeof document === 'undefined' && children}
  </div>
}

export function NoticeGroup({ label, children }: { label: string; children: ReactNode }) {
  return <div className="notice-group" role="group" aria-label={label}>{children}</div>
}

export function NoticeWait({ id, message, leaving, onDismiss }: {
  id: string; message: string; leaving?: boolean; onDismiss?: () => void
}) {
  const wait = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (leaving && wait.current && onDismiss) return observeOverlayExit(wait.current, onDismiss)
  }, [leaving, onDismiss])
  return <div ref={wait} className="notice-wait" data-leaving={leaving || undefined}
    id={id} role="status" hidden={!message}>{message}</div>
}

/** Total lifetime includes the leave transition. */
export function noticeDuration(_kind: NoticeKind) {
  return NOTICE_DURATION_MS
}

export function noticeAutoDismissDelay(kind: NoticeKind, durationMs = noticeDuration(kind)) {
  return durationMs - NOTICE_LEAVE_MS
}

export function autoDismisses(kind: NoticeKind, persistent = false) {
  return kind !== 'error' && !persistent
}

export function startNoticeTimer(kind: NoticeKind, onDismiss: () => void, durationMs?: number) {
  const delay = noticeAutoDismissDelay(kind, durationMs)
  let remaining = delay
  let started = performance.now()
  let timer: ReturnType<typeof setTimeout> | undefined = setTimeout(onDismiss, remaining)
  return {
    elapsed() {
      return delay - remaining + (timer === undefined ? 0 : performance.now() - started)
    },
    pause() {
      if (timer === undefined) return
      clearTimeout(timer)
      timer = undefined
      remaining -= performance.now() - started
    },
    resume() {
      if (timer !== undefined) return
      started = performance.now()
      timer = setTimeout(onDismiss, remaining)
    },
    cancel() { clearTimeout(timer) },
  }
}

export interface NoticeCardProps {
  title?: string
  message: string
  kind?: NoticeKind
  details?: boolean
  onDetails?: () => void
  onDismiss: () => void
  /** Leave state is local unless the owning queue coordinates recovery. */
  leaving?: boolean
  requestDismiss?: () => void
  category?: string | null
  persistent?: boolean
  count?: number
  /** An explicit duration also enables timed dismissal for errors. */
  durationMs?: number
}

export function NoticeCard({
  title, message, kind = '', details = false, onDetails, onDismiss, leaving: controlledLeaving, requestDismiss,
  category, durationMs, persistent, count = 1,
}: NoticeCardProps) {
  const card = useRef<HTMLDivElement>(null)
  const [internalLeaving, setInternalLeaving] = useState(false)
  const leaving = controlledLeaving ?? internalLeaving
  const leavingRef = useRef(leaving)
  leavingRef.current = leaving
  const onDismissRef = useRef(onDismiss)
  onDismissRef.current = onDismiss
  const requestDismissRef = useRef(requestDismiss)
  requestDismissRef.current = requestDismiss
  const transient = durationMs !== undefined || autoDismisses(kind, persistent)
  const [hover, setHover] = useState(false)
  const [focus, setFocus] = useState(false)
  const paused = hover || focus
  const timer = useRef<ReturnType<typeof startNoticeTimer>>(undefined)
  const progress = useRef<HTMLSpanElement>(null)

  const request = useCallback(() => {
    if (leavingRef.current) return
    if (requestDismissRef.current) requestDismissRef.current()
    else setInternalLeaving(true)
  }, [])

  useLayoutEffect(() => {
    if (!transient || leaving) return
    timer.current = startNoticeTimer(kind, request, durationMs)
    const bar = progress.current!
    clocks.set(bar, timer.current)
    return () => {
      clocks.delete(bar)
      timer.current?.cancel()
      timer.current = undefined
    }
  }, [kind, request, transient, durationMs, leaving])

  useLayoutEffect(() => {
    if (paused) timer.current?.pause()
    else timer.current?.resume()
  }, [paused, kind, transient, durationMs, leaving])

  useLayoutEffect(() => {
    if (!leaving || !card.current) return
    return observeOverlayExit(card.current, () => onDismissRef.current())
  }, [leaving])

  return (
    <div
      ref={card}
      inert={leaving}
      className={['notice-card', kind, leaving && 'leaving'].filter(Boolean).join(' ')}
      role={kind === 'error' ? 'alert' : 'status'}
      style={{
        '--notice-duration': transient ? `${durationMs ?? noticeDuration(kind)}ms` : undefined,
        '--notice-leave': `${NOTICE_LEAVE_MS}ms`,
      } as CSSProperties}
      data-notice-category={category ?? undefined}
      data-paused={paused || undefined}
      onPointerEnter={event => { if (event.pointerType !== 'touch') setHover(true) }}
      onPointerLeave={() => setHover(false)}
      onFocus={() => setFocus(true)}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setFocus(false) }}
    >
      <div className="notice-copy">
        {title && <strong>{title}</strong>}
        <span>{message}</span>
        {count > 1 && <span aria-hidden="true" className="notice-count">×{count}</span>}
      </div>
      <div className="notice-actions">
        {details && <IconButton className="btn notice-info" icon="info" label="查看详情" onClick={onDetails} />}
        <IconButton className="btn notice-close" icon="close" label="关闭提示" onClick={request} />
      </div>
      {transient && <span ref={progress} className="notice-progress" aria-hidden="true" />}
    </div>
  )
}
