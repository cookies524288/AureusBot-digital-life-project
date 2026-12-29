import { useEffect, type RefObject } from 'react'

import { currentMotionPreset, watchMotionPreset } from './presets'

const trackingRadius = 480

/** Measure the stationary parent, never the rotating surface itself. */
function tilt(surface: HTMLElement, pointer: PointerEvent): string {
  const target = surface.parentElement!
  if (target.hasAttribute('data-dragging') || target.matches(':disabled, [aria-disabled=true]')) return ''
  const rect = target.getBoundingClientRect()
  const dx = pointer.clientX - rect.x - rect.width / 2
  const dy = pointer.clientY - rect.y - rect.height / 2
  const distance = Math.hypot(Math.max(0, Math.abs(dx) - rect.width / 2), Math.max(0, Math.abs(dy) - rect.height / 2))
  if (!rect.width || !rect.height || distance >= trackingRadius) return ''
  const fraction = 1 - distance / trackingRadius
  const horizontal = dx * 2 / rect.width
  const vertical = dy * 2 / rect.height
  const limit = surface.dataset.kind === 'node' ? 13 : Math.min(8, 1800 / rect.width)
  const angle = limit * fraction ** 2 * (3 - 2 * fraction) / Math.max(1, Math.hypot(horizontal, vertical))
  return `rotateX(${(-vertical * angle).toFixed(2)}deg) rotateY(${(horizontal * angle).toFixed(2)}deg)`
}

export function useTileTracking(ref: RefObject<HTMLElement | null>, kind: 'interactive' | 'surface' = 'interactive') {
  useEffect(() => {
    const root = ref.current!
    // Nested links and graph nodes keep their own tracking owner.
    const selector = kind === 'surface'
      ? ':scope > * > .ui-tile[data-kind="surface"]'
      : '.ui-tile:not([data-kind="surface"])'
    const page = root.closest<HTMLElement>('.console-route') ?? root
    const preference = matchMedia('(prefers-reduced-motion: reduce)')
    const enabled = () => !preference.matches && currentMotionPreset('card-hover') !== 'none'
    let pointer: PointerEvent | undefined
    let frame = 0
    function paint() {
      frame = 0
      const tiles = Array.from(root.querySelectorAll<HTMLElement>(selector))
      const angles = tiles.map(tile => pointer ? tilt(tile, pointer) : '')
      root.toggleAttribute('data-tracking', !!pointer)
      tiles.forEach((tile, index) => tile.style.setProperty('--ui-tilt', angles[index]))
    }
    function clear() {
      if (!pointer) return
      pointer = undefined
      cancelAnimationFrame(frame)
      paint()
    }
    function schedule() {
      if (!frame && pointer) frame = requestAnimationFrame(paint)
    }
    function track(event: PointerEvent) {
      if (!event.isPrimary) return
      if (event.pointerType === 'touch' || !enabled()) return clear()
      pointer = event
      schedule()
    }
    const unsubscribe = watchMotionPreset('card-hover', clear)
    page.addEventListener('pointerover', track)
    page.addEventListener('pointermove', track)
    page.addEventListener('pointerleave', clear)
    page.addEventListener('pointercancel', clear)
    page.addEventListener('scroll', schedule, { passive: true })
    preference.addEventListener('change', clear)
    window.addEventListener('blur', clear)
    return () => {
      unsubscribe()
      cancelAnimationFrame(frame)
      page.removeEventListener('pointerover', track)
      page.removeEventListener('pointermove', track)
      page.removeEventListener('pointerleave', clear)
      page.removeEventListener('pointercancel', clear)
      page.removeEventListener('scroll', schedule)
      preference.removeEventListener('change', clear)
      window.removeEventListener('blur', clear)
    }
  }, [ref, kind])
}
