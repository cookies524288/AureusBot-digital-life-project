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

const SVG_NS = 'http://www.w3.org/2000/svg'
const controlsAndMedia = 'a,button,input,textarea,select,svg,canvas,img,video,[role="button"],[role="img"],[role="tab"],[role="switch"]'
const textBlocks = 'h1,h2,h3,h4,h5,h6,p,label,summary,pre'
const moduleSurfaces = '.ui-card,.ui-panel,.ui-section,.ui-page-header,.ov-tile,.console-timeline-round-group,.console-page-header,.ov-head,[data-motion-module]'
const remainingStatic = 'dialog,script,style,template,defs,iframe'
const maxScannedElements = 4000
const maxModules = 24
const maxAnimatedElements = 120
const moduleBandLimit = 5
const contentBandLimit = 10
const defaultRouteDurationMs = 580
const defaultContentBlurY = 14
const defaultContentBlurX = 4
const defaultModuleBlurY = 18
const defaultModuleBlurX = 5
const defaultRouteOffsetY = 12
const defaultRouteEase = 'cubic-bezier(0.16, 1, 0.3, 1)'

let blurPoolSequence = 0

type ViewportBounds = Pick<DOMRect, 'top' | 'right' | 'bottom' | 'left'>

interface RouteTarget {
  element: Element
  top: number
  filter: string
  opacity: string
}

interface BlurBandSpec {
  id: string
  delay: number
  blurDuration: number
  blurX: number
  blurY: number
}

interface BlurBandRuntime extends BlurBandSpec {
  feBlur: SVGFEGaussianBlurElement
  settled: boolean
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
  const modules: RouteTarget[] = []
  const contents: RouteTarget[] = []
  const pending: { element: Element; clip: ViewportBounds; insideModule: boolean }[] = Array
    .from(page.children, element => ({ element, clip: visible, insideModule: false }))
    .reverse()

  for (let scanned = 0; pending.length && scanned < maxScannedElements; scanned++) {
    const { element, clip, insideModule } = pending.pop()!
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
      contents.push({ element, top: Math.max(bounds.top, clip.top), filter: style.filter, opacity: style.opacity })
      continue
    }

    let nextInsideModule = insideModule
    if (hasBox && bounds.width > 0 && bounds.height > 0 && !insideModule) {
      const isSurfaceContainer = element.parentElement !== page
        && bounds.width >= 120
        && bounds.height >= 40
        && hasVisualSurface(style)
      if (element.matches(moduleSurfaces) || isSurfaceContainer) {
        modules.push({ element, top: Math.max(bounds.top, clip.top), filter: style.filter, opacity: style.opacity })
        nextInsideModule = true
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
      pending.push({ element: children[index], clip: childClip, insideModule: nextInsideModule })
    }
  }

  return {
    modules: modules.sort((left, right) => left.top - right.top).slice(0, maxModules),
    contents: contents.sort((left, right) => left.top - right.top).slice(0, maxAnimatedElements),
  }
}

function easeOutExpo(progress: number) {
  if (progress <= 0) return 0
  if (progress >= 1) return 1
  return (1 - Math.pow(2, -10 * progress)) / (1 - Math.pow(2, -10))
}

function createVerticalBlurPool(bands: BlurBandSpec[]) {
  if (!bands.length || typeof document === 'undefined' || !document.body) {
    return { dispose() {} }
  }
  const svg = document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('aria-hidden', 'true')
  svg.setAttribute('data-aureus-route-blur', '')
  svg.style.position = 'fixed'
  svg.style.width = '0'
  svg.style.height = '0'
  svg.style.pointerEvents = 'none'
  svg.style.overflow = 'hidden'

  const defs = document.createElementNS(SVG_NS, 'defs')
  const runtimes: BlurBandRuntime[] = bands.map(band => {
    const filter = document.createElementNS(SVG_NS, 'filter')
    filter.setAttribute('id', band.id)
    filter.setAttribute('filterUnits', 'objectBoundingBox')
    // 纵向模糊半径较大，扩大滤镜区域避免单行文字上下边缘被裁平。
    filter.setAttribute('x', '-40%')
    filter.setAttribute('y', '-180%')
    filter.setAttribute('width', '180%')
    filter.setAttribute('height', '460%')
    filter.setAttribute('color-interpolation-filters', 'sRGB')

    const feBlur = document.createElementNS(SVG_NS, 'feGaussianBlur')
    feBlur.setAttribute('stdDeviation', `${band.blurX} ${band.blurY}`)
    feBlur.setAttribute('edgeMode', 'none')
    feBlur.setStdDeviation?.(band.blurX, band.blurY)
    filter.appendChild(feBlur)
    defs.appendChild(filter)
    return { ...band, feBlur, settled: false }
  })

  svg.appendChild(defs)
  document.body.appendChild(svg)

  const startTime = performance.now()
  let frame = 0
  let disposed = false

  function tick(now: number) {
    if (disposed) return
    let active = false
    for (const band of runtimes) {
      if (band.settled) continue
      const elapsed = now - startTime - band.delay
      if (elapsed <= 0) {
        band.feBlur.setStdDeviation(band.blurX, band.blurY)
        active = true
      } else if (elapsed < band.blurDuration) {
        const eased = easeOutExpo(elapsed / band.blurDuration)
        const remaining = 1 - eased
        band.feBlur.setStdDeviation(band.blurX * remaining, band.blurY * remaining)
        active = true
      } else {
        band.feBlur.setStdDeviation(0, 0)
        band.settled = true
      }
    }
    if (active) frame = requestAnimationFrame(tick)
  }

  frame = requestAnimationFrame(tick)

  return {
    dispose() {
      disposed = true
      cancelAnimationFrame(frame)
      svg.remove()
    },
  }
}

function assignBands(
  targets: RouteTarget[],
  maxBands: number,
  startDelay: number,
  waveSpan: number,
  blurX: number,
  blurY: number,
  blurDuration: number,
  kind: 'module' | 'content',
  runId: number,
) {
  if (!targets.length) return { bands: [] as BlurBandSpec[], items: [] as { target: RouteTarget; band: BlurBandSpec }[] }
  const minTop = targets[0].top
  const maxTop = targets[targets.length - 1].top
  const span = Math.max(1, maxTop - minTop)
  const bandCount = maxTop === minTop ? 1 : Math.min(maxBands, targets.length)
  const bandMap = new Map<number, BlurBandSpec>()
  const items = targets.map(target => {
    const bandIndex = maxTop === minTop
      ? 0
      : Math.min(bandCount - 1, Math.round(((target.top - minTop) / span) * (bandCount - 1)))
    let band = bandMap.get(bandIndex)
    if (!band) {
      const ratio = bandCount <= 1 ? 0 : bandIndex / (bandCount - 1)
      band = {
        id: `aureus-route-blur-${runId}-${kind}-${bandIndex}`,
        delay: startDelay + ratio * waveSpan,
        blurDuration,
        blurX,
        blurY,
      }
      bandMap.set(bandIndex, band)
    }
    return { target, band }
  })
  return {
    bands: Array.from(bandMap.values()),
    items,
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
  const { modules, contents } = visibleRouteLayers(page)
  if (!modules.length && !contents.length) {
    return { animations: [] as Animation[], latest: undefined as Animation | undefined, dispose() {} }
  }

  const style = getComputedStyle(page)
  const blurY = motionLength(style, '--motion-route-blur', defaultContentBlurY)
  const blurX = motionLength(style, '--motion-route-blur-x', defaultContentBlurX)
  const moduleBlurY = motionLength(style, '--motion-route-module-blur', defaultModuleBlurY)
  const moduleBlurX = motionLength(style, '--motion-route-module-blur-x', defaultModuleBlurX)
  const offsetY = motionLength(style, '--motion-route-offset', defaultRouteOffsetY)
  const easing = style.getPropertyValue('--motion-route-ease').trim() || defaultRouteEase

  const runId = ++blurPoolSequence
  const hasModules = modules.length > 0
  const moduleDuration = duration * 0.42
  const moduleWaveSpan = duration * 0.14
  const contentStartDelay = hasModules ? duration * 0.22 : 0
  const contentDuration = hasModules ? duration * 0.44 : duration * 0.48
  const contentWaveSpan = Math.max(0, duration - contentStartDelay - contentDuration)

  const moduleGroup = assignBands(
    modules,
    moduleBandLimit,
    0,
    moduleWaveSpan,
    moduleBlurX,
    moduleBlurY,
    moduleDuration * 0.85,
    'module',
    runId,
  )
  const contentGroup = assignBands(
    contents,
    contentBandLimit,
    contentStartDelay,
    contentWaveSpan,
    blurX,
    blurY,
    contentDuration * 0.85,
    'content',
    runId,
  )

  const pool = createVerticalBlurPool([...moduleGroup.bands, ...contentGroup.bands])
  const animations: Animation[] = []
  let latest: Animation | undefined
  let latestEnd = -1

  function startGroup(
    items: { target: RouteTarget; band: BlurBandSpec }[],
    itemDuration: number,
    travel: number,
  ) {
    for (const { target: { element, filter, opacity }, band } of items) {
      const baseFilter = filter === 'none' ? '' : `${filter} `
      const filterUrl = `${baseFilter}url(#${band.id})`
      const restFilter = filter === 'none' ? 'none' : filter
      const frames: Keyframe[] = [
        { opacity: 0, translate: `0 ${travel}px`, filter: filterUrl, offset: 0 },
        { opacity, translate: '0 0', filter: filterUrl, offset: 0.99 },
        { opacity, translate: '0 0', filter: restFilter, offset: 1 },
      ]
      const animation = element.animate(frames, {
        duration: itemDuration,
        delay: band.delay,
        easing,
        fill: 'backwards',
      })
      animations.push(animation)
      const end = band.delay + itemDuration
      if (end >= latestEnd) {
        latestEnd = end
        latest = animation
      }
    }
  }

  startGroup(moduleGroup.items, moduleDuration, Math.round(offsetY * 0.85))
  startGroup(contentGroup.items, contentDuration, offsetY)

  return { animations, latest, dispose: () => pool.dispose() }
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
  let disposePool = () => {}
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
  disposePool = result.dispose
  if (result.latest) {
    result.latest.onfinish = stop
    return stop
  }
  stop()
  return undefined

  function stop() {
    preference.removeEventListener('change', stop)
    if (skeleton) skeleton.hidden = true
    disposePool()
    for (const animation of animations.splice(0)) {
      animation.onfinish = null
      animation.cancel()
    }
    showPage()
  }
}

export function revealReadyRoute(layers: RouteEntranceLayers | HTMLElement, ready: () => boolean, subscribe: (listener: () => void) => () => void, reveal: (enter: () => void) => (() => void) | void = enter => enter()) {
  let frame = 0
  let waiting = true
  let stopAnimation: (() => void) | undefined
  let cancelReveal: (() => void) | void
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
        cancelReveal = reveal(() => {
          stopAnimation = 'page' in layers ? startRouteEntrance(layers.page, { skeleton: layers.skeleton }) : startRouteEntrance(layers)
        })
      })
    })
  }

  return () => {
    cancelAnimationFrame(frame)
    if (waiting) unsubscribe()
    cancelReveal?.()
    stopAnimation?.()
  }
}
