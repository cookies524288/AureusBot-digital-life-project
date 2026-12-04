/** 路由进入时以模糊淡入提示页面切换，不遍历页面内的海量节点。 */
export function startRouteEntrance(page: HTMLElement) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const animation = page.animate(
    [
      { opacity: 0, filter: 'blur(5px)', translate: '0 7px' },
      { opacity: 1, filter: 'blur(0)', translate: 'none' },
    ],
    { duration: 360, easing: 'cubic-bezier(.22,.72,.24,1)' },
  )
  function stop() {
    preference.removeEventListener('change', stop)
    animation.cancel()
  }
  preference.addEventListener('change', stop)
  return stop
}
