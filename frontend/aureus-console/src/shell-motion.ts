/** 路由进入时以模糊淡入提示页面切换，不遍历页面内的海量节点。 */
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
      { opacity: 0, filter: `blur(${style.getPropertyValue('--motion-route-blur').trim()})`,
        translate: `0 ${style.getPropertyValue('--motion-route-offset').trim()}` },
      { opacity: 1, filter: 'blur(0)', translate: 'none' },
    ],
    { duration,
      easing: style.getPropertyValue('--motion-ease').trim() },
  )
  function stop() {
    preference.removeEventListener('change', stop)
    animation.cancel()
  }
  preference.addEventListener('change', stop)
  return stop
}
