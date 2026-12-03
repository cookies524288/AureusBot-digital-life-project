const groups = '.ov-slot,.og-cables,.og-node,.console-timeline-item,[data-chat-entry],.console-chat-compose,tr,.console-page-empty,[data-reveal],.console-page-card,.console-page-header,.monitor-card,.prompts-directory,.prompts-editor,.models-table-wrap,.cfg-layout,.inbox-catalog-tiles'
const textElements = 'p,h1,h2,h3,h4,label,summary'
const excluded = 'script,style,template,svg,button,input,select,textarea'
const maxTargets = 36

/** 切页入场：整页短淡入 + 首屏主要块轻微上浮错峰；不做模糊，避免页面像空白。 */
export function startRouteEntrance(page: HTMLElement) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const animations = new Set<Animation>()

  function play(element: Element, frames: Keyframe[], timing: KeyframeAnimationOptions) {
    const animation = element.animate(frames, timing)
    animations.add(animation)
    animation.onfinish = animation.oncancel = () => animations.delete(animation)
    return animation
  }

  play(page, [{ opacity: 0 }, { opacity: 1 }], {
    duration: 180,
    easing: 'ease-out',
    fill: 'backwards',
  })

  const frame = requestAnimationFrame(() => {
    const bounds = page.getBoundingClientRect()
    const targets = [...page.querySelectorAll<HTMLElement>(`${groups},${textElements}`)]
      .filter(element => !element.matches(excluded) && !element.closest('svg') && !element.closest('button')
        && element.getClientRects().length)
      .map(element => ({ element, top: element.getBoundingClientRect().top }))
      .filter(({ top }) => top > bounds.top - 40 && top < bounds.bottom)
      .sort((left, right) => left.top - right.top)
      .slice(0, maxTargets)
    targets.forEach(({ element }, index) => {
      play(element, [{ opacity: 0, translate: '0 6px' }, { opacity: 1, translate: 'none' }], {
        duration: 260,
        delay: Math.min(90, index * 16),
        easing: 'cubic-bezier(.22,.72,.24,1)',
        fill: 'backwards',
      })
    })
  })

  preference.addEventListener('change', stop)
  function stop() {
    preference.removeEventListener('change', stop)
    cancelAnimationFrame(frame)
    for (const animation of animations) animation.cancel()
    animations.clear()
  }
  return stop
}
