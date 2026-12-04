const EDGE_ZONE = 24

export function trackScrollbarEdge() {
  let active: Element | null = null
  let frame = 0
  let lastTarget: EventTarget | null = null
  let lastX = 0
  let lastY = 0

  function setActive(element: Element | null) {
    if (active === element) return
    active?.classList.remove('scrollbar-edge')
    active = element
    active?.classList.add('scrollbar-edge')
  }

  function cancelPending() {
    if (frame) {
      cancelAnimationFrame(frame)
      frame = 0
    }
  }

  const clear = () => {
    cancelPending()
    setActive(null)
  }

  function evaluate() {
    frame = 0
    const target = lastTarget
    const scope = target instanceof Element && target.closest('.console-nav, .console-route:not([data-page="people"])')
    if (!scope) return setActive(null)
    for (let node = target as Element; ; ) {
      const vertical = node.scrollHeight > node.clientHeight
      const horizontal = node.scrollWidth > node.clientWidth
      if (vertical || horizontal) {
        const rect = node.getBoundingClientRect()
        const within = lastX >= rect.left && lastX <= rect.right && lastY >= rect.top && lastY <= rect.bottom
        if (within && ((vertical && lastX >= rect.right - EDGE_ZONE) || (horizontal && lastY >= rect.bottom - EDGE_ZONE))) return setActive(node)
      }
      if (node === scope || !node.parentElement) break
      node = node.parentElement
    }
    setActive(null)
  }

  // 用 requestAnimationFrame 节流指针移动，避免高频触发布局测量。
  function move(event: PointerEvent) {
    lastTarget = event.target
    lastX = event.clientX
    lastY = event.clientY
    if (!frame) frame = requestAnimationFrame(evaluate)
  }

  document.addEventListener('pointermove', move, { passive: true })
  document.addEventListener('pointerleave', clear)
  document.addEventListener('scroll', clear, { capture: true, passive: true })
  window.addEventListener('resize', clear)
  return () => {
    document.removeEventListener('pointermove', move)
    document.removeEventListener('pointerleave', clear)
    document.removeEventListener('scroll', clear, true)
    window.removeEventListener('resize', clear)
    clear()
  }
}
