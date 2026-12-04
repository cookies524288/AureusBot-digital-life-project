/** 轻量路由入场动效：仅做容器级淡入上移，不再遍历海量节点或叠加高斯模糊。 */
export function startRouteEntrance(page: HTMLElement) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const animation = page.animate(
    [{ opacity: 0.96, translate: '0 4px' }, { opacity: 1, translate: 'none' }],
    { duration: 180, easing: 'cubic-bezier(.22,.72,.24,1)' },
  )
  function stop() {
    preference.removeEventListener('change', stop)
    animation.cancel()
  }
  preference.addEventListener('change', stop)
  return stop
}
