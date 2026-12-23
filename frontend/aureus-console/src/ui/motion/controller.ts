import { currentMotionPreset, type MotionPreset } from './presets'

export {
  applyMotionPresets, currentMotionPreset, DEFAULT_MOTION_PRESETS, MOTION_SLOTS, MOTION_SLOT_NAMES,
  motionPresetAttributes, resetMotionPresets, type MotionPreset, type MotionPresetMap, type MotionSlot,
} from './presets'

interface RouteEntranceLayers {
  page: HTMLElement
  skeleton: HTMLElement
}

interface RouteEntranceOptions {
  skeleton?: HTMLElement
  preset?: MotionPreset<'route-enter'>
}

const focalSelectors = 'h1,h2,.ui-page-header-main,.ov-head,[data-motion-focus]'
const rtlToolbarSelectors = '.ui-page-header-actions,[data-motion-reveal-rtl]'
const controlsAndMedia = 'a,button,input,textarea,select,svg,canvas,img,video,[role="button"],[role="img"],[role="tab"],[role="switch"]'
const textBlocks = 'h3,h4,h5,h6,p,label,summary,pre'
const moduleSurfaces = '.ui-card,.ui-panel,.ov-tile,.console-timeline-round-group,[data-motion-module]'
const remainingStatic = 'dialog,script,style,template,defs,iframe'
const maxScannedElements = 4000
const maxFocalTargets = 8
const maxBodyTargets = 48
const bodyBandLimit = 5
const defaultRouteDurationMs = 500
const defaultFocusBlurPx = 5
const defaultRouteOffsetY = 11
const defaultRouteEase = 'cubic-bezier(0.28, 0.2, 0.23, 1)'

type ViewportBounds = Pick<DOMRect, 'top' | 'right' | 'bottom' | 'left'>

interface RouteTarget {
  element: Element
  top: number
  filter: string
  opacity: string
}

function isTransparentColor(value: string | undefined) {
  return !value || value === 'transparent' || value === 'rgba(0, 0, 0, 0)'
}

function hasVisibleBorder(style: CSSStyleDeclaration) {
  const sides = [
    [style.borderTopWidth, style.borderTopStyle, style.borderTopColor],
    [style.borderRightWidth, style.borderRightStyle, style.borderRightColor],
    [style.borderBottomWidth, style.borderBottomStyle, style.borderBottomColor],
    [style.borderLeftWidth, style.borderLeftStyle, style.borderLeftColor],
  ]
  return sides.some(([width, borderStyle, color]) =>
    Number.parseFloat(width ?? '0') > 0 && borderStyle !== 'none' && !isTransparentColor(color))
}

function hasVisualSurface(style: CSSStyleDeclaration) {
  return !isTransparentColor(style.backgroundColor)
    || hasVisibleBorder(style)
    || Boolean(style.boxShadow && style.boxShadow !== 'none')
}

function visibleRouteLayers(page: HTMLElement) {
  const visible = page.getBoundingClientRect()
  const focalTargets: RouteTarget[] = []
  const rtlToolbars: Element[] = []
  const bodyTargets: RouteTarget[] = []
  const pending: { element: Element; clip: ViewportBounds }[] = Array
    .from(page.children, element => ({ element, clip: visible }))
    .reverse()

  for (let scanned = 0; pending.length && scanned < maxScannedElements; scanned++) {
    const { element, clip } = pending.pop()!
    if (element.matches(remainingStatic)) continue
    const style = getComputedStyle(element)
    if (style.display === 'none' || style.visibility !== 'visible') continue
    const bounds = element.getBoundingClientRect()
    const hasBox = style.display !== 'contents'
    if (hasBox && (bounds.bottom <= clip.top || bounds.top >= clip.bottom
      || bounds.right <= clip.left || bounds.left >= clip.right)) continue

    const target: RouteTarget = {
      element,
      top: Math.max(bounds.top, clip.top),
      filter: style.filter,
      opacity: style.opacity,
    }

    if (hasBox && bounds.width > 0 && bounds.height > 0 && element.matches(focalSelectors)) {
      focalTargets.push(target)
      continue
    }

    if (hasBox && bounds.width > 0 && bounds.height > 0 && element.matches(rtlToolbarSelectors)) {
      rtlToolbars.push(element)
      continue
    }

    const children = element.shadowRoot?.children ?? element.children
    if (hasBox && bounds.width > 0 && bounds.height > 0) {
      const isSurfaceContainer = element.parentElement !== page
        && bounds.width >= 120
        && bounds.height >= 40
        && hasVisualSurface(style)
        && !element.querySelector?.(focalSelectors)
      if (element.matches(moduleSurfaces) || isSurfaceContainer) {
        bodyTargets.push(target)
        continue
      }
      if (element.matches(controlsAndMedia) || element.matches(textBlocks)
        || (children.length === 0 && element.textContent?.trim())) {
        bodyTargets.push(target)
        continue
      }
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

  return {
    focalTargets: focalTargets.sort((left, right) => left.top - right.top).slice(0, maxFocalTargets),
    rtlToolbars,
    bodyTargets: bodyTargets.sort((left, right) => left.top - right.top).slice(0, maxBodyTargets),
  }
}

function motionDuration(style: CSSStyleDeclaration, name: string, fallback: number) {
  const value = style.getPropertyValue(name).trim()
  if (!value) return fallback
  const parsed = Number.parseFloat(value)
  if (!Number.isFinite(parsed)) return fallback
  return parsed * (value.endsWith('ms') ? 1 : 1000)
}

function motionLength(style: CSSStyleDeclaration, name: string, fallback: number) {
  const value = style.getPropertyValue(name).trim()
  if (!value) return fallback
  const parsed = Number.parseFloat(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function animateRouteLayers(page: HTMLElement, duration: number) {
  const { focalTargets, rtlToolbars, bodyTargets } = visibleRouteLayers(page)
  if (!focalTargets.length && !rtlToolbars.length && !bodyTargets.length) {
    return { animations: [] as Animation[], latest: undefined as Animation | undefined }
  }

  const style = getComputedStyle(page)
  const blurPx = motionLength(style, '--motion-route-blur', defaultFocusBlurPx)
  const offsetY = motionLength(style, '--motion-route-offset', defaultRouteOffsetY)
  const easing = style.getPropertyValue('--motion-route-ease').trim() || defaultRouteEase

  const animations: Animation[] = []
  let latest: Animation | undefined
  let latestEnd = -1

  function record(animation: Animation, end: number) {
    animations.push(animation)
    if (end >= latestEnd) {
      latestEnd = end
      latest = animation
    }
  }

  // 焦点层（主标题/核心头图）：GPU 原生各向同性模糊 + 微缩合焦，前半段先拉起透明度，后半段柔和收净模糊。
  const focalDuration = Math.round(duration * 0.92)
  const focalOffset = Math.max(2, Math.round(offsetY))
  for (const [index, { element, filter, opacity }] of focalTargets.entries()) {
    const baseFilter = !filter || filter === 'none' ? '' : `${filter} `
    const restFilter = !filter || filter === 'none' ? 'none' : filter
    const blurFilter = `${baseFilter}blur(${blurPx}px)`
    const midBlurFilter = `${baseFilter}blur(${(blurPx * 0.27).toFixed(1)}px)`
    const targetOpacity = Number.parseFloat(opacity || '1')
    const midOpacity = String(Number.isFinite(targetOpacity) ? Number((targetOpacity * 0.88).toFixed(3)) : 0.88)
    const frames: Keyframe[] = [
      { opacity: 0, filter: blurFilter, scale: '0.997', translate: `0 ${focalOffset}px`, offset: 0 },
      { opacity: midOpacity, filter: midBlurFilter, scale: '0.999', translate: '0 1px', offset: 0.84 },
      { opacity, filter: restFilter, scale: '1', translate: '0 0', offset: 1 },
    ]
    const delay = index * 20
    record(element.animate(frames, { duration: focalDuration, delay, easing, fill: 'backwards' }), delay + focalDuration)
  }

  // 同框工具条（页头动作/聊天操作栏）：外框锚定，内部子项从右到左裁剪展开并轻推就位。
  if (rtlToolbars.length) {
    const startDelay = focalTargets.length ? Math.round(duration * 0.06) : 0
    const toolbarDuration = Math.round(duration * 0.72)
    for (const toolbar of rtlToolbars) {
      const items = Array.from(toolbar.children).filter(child => {
        if (child.matches(remainingStatic)) return false
        const childStyle = getComputedStyle(child)
        if (childStyle.display === 'none' || childStyle.visibility !== 'visible') return false
        const childBounds = child.getBoundingClientRect()
        return childBounds.width > 0 && childBounds.height > 0
      }).reverse()
      for (const [index, item] of items.entries()) {
        const childOpacity = getComputedStyle(item).opacity || '1'
        const frames: Keyframe[] = [
          { opacity: 0, clipPath: 'inset(0 0 0 100%)', translate: '12px 0' },
          { opacity: childOpacity, clipPath: 'inset(0 0 0 0%)', translate: '0 0' },
        ]
        const delay = startDelay + index * 40
        record(item.animate(frames, { duration: toolbarDuration, delay, easing, fill: 'backwards' }), delay + toolbarDuration)
      }
    }
  }

  // 主体/模块层：保持零模糊锐利文字与边框，按纵向位置分最多 5 档轻浮错峰。
  if (bodyTargets.length) {
    const minTop = bodyTargets[0].top
    const maxTop = bodyTargets[bodyTargets.length - 1].top
    const span = Math.max(1, maxTop - minTop)
    const bandCount = maxTop === minTop ? 1 : Math.min(bodyBandLimit, bodyTargets.length)
    const startDelay = focalTargets.length ? Math.round(duration * 0.14) : 0
    const waveSpan = Math.min(140, Math.round(duration * 0.35))
    const bodyDuration = Math.round(duration * 0.8)

    for (const { element, top, opacity } of bodyTargets) {
      const bandIndex = maxTop === minTop
        ? 0
        : Math.min(bandCount - 1, Math.round(((top - minTop) / span) * (bandCount - 1)))
      const ratio = bandCount <= 1 ? 0 : bandIndex / (bandCount - 1)
      const delay = Math.round(startDelay + ratio * waveSpan)
      const frames: Keyframe[] = [
        { opacity: 0, translate: `0 ${offsetY}px` },
        { opacity, translate: '0 0' },
      ]
      record(element.animate(frames, { duration: bodyDuration, delay, easing, fill: 'backwards' }), delay + bodyDuration)
    }
  }

  return { animations, latest }
}

/** 首屏就绪后按当前预设入场，画廊也可为单个样本指定预设。 */
export function startRouteEntrance(page: HTMLElement, options: RouteEntranceOptions = {}): (() => void) | undefined {
  const { skeleton, preset = currentMotionPreset('route-enter') } = options
  function showPage() {
    delete page.dataset.routeWaiting
    page.inert = false
  }
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches || preset === 'instant') {
    if (skeleton) skeleton.hidden = true
    showPage()
    return
  }
  const style = getComputedStyle(page)
  const duration = motionDuration(style, '--motion-route', defaultRouteDurationMs)
  const animations: Animation[] = []
  preference.addEventListener('change', stop)

  if (preset !== 'blur-reveal') {
    const opacity = style.opacity
    const frames = preset === 'slide-up'
      ? [{ opacity: 0, translate: `0 ${style.getPropertyValue('--motion-route-offset').trim()}` }, { opacity, translate: '0 0' }]
      : [{ opacity: 0 }, { opacity }]
    showPage()
    const animation = page.animate(frames, { duration })
    animations.push(animation)
    animation.onfinish = stop
    return stop
  }

  if (skeleton) skeleton.hidden = true
  // 同一帧解除隐藏并写入首帧动画，避免先闪出完整内容。
  delete page.dataset.routeWaiting
  const result = animateRouteLayers(page, duration)
  animations.push(...result.animations)
  if (result.latest) {
    result.latest.onfinish = stop
    return stop
  }
  stop()
  return undefined

  function stop() {
    preference.removeEventListener('change', stop)
    if (skeleton) skeleton.hidden = true
    for (const animation of animations.splice(0)) {
      animation.onfinish = null
      animation.cancel()
    }
    showPage()
  }
}

export function revealReadyRoute(layers: RouteEntranceLayers | HTMLElement, ready: () => boolean, subscribe: (listener: () => void) => () => void, reveal: (enter: () => void) => (() => void) | void = enter => enter(), maxWaitMs?: number) {
  let frame = 0
  let waiting = true
  let stopAnimation: (() => void) | undefined
  let cancelReveal: (() => void) | void
  let fallbackTimer: ReturnType<typeof setTimeout> | undefined
  const unsubscribe = subscribe(schedule)

  function finishReveal() {
    if (!waiting) return
    waiting = false
    clearTimeout(fallbackTimer)
    fallbackTimer = undefined
    cancelAnimationFrame(frame)
    unsubscribe()
    cancelReveal = reveal(() => {
      stopAnimation = 'page' in layers ? startRouteEntrance(layers.page, { skeleton: layers.skeleton }) : startRouteEntrance(layers)
    })
  }

  if (maxWaitMs !== undefined && maxWaitMs > 0) {
    fallbackTimer = setTimeout(finishReveal, maxWaitMs)
  }
  schedule()

  function schedule() {
    cancelAnimationFrame(frame)
    if (!ready()) return
    // A route can confirm its first view is already in the DOM when the read settles.
    const page = 'page' in layers ? layers.page : layers
    if (page.firstElementChild?.hasAttribute('data-route-ready')) {
      finishReveal()
      return
    }
    // 首读完成的通知先于视图更新。留出一帧让最终状态渲染，再解除遮挡。
    frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        if (!ready()) return
        finishReveal()
      })
    })
  }

  return () => {
    clearTimeout(fallbackTimer)
    fallbackTimer = undefined
    cancelAnimationFrame(frame)
    if (waiting) unsubscribe()
    waiting = false
    cancelReveal?.()
    stopAnimation?.()
  }
}
