interface RouteEntranceLayers {
  viewport: HTMLElement
  page: HTMLElement
  skeleton: HTMLElement
  blur: HTMLElement
}

function motionDuration(style: CSSStyleDeclaration, name: string) {
  const value = style.getPropertyValue(name).trim()
  return Number.parseFloat(value) * (value.endsWith('ms') ? 1 : 1000)
}

/** 首屏就绪后先显示骨架，再让同一条边缘逐行替换成实际内容。 */
function startRouteEntrance({ viewport, page, skeleton, blur }: RouteEntranceLayers) {
  function showPage() {
    delete page.dataset.routeWaiting
    page.inert = false
  }
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) {
    showPage()
    return
  }
  const style = getComputedStyle(page)
  const duration = motionDuration(style, '--motion-route')
  const fadeDuration = motionDuration(style, '--motion-route-skeleton')
  skeleton.hidden = false
  const fade = skeleton.animate([{ opacity: 0 }, { opacity: 1 }], { duration: fadeDuration, fill: 'both' })
  const animations = [fade]

  fade.onfinish = () => {
    // 边缘多走一段模糊带的高度，让最后三行同样有时间变清晰。
    const reveal = viewport.animate([
      { '--route-reveal-edge': '0%' },
      { '--route-reveal-edge': 'calc(100% + var(--route-reveal-depth))' },
    ], { duration, easing: 'linear', fill: 'both' })
    animations.push(reveal)
    reveal.onfinish = stop
    viewport.dataset.routeRevealing = ''
    blur.hidden = false
    delete page.dataset.routeWaiting
  }

  function stop() {
    preference.removeEventListener('change', stop)
    delete viewport.dataset.routeRevealing
    skeleton.hidden = blur.hidden = true
    for (const animation of animations.splice(0)) {
      animation.onfinish = null
      animation.cancel()
    }
    showPage()
  }
  preference.addEventListener('change', stop)
  return stop
}

export function revealReadyRoute(layers: RouteEntranceLayers, ready: () => boolean, subscribe: (listener: () => void) => () => void) {
  let frame = 0
  let waiting = true
  let stopAnimation: (() => void) | undefined
  const unsubscribe = subscribe(schedule)
  schedule()

  function schedule() {
    cancelAnimationFrame(frame)
    if (!ready()) return
    // 首读完成的通知先于视图更新。留出一帧让最终状态渲染，再解除遮挡。
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        if (!ready()) return
        waiting = false
        unsubscribe()
        stopAnimation = startRouteEntrance(layers)
      })
    })
  }

  return () => {
    cancelAnimationFrame(frame)
    if (waiting) unsubscribe()
    stopAnimation?.()
  }
}
