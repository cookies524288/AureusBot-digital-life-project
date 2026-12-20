import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '../../ui'

export function FieldHelp({ id, title, children, live }: {
  id: string; title: string; children: ReactNode; live?: ReactNode
}) {
  const trigger = useRef<HTMLButtonElement>(null)
  const tip = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  // A top-layer popover can escape both the settings scroller and the inbox panel.
  function position() {
    const rect = trigger.current?.getBoundingClientRect()
    const note = tip.current
    if (!rect || !note) return
    const below = window.innerHeight - rect.bottom
    const above = rect.top > below
    note.style.setProperty('--term-left', `${rect.left}px`)
    note.style.top = above ? 'auto' : `${Math.floor(rect.bottom)}px`
    note.style.bottom = above ? `${Math.floor(window.innerHeight - rect.top)}px` : 'auto'
    note.style.maxHeight = `${Math.max(below, rect.top)}px`
  }
  useEffect(() => {
    if (!open) return
    function dismiss(event: Event) {
      if (event.target !== tip.current) tip.current?.hidePopover()
    }
    window.addEventListener('scroll', dismiss, true)
    window.addEventListener('resize', dismiss)
    return () => {
      window.removeEventListener('scroll', dismiss, true)
      window.removeEventListener('resize', dismiss)
    }
  }, [open])

  function leave(target: EventTarget | null) {
    if (target !== trigger.current && !(target instanceof Node && tip.current?.contains(target))) {
      tip.current?.hidePopover()
    }
  }

  return <>
    <Button ref={trigger} type="button" variant="ghost" className="qq-setting-term"
      aria-describedby={id} popoverTarget={id}
      data-motion-press="none"
      onPointerEnter={event => { if (event.pointerType === 'mouse') tip.current?.showPopover() }}
      onPointerLeave={event => { if (event.pointerType === 'mouse') leave(event.relatedTarget) }}
      onFocus={event => { if (event.currentTarget.matches(':focus-visible')) tip.current?.showPopover() }}
      onBlur={event => leave(event.relatedTarget)}>{title}</Button>
    <div ref={tip} id={id} className="setting-help" role="tooltip" popover="auto"
      onBeforeToggle={event => { if (event.newState === 'open') position() }}
      onBlur={event => leave(event.relatedTarget)}
      onToggle={event => setOpen(event.newState === 'open')}
      onPointerLeave={event => { if (event.pointerType === 'mouse') leave(event.relatedTarget) }}>
      <b aria-hidden="true">i</b><div>{children}{open && live}</div>
    </div>
  </>
}
