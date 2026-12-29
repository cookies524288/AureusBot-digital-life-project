import { useEffect, useRef, type ReactNode } from 'react'

import { Button } from './Button'
import './shortcuts.css'

const longPressMs = 500
const maxMovePixels = 10

export function ShortcutGrid({ children }: { children: ReactNode }) {
  return <div className="ui-shortcuts">{children}</div>
}

export interface ShortcutProps {
  label: string
  children: ReactNode
  onOpen: () => void
  onAlternate: () => void
  hint: string
}

/** A drag cancels the alternate action. Ignore the synthetic click after the touch ends. */
export function Shortcut({ label, children, onOpen, onAlternate, hint }: ShortcutProps) {
  const configured = useRef(false)
  const press = useRef<{ timer: ReturnType<typeof setTimeout>; left: number; top: number; ready: boolean } | null>(null)
  function cancelPress() {
    if (press.current) clearTimeout(press.current.timer)
    press.current = null
  }
  useEffect(() => cancelPress, [])

  function alternate() {
    configured.current = true
    cancelPress()
    onAlternate()
  }
  return <Button aria-label={label} title={hint} aria-description={hint}
    onClick={event => {
      if (configured.current && event.detail) configured.current = false
      else onOpen()
    }}
    onPointerDown={event => {
      configured.current = false
      if (event.pointerType !== 'touch') return
      cancelPress()
      if (!event.isPrimary) return
      press.current = { left: event.clientX, top: event.clientY, ready: false, timer: setTimeout(() => {
        if (press.current) press.current.ready = true
      }, longPressMs) }
    }} onPointerMove={event => {
      if (press.current && Math.hypot(event.clientX - press.current.left, event.clientY - press.current.top) > maxMovePixels) cancelPress()
    }} onPointerUp={event => { if (event.pointerType !== 'touch') cancelPress() }}
    onPointerCancel={cancelPress} onPointerLeave={event => { if (event.pointerType !== 'touch') cancelPress() }}
    onTouchEnd={event => {
      const ready = press.current?.ready
      cancelPress()
      if (ready) { event.preventDefault(); alternate() }
    }}
    onContextMenu={event => {
      event.preventDefault()
      if (press.current) return
      if (!configured.current) alternate()
    }} onKeyDown={event => {
      if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
        event.preventDefault()
        alternate()
        configured.current = false
      }
    }}>
    {children}
  </Button>
}
