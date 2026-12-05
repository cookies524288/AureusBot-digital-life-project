// 三倍高的渐变在贴底时完全透明，移至顶部时完全可见。
const routeMask = 'linear-gradient(to bottom, black 35%, transparent 65%)'
const routeMaskSize = '100% 300%'

/** 推进视口内的渐变遮罩，让下方内容晚于上方显现。 */
export function startRouteEntrance(page: HTMLElement) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const style = getComputedStyle(page)
  const routeDuration = style.getPropertyValue('--motion-route').trim()
  const duration = routeDuration.endsWith('ms')
    ? Number.parseFloat(routeDuration)
    : Number.parseFloat(routeDuration) * 1000
  const animation = page.animate(
    [
      { maskImage: routeMask, maskSize: routeMaskSize, maskPosition: '50% 100%',
        filter: `blur(${style.getPropertyValue('--motion-route-blur').trim()})`,
        translate: `0 ${style.getPropertyValue('--motion-route-offset').trim()}` },
      { maskImage: routeMask, maskSize: routeMaskSize, maskPosition: '50% 0%', filter: 'blur(0)', translate: 'none' },
    ],
    { duration, easing: 'linear', fill: 'backwards' },
  )
  function removeListener() { preference.removeEventListener('change', stop) }
  function stop() {
    removeListener()
    animation.cancel()
  }
  animation.onfinish = removeListener
  preference.addEventListener('change', stop)
  return stop
}

export function revealReadyRoute(page: HTMLElement, ready: () => boolean, subscribe: (listener: () => void) => () => void) {
  let frame = 0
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
        unsubscribe()
        stopAnimation = startRouteEntrance(page)
        delete page.dataset.routeWaiting
        page.inert = false
      })
    })
  }

  return () => {
    cancelAnimationFrame(frame)
    if (stopAnimation) stopAnimation()
    else unsubscribe()
  }
}
