import { useEffectEvent, useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react'

import { Button } from './Button'
import { ScrollEdge } from './ScrollEdge'
import './media-grid.css'

export function mediaPageLayout(columns: number, height: number, rowHeight: number, gap: number) {
  const rows = Math.max(1, Math.floor((height + gap) / (rowHeight + gap)))
  return { rows, capacity: Math.min(100, columns * rows) }
}

export function useMediaLayout(grid: RefObject<HTMLDivElement | null>, enabled: boolean, size: string,
  onMeasure: (layout: ReturnType<typeof mediaPageLayout>, previousCapacity: number) => void) {
  const measure = useEffectEvent(onMeasure)
  useLayoutEffect(() => {
    const element = grid.current
    if (!enabled || !element) return
    let previous = 0
    const observer = new ResizeObserver(([entry]) => {
      if (!entry.contentRect.width) return
      const style = getComputedStyle(element)
      const next = mediaPageLayout(style.gridTemplateColumns.split(' ').length, entry.contentRect.height,
        parseFloat(style.gridAutoRows), parseFloat(style.rowGap))
      measure(next, previous)
      previous = next.capacity
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [grid, enabled, size])
}

export type MediaSize = 'small' | 'medium' | 'large'

export function MediaBrowser({ children, label }: { children: ReactNode; label: string }) {
  return <div className="ui-media-browser" role="region" aria-label={label}>{children}</div>
}

export function MediaAttributes({ values, truncate }: { values: readonly ReactNode[]; truncate?: number }) {
  return <span>{values.map((value, index) =>
    <span key={index} data-truncate={index === truncate || undefined}>{value}</span>)}</span>
}

export function MediaGrid({ label, size, grid, busy, empty, children }: {
  label: string; size?: MediaSize; grid: RefObject<HTMLDivElement | null>; busy?: boolean
  empty?: ReactNode; children?: ReactNode
}) {
  return <ScrollEdge fill>
    <div className="ui-media-grid" role="region" aria-label={label} ref={grid}
      data-size={size} tabIndex={0} aria-busy={busy}>
      {empty || children}
    </div>
  </ScrollEdge>
}

/** Keep only the measured box when a permission check removes its private children. */
export function useProtectedHeight<Element extends HTMLElement = HTMLDivElement>(checking?: boolean) {
  const ref = useRef<Element>(null)
  const height = useRef('')
  useLayoutEffect(() => {
    const node = ref.current
    if (!node || checking === undefined) return
    if (checking) {
      node.style.minHeight = height.current
      return () => { node.style.minHeight = '' }
    }
    const measure = () => { height.current = getComputedStyle(node).height }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [checking])
  return ref
}

export function MediaCard({ title, preview, description, onOpen, disabled, checking }: {
  disabled?: boolean; checking?: boolean
  title: string; preview: ReactNode; description?: ReactNode; onOpen: () => void
}) {
  const ref = useProtectedHeight<HTMLButtonElement>(checking)
  return <div data-surface-frame="media">
    <Button framed className="ui-media-card" aria-haspopup="dialog" onClick={onOpen}
      ref={ref} disabled={disabled || checking} aria-busy={checking}
      aria-label={checking ? '正在核对图片权限' : description ? undefined : title}>
      <span className="ui-media-frame">{!checking && preview}</span>
      {!checking && <strong className="ui-media-label">{title}</strong>}
      {!checking && description && <span className="ui-media-description">{description}</span>}
    </Button>
  </div>
}

export function MediaPager({ visible, children }: { visible: boolean; children: ReactNode }) {
  return <div className="ui-media-pager" inert={!visible}>{children}</div>
}
