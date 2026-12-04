const groups = '.ov-slot,.og-cables,.og-node,.console-timeline-item,[data-chat-entry],.console-chat-compose,tr,.console-page-empty,[data-reveal]'
const textElements = 'p,h1,h2,h3,h4,label,summary'
const excluded = 'script,style,template,svg,button,input,select,textarea'
const speed = 1.3

export function startRouteEntrance(page: HTMLElement) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const animations = new Set<Animation>()
  const watched = new WeakSet<Element>()
  let remaining = 120
  function play(element: Element, frames: Keyframe[], timing: KeyframeAnimationOptions) {
    const animation = element.animate(frames, timing)
    animations.add(animation)
    animation.onfinish = animation.oncancel = () => animations.delete(animation)
  }
  function scan() {
    const bounds = page.getBoundingClientRect()
    const targets: { element: Element; top: number }[] = []
    const pending = Array.from(page.children).reverse()
    for (let visited = 0; pending.length && remaining && visited < 4000; visited++) {
      const element = pending.pop()!
      if (element.matches(excluded)) continue
      const rect = element.getBoundingClientRect()
      if (!rect.width || !rect.height || rect.bottom <= bounds.top || rect.top >= bounds.bottom || rect.right <= bounds.left || rect.left >= bounds.right) continue
      if (element.matches(groups + ',' + textElements) || Array.from(element.childNodes).some(child => child.nodeType === Node.TEXT_NODE && child.textContent?.trim())) {
        if (!watched.has(element)) {
          remaining--
          watched.add(element)
          targets.push({ element, top: rect.top })
        }
      } else {
        for (let index = element.children.length - 1; index >= 0; index--) pending.push(element.children[index])
      }
    }
    let lastTop = -Infinity, delay = -54
    for (const { element, top } of targets.sort((left, right) => left.top - right.top)) {
      if (top - lastTop > 12) { lastTop = top; delay = Math.min(324, delay + 54) }
      const rise = element.matches('.ov-slot,.og-node,.og-cables') ? 'none' : '0 5px'
      play(element, [{ opacity: 0, filter: 'blur(5px)', translate: rise }, { opacity: 1, filter: 'none', translate: 'none' }],
        { duration: 720 / speed, delay: delay / speed, easing: 'cubic-bezier(.22,.72,.24,1)', fill: 'backwards' })
    }
  }
  const frame = requestAnimationFrame(scan)
  function onHistoryPage(event: MouseEvent) {
    if (event.target instanceof Element && event.target.closest('.console-chat-pages button')) cancelAnimationFrame(frame)
  }
  page.addEventListener('click', onHistoryPage, true)
  play(page, [{ opacity: 0 }, { opacity: 1 }], { duration: 520 / speed, easing: 'ease-out' })
  preference.addEventListener('change', stop)
  function stop() {
    preference.removeEventListener('change', stop)
    page.removeEventListener('click', onHistoryPage, true)
    cancelAnimationFrame(frame)
    for (const animation of animations) animation.cancel()
    animations.clear()
  }
  return stop
}
