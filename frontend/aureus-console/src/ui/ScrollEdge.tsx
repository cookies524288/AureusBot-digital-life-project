import type { ReactNode, UIEvent } from 'react'

import { uiClassName } from './class-name'

export interface ScrollEdgeProps {
  children: ReactNode
  className?: string
  fill?: boolean
}

function markEdges(area: Element) {
  // Overflow may change without resizing the observed boxes. Read the current
  // range before updating either edge and allow for rounded CSS pixel heights.
  const { scrollTop, scrollHeight, clientHeight } = area
  const below = clientHeight > 0 && scrollHeight - clientHeight - scrollTop > 1 &&
    /^(auto|scroll)$/.test(getComputedStyle(area).overflowY)
  area.toggleAttribute('data-scrolled', scrollTop > 0)
  area.toggleAttribute('data-scroll-below', below)
}

function markScrolled({ currentTarget, target }: UIEvent<HTMLDivElement>) {
  if (target instanceof Element && target.parentElement === currentTarget) markEdges(target)
}

function trackEdges(frame: HTMLDivElement) {
  const size = new ResizeObserver(() => {
    for (const area of frame.children) {
      if (area.ariaHidden !== 'true') markEdges(area)
    }
  })
  // A fixed-height viewport does not resize when its content grows. Track its
  // immediate content boxes and rebind only when either level replaces children.
  const changes = new MutationObserver(bind)
  function bind() {
    size.disconnect()
    changes.disconnect()
    changes.observe(frame, { childList: true })
    for (const area of frame.children) {
      if (area.ariaHidden === 'true') continue
      changes.observe(area, { childList: true })
      size.observe(area)
      for (const content of area.children) size.observe(content)
    }
  }
  bind()
  return () => { changes.disconnect(); size.disconnect() }
}

/** Keep the blur outside the scrolling child so it never counts as a list row. */
export function ScrollEdge({ children, className, fill }: ScrollEdgeProps) {
  return <div ref={trackEdges} className={uiClassName('ui-scroll-edge', className)} data-fill={fill || undefined}
    onScrollCapture={markScrolled}>
    {children}
    <div aria-hidden="true" data-edge-blur="" />
  </div>
}
