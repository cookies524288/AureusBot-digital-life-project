import { currentMotionPreset, watchMotionPreset } from './presets'

const EDGE_ZONE = 24
const SCROLL_HOLD_MS = 650
const FADE_IN_MS = 150
const FADE_OUT_MS = 240
const ALPHA = '--ui-scrollbar-alpha'

interface Thumb {
  alpha: number
  frame: number
  hold?: number
}

function scrollbarOwner(node: HTMLElement) {
  if (!node.hasAttribute('data-edge-owner')) return node
  return node.parentElement?.querySelector<HTMLElement>(':scope > [data-edge-rail]') ?? node
}

function nearEdge(target: Element, x: number, y: number) {
  const scope = target.closest('.console-layout')
  if (!scope) return null
  for (let node: Element | null = target; node && node !== scope; node = node.parentElement) {
    if (!(node instanceof HTMLElement)) continue
    const vertical = node.scrollHeight > node.clientHeight
    const horizontal = node.scrollWidth > node.clientWidth
    if (!vertical && !horizontal) continue
    const rect = node.getBoundingClientRect()
    if (x < rect.left || x > rect.right || y < rect.top || y > rect.bottom) continue
    const style = getComputedStyle(node)
    if (vertical && x >= rect.right - EDGE_ZONE && /^(auto|scroll)$/.test(style.overflowY)) return scrollbarOwner(node)
    if (horizontal && y >= rect.bottom - EDGE_ZONE && /^(auto|scroll)$/.test(style.overflowX)) return node
  }
  return null
}

export function trackScrollbarEdge() {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  const thumbs = new Map<HTMLElement, Thumb>()
  let edge: HTMLElement | null = null
  let frame = 0
  let pointer: PointerEvent | undefined

  function stateFor(node: HTMLElement): Thumb {
    const current = thumbs.get(node)
    if (current) return current
    const thumb = { alpha: 0, frame: 0 }
    thumbs.set(node, thumb)
    return thumb
  }

  // Native scrollbar pseudo-elements do not reliably interpolate transitions.
  // Animate only the thumb color on its owner and reverse from the last painted value.
  function update(node: HTMLElement) {
    const thumb = stateFor(node)
    cancelAnimationFrame(thumb.frame)
    const from = thumb.alpha
    const to = node === edge || thumb.hold !== undefined ? 1 : 0
    const instant = preference.matches || currentMotionPreset('control-feedback') === 'instant'
    const duration = instant ? 0 : (to ? FADE_IN_MS : FADE_OUT_MS) * Math.abs(to - from)
    const start = performance.now()
    function paint(time: number) {
      const progress = duration ? Math.min(1, Math.max(0, (time - start) / duration)) : 1
      thumb.alpha = from + (to - from) * progress
      if (thumb.alpha || progress < 1) node.style.setProperty(ALPHA, String(thumb.alpha))
      else {
        node.style.removeProperty(ALPHA)
        thumbs.delete(node)
      }
      thumb.frame = progress < 1 ? requestAnimationFrame(paint) : 0
    }
    if (duration) thumb.frame = requestAnimationFrame(paint)
    else paint(start)
  }

  function settle() {
    for (const node of thumbs.keys()) update(node)
  }

  function setEdge(node: HTMLElement | null) {
    if (node === edge) return
    const previous = edge
    edge = node
    previous?.classList.remove('scrollbar-edge')
    edge?.classList.add('scrollbar-edge')
    if (previous) update(previous)
    if (edge) update(edge)
  }

  function clear() {
    cancelAnimationFrame(frame)
    frame = 0
    pointer = undefined
    setEdge(null)
  }

  function evaluate() {
    frame = 0
    const target = pointer?.target
    setEdge(pointer && target instanceof Element ? nearEdge(target, pointer.clientX, pointer.clientY) : null)
  }

  function move(event: PointerEvent) {
    if (event.pointerType === 'touch') return clear()
    pointer = event
    if (!frame) frame = requestAnimationFrame(evaluate)
  }

  function scroll(event: Event) {
    const target = event.target
    if (!(target instanceof HTMLElement) || !target.closest('.console-layout')) return
    const node = scrollbarOwner(target)
    const thumb = stateFor(node)
    const held = thumb.hold !== undefined
    window.clearTimeout(thumb.hold)
    thumb.hold = window.setTimeout(() => {
      thumb.hold = undefined
      if (node !== edge) update(node)
    }, SCROLL_HOLD_MS)
    if (!held && node !== edge) update(node)
    if (edge && edge !== node && node.contains(edge) && !frame) frame = requestAnimationFrame(evaluate)
  }

  const unsubscribe = watchMotionPreset('control-feedback', settle)
  preference.addEventListener('change', settle)
  document.addEventListener('pointerdown', move, { passive: true })
  document.addEventListener('pointermove', move, { passive: true })
  document.addEventListener('pointerup', move, { passive: true })
  document.addEventListener('pointerleave', clear)
  document.addEventListener('pointercancel', clear)
  document.addEventListener('scroll', scroll, { capture: true, passive: true })
  window.addEventListener('resize', clear)
  window.addEventListener('blur', clear)
  return () => {
    unsubscribe()
    preference.removeEventListener('change', settle)
    document.removeEventListener('pointerdown', move)
    document.removeEventListener('pointermove', move)
    document.removeEventListener('pointerup', move)
    document.removeEventListener('pointerleave', clear)
    document.removeEventListener('pointercancel', clear)
    document.removeEventListener('scroll', scroll, true)
    window.removeEventListener('resize', clear)
    window.removeEventListener('blur', clear)
    cancelAnimationFrame(frame)
    edge?.classList.remove('scrollbar-edge')
    for (const [node, thumb] of thumbs) {
      cancelAnimationFrame(thumb.frame)
      window.clearTimeout(thumb.hold)
      node.style.removeProperty(ALPHA)
    }
    thumbs.clear()
  }
}
