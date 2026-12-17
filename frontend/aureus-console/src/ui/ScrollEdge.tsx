import type { ReactNode, UIEvent } from 'react'

import { uiClassName } from './class-name'

export interface ScrollEdgeProps {
  children: ReactNode
  className?: string
  fill?: boolean
}

function markScrolled({ currentTarget, target }: UIEvent<HTMLDivElement>) {
  if (target instanceof HTMLElement && target.parentElement === currentTarget) {
    target.toggleAttribute('data-scrolled', target.scrollTop > 0)
  }
}

/** Keep the blur outside the scrolling child so it never counts as a list row. */
export function ScrollEdge({ children, className, fill }: ScrollEdgeProps) {
  return <div className={uiClassName('ui-scroll-edge', className)} data-fill={fill || undefined}
    onScrollCapture={markScrolled}>{children}</div>
}
