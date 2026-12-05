interface RouteEntranceLayers {
  page: HTMLElement
  skeleton: HTMLElement
}

const controlsAndMedia = 'a,button,input,textarea,select,svg,canvas,img,video,[role="button"],[role="img"],[role="tab"],[role="switch"]'
const textBlocks = 'h1,h2,h3,h4,h5,h6,p,label,summary,pre'
const remainingStatic = 'dialog,script,style,template,defs,iframe'
const maxScannedElements = 4000
const maxAnimatedElements = 120
const fadeDurationShare = 0.4
const blurRows = 3

type ViewportBounds = Pick<DOMRect, 'top' | 'right' | 'bottom' | 'left'>

function visibleRouteContent(page: HTMLElement) {
  const visible = page.getBoundingClientRect()
  const targets: { element: Element; top: number; filter: string; opacity: string }[] = []
  const pending: { element: Element; clip: ViewportBounds }[] = Array.from(page.children, element => ({ element, clip: visible })).reverse()
  // 从页面根节点下方开始，保留页面、卡片和图表容器的背景。
  for (let scanned = 0; pending.length && scanned < maxScannedElements; scanned++) {
    const { element, clip } = pending.pop()!
    if (element.matches(remainingStatic)) continue
    const style = getComputedStyle(element)
    if (style.display === 'none' || style.visibility !== 'visible') continue
    const bounds = element.getBoundingClientRect()
    const hasBox = style.display !== 'contents'
    if (hasBox && (bounds.bottom <= clip.top || bounds.top >= clip.bottom
      || bounds.right <= clip.left || bounds.left >= clip.right)) continue

    const children = element.shadowRoot?.children ?? element.children
    if (hasBox && bounds.width > 0 && bounds.height > 0 && (element.matches(controlsAndMedia) ||
      element.matches(textBlocks) || (children.length === 0 && element.textContent?.trim()))) {
      targets.push({ element, top: Math.max(bounds.top, clip.top), filter: style.filter, opacity: style.opacity })
      continue
    }

    // 内层滚动区可能让元素虽在主视口内，却仍处在该区域的可视范围外。
    const clipX = hasBox && style.overflowX !== 'visible'
    const clipY = hasBox && style.overflowY !== 'visible'
    const childClip = clipX || clipY ? {
      top: clipY ? Math.max(clip.top, bounds.top) : clip.top,
      right: clipX ? Math.min(clip.right, bounds.right) : clip.right,
      bottom: clipY ? Math.min(clip.bottom, bounds.bottom) : clip.bottom,
      left: clipX ? Math.max(clip.left, bounds.left) : clip.left,
    } : clip
    for (let index = children.length - 1; index >= 0; index--) {
      pending.push({ element: children[index], clip: childClip })
    }
  }
  return targets.sort((left, right) => left.top - right.top).slice(0, maxAnimatedElements)
}

function animateRouteContent(page: HTMLElement, duration: number, blur: string) {
  const targets = visibleRouteContent(page)
  if (!targets.length) return []
  const style = getComputedStyle(page)
  const rowHeight = Number.parseFloat(style.lineHeight) || Number.parseFloat(style.fontSize) * 1.7
  const firstTop = targets[0].top
  const lastRow = Math.round((targets[targets.length - 1].top - firstTop) / rowHeight)
  const fadeTime = duration * fadeDurationShare
  const step = (duration - fadeTime) / Math.max(lastRow, 1)
  // 透明度可以缓一点。滤镜在接下来约三行入场时就回到元素原本的状态。
  const blurEnd = Math.min(1, blurRows * step / fadeTime)
  return targets.map(({ element, top, filter, opacity }) => {
    const baseFilter = filter === 'none' ? '' : `${filter} `
    const frames: Keyframe[] = [
      { opacity: 0, filter: `${baseFilter}blur(${blur})`, offset: 0 },
      { opacity, filter: `${baseFilter}blur(0px)`, offset: 1 },
    ]
    if (blurEnd < 1) frames.splice(1, 0, { filter: `${baseFilter}blur(0px)`, offset: blurEnd })
    return element.animate(frames, { duration: fadeTime, delay: Math.round((top - firstTop) / rowHeight) * step, fill: 'backwards' })
  })
}

function motionDuration(style: CSSStyleDeclaration, name: string) {
  const value = style.getPropertyValue(name).trim()
  return Number.parseFloat(value) * (value.endsWith('ms') ? 1 : 1000)
}

/** 首屏就绪后先显示骨架，再让实际内容在各自位置从上往下出现。 */
function startRouteEntrance({ page, skeleton }: RouteEntranceLayers) {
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
    delete page.dataset.routeWaiting
    // 同一帧解除隐藏并写入首帧动画，避免先闪出完整内容。
    animations.push(...animateRouteContent(page, duration, style.getPropertyValue('--motion-route-blur').trim()))
    const fadeOut = skeleton.animate([{ opacity: 1, offset: 0 }, { opacity: 0, offset: fadeDuration / duration },
      { opacity: 0, offset: 1 }], { duration, fill: 'both' })
    animations.push(fadeOut)
    fadeOut.onfinish = stop
  }

  function stop() {
    preference.removeEventListener('change', stop)
    skeleton.hidden = true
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
