/** 路由入场允许交互后聚焦，调用方在目标变更或卸载时取消等待。 */
export function focusAfterRouteEntrance(
  target: HTMLElement,
  focus: (target: HTMLElement) => void = element => element.focus(),
): (() => void) | undefined {
  const route = target.closest<HTMLElement>('.console-route')
  if (!route?.inert) {
    focus(target)
    return
  }

  const observer = new MutationObserver(() => {
    if (route.inert) return
    observer.disconnect()
    if (target.isConnected && route.contains(target)) focus(target)
  })
  observer.observe(route, { attributes: true, attributeFilter: ['inert'] })
  return () => observer.disconnect()
}
