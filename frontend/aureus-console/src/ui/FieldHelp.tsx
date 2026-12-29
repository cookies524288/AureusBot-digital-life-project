import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Button } from './Button'
import './settings-layout.css'

const hoverDelayMs = 600

function TooltipContent({ children }: { children: ReactNode }) {
  return <><b aria-hidden="true">i</b><div>{children}</div></>
}

type Anchor = Pick<DOMRect, 'top' | 'bottom' | 'left'>

function positionTooltip(note: HTMLElement, rect: Anchor) {
  const below = window.innerHeight - rect.bottom
  const above = rect.top > below
  note.style.setProperty('--term-left', `${rect.left}px`)
  note.style.top = above ? 'auto' : `${Math.floor(rect.bottom)}px`
  note.style.bottom = above ? `${Math.floor(window.innerHeight - rect.top)}px` : 'auto'
  note.style.maxHeight = `${Math.max(below, rect.top)}px`
}

function trigger(target: EventTarget | null) {
  return target instanceof Element ? target.closest('[data-tooltip]') : null
}

interface Hint {
  target: Element
  text: string
  anchor: Anchor
}

/** One delegated hint also covers disabled controls, SVG and dynamically mounted dialogs. */
export function TooltipHost() {
  const [hint, setHint] = useState<Hint | null>(null)
  const tip = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const events = new AbortController()
    const options = { capture: true, signal: events.signal }
    let timer: number | undefined
    let pointerDown = false
    let pointerX = 0
    let pointerY = 0
    function track(event: PointerEvent) {
      pointerX = event.clientX
      pointerY = event.clientY
    }
    function dismiss() {
      window.clearTimeout(timer)
      setHint(null)
    }
    function show(target: Element, mouse = false) {
      const text = target.getAttribute('data-tooltip')
      if (!text || !target.isConnected || document.querySelector('.ui-field-tip[popover="auto"]:popover-open')) return
      const rect = target.getBoundingClientRect()
      // A long address or large preview may start far from the pointer.
      const anchor = mouse ? {
        left: pointerX, top: Math.max(rect.top, pointerY - 8),
        bottom: Math.min(rect.bottom, pointerY + 18),
      } : rect
      setHint({ target, text, anchor })
    }
    document.addEventListener('pointerover', event => {
      const target = trigger(event.target)
      if (event.pointerType !== 'mouse' || event.buttons || !target || target === trigger(event.relatedTarget)) return
      if (tip.current && target.contains(document.activeElement)) return
      dismiss()
      track(event)
      timer = window.setTimeout(() => {
        if (target.matches(':hover')) show(target, true)
      }, hoverDelayMs)
    }, options)
    document.addEventListener('pointermove', track, options)
    document.addEventListener('pointerout', event => {
      const target = trigger(event.target)
      if (target && target !== trigger(event.relatedTarget)) dismiss()
    }, options)
    document.addEventListener('focusin', event => {
      const target = trigger(event.target)
      // Editable inputs can match :focus-visible even when the pointer placed the caret.
      if (!pointerDown && target && event.target instanceof Element && event.target.matches(':focus-visible')) {
        dismiss()
        // 原生弹层关闭时会把焦点交还给触发按钮，此时浏览器禁止再打开提示层。
        if (target instanceof HTMLButtonElement && event.relatedTarget instanceof Node &&
          target.popoverTargetElement?.contains(event.relatedTarget)) return
        show(target)
      }
    }, options)
    document.addEventListener('focusout', dismiss, options)
    document.addEventListener('pointerdown', () => { pointerDown = true; dismiss() }, options)
    document.addEventListener('pointerup', () => { pointerDown = false }, options)
    document.addEventListener('pointercancel', () => { pointerDown = false; dismiss() }, options)
    document.addEventListener('click', dismiss, options)
    document.addEventListener('keydown', event => {
      pointerDown = false
      if (event.key === 'Escape') dismiss()
    }, options)
    window.addEventListener('scroll', dismiss, options)
    window.addEventListener('resize', dismiss, options)
    window.addEventListener('blur', dismiss, { signal: events.signal })
    return () => {
      events.abort()
      window.clearTimeout(timer)
    }
  }, [])

  useLayoutEffect(() => {
    const note = tip.current
    if (!hint || !note || !note.isConnected) return
    note.style.removeProperty('--tip-width')
    if (!note.matches(':popover-open')) note.showPopover()
    // Clamp a compact hint by its actual width, especially at the right window edge.
    note.style.setProperty('--tip-width', `${note.getBoundingClientRect().width}px`)
    positionTooltip(note, hint.anchor)
    const changes = new MutationObserver(() => {
      if (!hint.target.isConnected || hint.target.getAttribute('data-tooltip') !== hint.text ||
          hint.target.closest('[hidden], [inert], dialog:not([open])')) setHint(null)
    })
    changes.observe(document.body, { subtree: true, childList: true,
      attributeFilter: ['data-tooltip', 'hidden', 'inert', 'open'] })
    return () => changes.disconnect()
  }, [hint])

  if (!hint) return null
  const target = hint.target.closest('dialog:modal') ?? document.body
  const children = <div ref={tip} className="ui-field-tip" role="tooltip" popover="manual">
    <TooltipContent>{hint.text}</TooltipContent>
  </div>
  return createPortal(children, target)
}

export interface FieldHelpProps {
  id?: string
  title: string
  children: ReactNode
  live?: ReactNode
}

export function FieldHelp({ id, title, children, live }: FieldHelpProps) {
  const generated = useId()
  const helpId = id ?? generated
  const trigger = useRef<HTMLButtonElement>(null)
  const tip = useRef<HTMLDivElement>(null)
  const [waiting, setWaiting] = useState(false)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!waiting && !open) return
    const timer = waiting ? window.setTimeout(() => {
      if (trigger.current?.matches(':hover')) tip.current?.showPopover()
      setWaiting(false)
    }, hoverDelayMs) : undefined
    function dismiss(event: Event) {
      if (event.target === tip.current) return
      setWaiting(false)
      tip.current?.hidePopover()
    }
    function cancelPending(event: KeyboardEvent) {
      if (event.key === 'Escape') setWaiting(false)
    }
    if (waiting) window.addEventListener('keydown', cancelPending)
    window.addEventListener('scroll', dismiss, true)
    window.addEventListener('resize', dismiss)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('keydown', cancelPending)
      window.removeEventListener('scroll', dismiss, true)
      window.removeEventListener('resize', dismiss)
    }
  }, [waiting, open])

  function leave(target: EventTarget | null) {
    if (target !== trigger.current && !(target instanceof Node && tip.current?.contains(target))) {
      setWaiting(false)
      tip.current?.hidePopover()
    }
  }

  return <>
    <Button ref={trigger} type="button" variant="ghost" className="ui-field-help"
      aria-describedby={helpId} popoverTarget={helpId}
      data-motion-press="none"
      onPointerEnter={event => {
        // A pointer can return after Escape but before the queued toggle event.
        if (event.pointerType === 'mouse' && !tip.current?.matches(':popover-open')) setWaiting(true)
      }}
      onPointerLeave={event => { if (event.pointerType === 'mouse') leave(event.relatedTarget) }}
      onClick={event => {
        if (event.nativeEvent instanceof PointerEvent && event.nativeEvent.pointerType === 'mouse') event.preventDefault()
      }}
      onFocus={event => { if (event.currentTarget.matches(':focus-visible')) tip.current?.showPopover() }}
      onBlur={event => leave(event.relatedTarget)}>{title}</Button>
    <div ref={tip} id={helpId} className="ui-field-tip" role="tooltip" popover="auto"
      onBeforeToggle={event => {
        if (event.target !== event.currentTarget) return
        setWaiting(false)
        if (event.newState === 'open') positionTooltip(event.currentTarget, trigger.current!.getBoundingClientRect())
        else event.currentTarget.querySelectorAll<HTMLDetailsElement>('details[open]').forEach(item => { item.open = false })
      }}
      onBlur={event => leave(event.relatedTarget)}
      onToggle={event => { if (event.target === event.currentTarget) setOpen(event.newState === 'open') }}
      onPointerLeave={event => { if (event.pointerType === 'mouse') leave(event.relatedTarget) }}>
      <TooltipContent>{children}{open && live}</TooltipContent>
    </div>
  </>
}
