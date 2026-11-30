const EDGE_ZONE = 24

export function trackScrollbarEdge() {
  let active: Element | null = null
  function setActive(element: Element | null) {
    if (active === element) return
    active?.classList.remove('scrollbar-edge')
    active = element
    active?.classList.add('scrollbar-edge')
  }
  const clear = () => setActive(null)
  function move(event: PointerEvent) {
    const target = event.target
    const scope = target instanceof Element && target.closest('.console-nav, .console-route:not([data-page="people"])')
    if (!scope) return clear()
    for (let node = target as Element; ; ) {
      const vertical = node.scrollHeight > node.clientHeight
      const horizontal = node.scrollWidth > node.clientWidth
      if (vertical || horizontal) {
        const rect = node.getBoundingClientRect()
        const within = event.clientX >= rect.left && event.clientX <= rect.right && event.clientY >= rect.top && event.clientY <= rect.bottom
        if (within && ((vertical && event.clientX >= rect.right - EDGE_ZONE) || (horizontal && event.clientY >= rect.bottom - EDGE_ZONE))) return setActive(node)
      }
      if (node === scope || !node.parentElement) break
      node = node.parentElement
    }
    clear()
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
