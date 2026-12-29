import { useLayoutEffect, useRef } from 'react'

import { startRouteEntrance } from './controller'

/** 首屏已就绪。等标志淡出、两片外壳开始移动时，同步播放页面入场。 */
export function openStartupShell(onReveal?: () => void) {
  const shell = document.getElementById('startup-shell')
  if (!shell || shell.classList.contains('is-opening')) {
    onReveal?.()
    return
  }
  const upper = shell.querySelector<HTMLElement>('.startup-upper')!
  const reveal = (event?: AnimationEvent) => {
    if (event && (event.target !== upper || event.animationName !== 'startup-open-upper')) return
    upper.removeEventListener('animationstart', reveal)
    onReveal?.()
    onReveal = undefined
  }

  shell.style.setProperty('--startup-progress', '100')
  shell.setAttribute('aria-valuenow', '100')
  shell.querySelector('[data-startup-percent]')!.textContent = '100%'
  // 快速就绪时只等开场标题播完，方块循环随时可以退场。
  const title = shell.querySelector('.startup-wordmark')!.getAnimations()[0]
  if (title?.effect) {
    const remaining = Number(title.effect.getComputedTiming().endTime) - Number(title.currentTime)
    shell.style.setProperty('--startup-opening-delay', `${Math.max(0, remaining)}ms`)
  }
  upper.addEventListener('animationstart', reveal)
  shell.classList.add('is-opening')
  // 减少动态效果或材质包关闭动画时，浏览器不会发出 animationend。
  const animations = upper.getAnimations().filter(animation => animation instanceof CSSAnimation && animation.animationName === 'startup-open-upper')
  void Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
    reveal()
    shell.remove()
  })
  return () => { onReveal = undefined }
}

/** 登录和错误页位于主壳之外，在实际卡片挂载后接手同一段入场。 */
export function useStartupPage<T extends HTMLElement = HTMLElement>(ready = true) {
  const ref = useRef<T>(null)
  useLayoutEffect(() => {
    const page = ref.current
    if (!ready || !page || !document.getElementById('startup-shell')) return
    let stop: (() => void) | undefined
    const cancelReveal = openStartupShell(() => { stop = startRouteEntrance(page) })
    return () => { cancelReveal?.(); stop?.() }
  }, [ready])
  return ref
}
