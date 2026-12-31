import { currentMotionPreset, watchMotionPreset, type MotionPreset } from './presets'

export {
  applyMotionPresets, currentMotionPreset, DEFAULT_MOTION_PRESETS, MOTION_SLOTS, MOTION_SLOT_NAMES,
  motionPresetAttributes, resetMotionPresets, type MotionPreset, type MotionPresetMap, type MotionSlot,
} from './presets'

/** A zero duration prevents future transitions, but does not end a running one. */
export function watchNavigation(nav: HTMLElement) {
  return watchMotionPreset('nav-expand', () => {
    if (currentMotionPreset('nav-expand') !== 'instant') return
    for (const target of [nav, nav.nextElementSibling]) {
      for (const animation of target?.getAnimations({ subtree: true }) ?? []) {
        if (animation instanceof CSSTransition) animation.cancel()
      }
    }
  })
}

/** 换列比同列移动距离长，叠加位移以保留卡片自身的入场和悬停效果。 */
export function animateReflow(element: HTMLElement, x: number, y: number): Animation {
  return element.animate(
    [{ translate: `${x}px ${y}px` }, { translate: '0px 0px' }],
    { duration: x ? 340 : 240, easing: 'cubic-bezier(.22,.8,.3,1)', composite: 'add' },
  )
}

interface RouteEntranceOptions {
  switching?: boolean
  preset?: MotionPreset<'route-enter'>
}

const focalSelectors = 'h1,h2,.ui-page-header-main,[data-motion-focus]'
const rtlToolbarSelectors = '.ui-page-header-actions,[data-motion-reveal-rtl]'
const controlsAndMedia = 'a,button,input,textarea,select,svg,canvas,img,video,[role="button"],[role="img"],[role="tab"],[role="switch"]'
const textBlocks = 'h3,h4,h5,h6,p,label,summary,pre'
const moduleSurfaces = '.ui-card,.ui-panel,.ui-dashboard-tile,[data-motion-module]'
const switchRows = 'li,tr,.ui-setting-row,.ui-message,.ui-stage-row,.ui-card-heading,.ui-readout,.ui-outcome'
const switchMedia = '.ui-media-card,.ui-card[data-variant="preview"],img,video,canvas,[role="img"]'
const remainingStatic = 'dialog,script,style,template,defs,iframe'
const maxScannedElements = 4000
const maxFocalTargets = 8
const maxBodyTargets = 48
const bodyBandLimit = 5
const defaultRouteDurationMs = 500
const defaultFocusBlurPx = 5
const switchRisePx = 12
const defaultRouteEase = 'cubic-bezier(0.28, 0.2, 0.23, 1)'

type ViewportBounds = Pick<DOMRect, 'top' | 'right' | 'bottom' | 'left'>

interface RouteTarget {
  element: Element
  top: number
  canRise: boolean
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

function visibleRouteLayers(page: HTMLElement, switching: boolean, roots?: ArrayLike<Element>) {
  const visible = page.getBoundingClientRect()
  const focalTargets: RouteTarget[] = []
  const rtlToolbars: Element[] = []
  const bodyTargets: RouteTarget[] = []
  const pending: { element: Element; clip: ViewportBounds }[] = Array
    .from(roots ?? page.children, element => ({ element, clip: visible }))
    .reverse()

  for (let scanned = 0; pending.length && scanned < maxScannedElements; scanned++) {
    const { element, clip } = pending.pop()!
    if (element.matches(remainingStatic)) continue
    if (roots && element.matches('.ui-page-header, .ui-tab-list, .ui-directory-back, .ui-loading-dots, .ui-sr-only, [role="navigation"]')) continue
    const style = getComputedStyle(element)
    if (style.display === 'none' || style.visibility !== 'visible') continue
    const bounds = element.getBoundingClientRect()
    const hasBox = style.display !== 'contents'
    if (hasBox && (bounds.bottom <= clip.top || bounds.top >= clip.bottom
      || bounds.right <= clip.left || bounds.left >= clip.right)) continue

    const target: RouteTarget = {
      element,
      top: Math.max(bounds.top, clip.top),
      // 预留边框和亚像素取整的余量，避免首帧越界撑出滚动条。
      canRise: Math.floor(clip.bottom - bounds.bottom) >= switchRisePx + 2,
      filter: style.filter,
      opacity: style.opacity,
    }

    if (hasBox && bounds.width > 0 && bounds.height > 0 && element.matches(switching ? 'h1,[data-motion-focus]' : focalSelectors)) {
      focalTargets.push(target)
      continue
    }

    if (!switching && hasBox && bounds.width > 0 && bounds.height > 0 && element.matches(rtlToolbarSelectors)) {
      rtlToolbars.push(element)
      continue
    }

    const children = element.shadowRoot?.children ?? element.children
    if (hasBox && bounds.width > 0 && bounds.height > 0) {
      // 切页以段落、列表项和独立卡片为单位，容器与子项不叠加滤镜。
      const isSurfaceContainer = !switching && element.parentElement !== page
        && bounds.width >= 120
        && bounds.height >= 40
        && hasVisualSurface(style)
        && !element.querySelector?.(focalSelectors)
      const grouped = switching && element.matches(`h2,${switchRows},${switchMedia},${rtlToolbarSelectors}`)
      const standalone = element.matches(moduleSurfaces)
        && (!switching || !element.querySelector(`${switchRows},p,${moduleSurfaces}`))
      if (grouped || standalone || isSurfaceContainer) {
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

export function motionDuration(style: CSSStyleDeclaration, name: string, fallback: number) {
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

// Backwards fill applies throughout the stagger delay, even across a missed paint.
// Keep the first view readable and respect each element's own resting opacity.
function staggerFrames(opacity: string): Keyframe[] {
  return [{ opacity: Number(opacity) * 0.72 }, { opacity }]
}

function animateRouteSwitch(
  headings: RouteTarget[], content: RouteTarget[], duration: number,
  record: (animation: Animation, end: number) => void,
) {
  // 按示例中标题亮度和纵向位移的逐帧变化拟合。材质包可等比调整节奏。
  const speed = duration / defaultRouteDurationMs
  const focusDuration = 600 * speed
  const easing = 'cubic-bezier(0.22, 0.8, 0.3, 1)'
  function focus({ element, filter, opacity, canRise }: RouteTarget, delayMs: number, rise: boolean) {
    const delay = delayMs * speed
    const base = filter && filter !== 'none' ? filter + ' ' : ''
    const frames: Keyframe[] = [
      { opacity: 0, filter: base + 'blur(8px)' },
      { opacity, filter: filter || 'none' },
    ]
    // 目录整列保持一致，其他内容仅在底部空间充足时上浮。
    if (rise && canRise && !element.closest?.('.ui-editor-entries')) {
      frames[0].translate = `0 ${switchRisePx}px`
      frames[1].translate = '0 0'
    }
    const animation = element.animate(frames, { duration: focusDuration, delay, easing, fill: 'backwards' })
    record(animation, delay + focusDuration)
  }

  for (const heading of headings) focus(heading, 0, true)
  let row = -1
  let rowTop = -Infinity
  let media = 0
  for (const target of content) {
    if (target.element.matches(switchMedia)) {
      focus(target, Math.min(300, 120 + 80 * media++), false)
    } else if (target.element.matches(rtlToolbarSelectors)) {
      focus(target, 50, false)
    } else {
      // 同行对齐；长列表的最后一组也在 300ms 内开始入场。
      if (target.top - rowTop > 8) {
        row++
        rowTop = target.top
      }
      const delay = headings.length ? (row === 0 ? 50 : 90 + row * 50) : row * 50
      focus(target, Math.min(300, delay), true)
    }
  }
}

function animateRouteLayers(page: HTMLElement, duration: number, switching: boolean, roots?: ArrayLike<Element>) {
  const { focalTargets, rtlToolbars, bodyTargets } = visibleRouteLayers(page, switching, roots)
  if (!focalTargets.length && !rtlToolbars.length && !bodyTargets.length) {
    return { animations: [] as Animation[], latest: undefined as Animation | undefined }
  }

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

  if (switching) {
    animateRouteSwitch(focalTargets, bodyTargets, duration, record)
    return { animations, latest }
  }
  const style = getComputedStyle(page)
  const blurPx = motionLength(style, '--motion-route-blur', defaultFocusBlurPx)
  const easing = style.getPropertyValue('--motion-route-ease').trim() || defaultRouteEase

  // Focus with blur and opacity only. Headings may also contain actions.
  const focalDuration = Math.round(duration * 0.92)
  for (const [index, { element, filter, opacity }] of focalTargets.entries()) {
    const baseFilter = !filter || filter === 'none' ? '' : `${filter} `
    const restFilter = !filter || filter === 'none' ? 'none' : filter
    const blurFilter = `${baseFilter}blur(${blurPx}px)`
    const midBlurFilter = `${baseFilter}blur(${(blurPx * 0.27).toFixed(1)}px)`
    const targetOpacity = Number.parseFloat(opacity || '1')
    const midOpacity = String(Number.isFinite(targetOpacity) ? Number((targetOpacity * 0.88).toFixed(3)) : 0.88)
    const frames: Keyframe[] = [
      { opacity: 0, filter: blurFilter, offset: 0 },
      { opacity: midOpacity, filter: midBlurFilter, offset: 0.84 },
      { opacity, filter: restFilter, offset: 1 },
    ]
    const delay = index * 20
    record(element.animate(frames, { duration: focalDuration, delay, easing, fill: 'backwards' }), delay + focalDuration)
  }

  // Keep the right-to-left sequence without clipping or moving hit targets.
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
        const frames = staggerFrames(getComputedStyle(item).opacity)
        const delay = startDelay + index * 40
        record(item.animate(frames, { duration: toolbarDuration, delay, easing, fill: 'backwards' }), delay + toolbarDuration)
      }
    }
  }

  // Stagger the body by vertical position and keep text sharp.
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
      const frames = staggerFrames(opacity)
      record(element.animate(frames, { duration: bodyDuration, delay, easing, fill: 'backwards' }), delay + bodyDuration)
    }
  }

  return { animations, latest }
}

/** 局部入场只扫描变化的内容，不修改外层页面的交互状态。 */
export function focusPanelContent(panel: HTMLElement, roots?: ArrayLike<Element>) {
  if (currentMotionPreset('route-enter') !== 'blur-reveal' || currentMotionPreset('tab-switch') === 'instant'
    || panel.closest('[inert], [hidden], [data-route-waiting]')) return
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches) return
  const duration = motionDuration(getComputedStyle(panel), '--motion-route', defaultRouteDurationMs)
  const { animations, latest } = animateRouteLayers(panel, duration, true, roots ?? panel.children)
  if (!latest) return
  const unsubscribeTab = watchMotionPreset('tab-switch', stop)
  const unsubscribeRoute = watchMotionPreset('route-enter', stop)
  preference.addEventListener('change', stop)
  latest.onfinish = latest.oncancel = stop
  function stop() {
    unsubscribeTab()
    unsubscribeRoute()
    preference.removeEventListener('change', stop)
    latest!.onfinish = latest!.oncancel = null
    for (const animation of animations.splice(0)) animation.cancel()
  }
  return stop
}

/** 首屏就绪后按当前预设入场，画廊也可为单个样本指定预设。 */
export function startRouteEntrance(page: HTMLElement, options: RouteEntranceOptions = {}): (() => void) | undefined {
  const { preset = currentMotionPreset('route-enter') } = options
  function showPage() {
    delete page.dataset.routeWaiting
    page.inert = false
  }
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  if (preference.matches || preset === 'instant') {
    showPage()
    return
  }
  const style = getComputedStyle(page)
  const duration = motionDuration(style, '--motion-route', defaultRouteDurationMs)
  const animations: Animation[] = []
  preference.addEventListener('change', stop)
  const unsubscribe = watchMotionPreset('route-enter', stop)

  if (preset !== 'blur-reveal') {
    showPage()
    const opacity = style.opacity
    const frames = preset === 'slide-up'
      ? [{ opacity: 0 }, { opacity, offset: 0.85 }, { opacity }]
      : [{ opacity: 0 }, { opacity }]
    const animation = page.animate(frames, { duration })
    animations.push(animation)
    animation.onfinish = animation.oncancel = stop
    return stop
  }

  // Mark the route as committed in the same frame that starts its first animation.
  delete page.dataset.routeWaiting
  if (options.switching) page.inert = false
  const result = animateRouteLayers(page, duration, Boolean(options.switching))
  animations.push(...result.animations)
  if (result.latest) {
    result.latest.onfinish = result.latest.oncancel = stop
    return stop
  }
  stop()
  return undefined

  function stop() {
    unsubscribe()
    preference.removeEventListener('change', stop)
    for (const animation of animations.splice(0)) {
      animation.onfinish = animation.oncancel = null
      animation.cancel()
    }
    showPage()
  }
}

// 快请求等内容就绪后入场，慢请求先展示页面和加载提示，避免整页透明且无法操作。
const routeContentWaitMs = 150
function waitForRouteContent(page: HTMLElement, enter: () => void) {
  const observer = new MutationObserver(schedule)
  const timer = setTimeout(show, routeContentWaitMs)
  let frame = 0
  function cancel() {
    clearTimeout(timer)
    observer.disconnect()
    cancelAnimationFrame(frame)
  }
  function show() {
    cancel()
    enter()
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(check)
  }
  function check() {
    frame = 0
    const viewport = page.getBoundingClientRect()
    function visible(element: Element) {
      const rect = element.getBoundingClientRect()
      return rect.bottom > viewport.top && rect.top < viewport.bottom
        && rect.right > viewport.left && rect.left < viewport.right
        && rect.width > 0 && rect.height > 0 && getComputedStyle(element).visibility === 'visible'
    }
    const pending = Array.from(page.querySelectorAll('.ui-loading-dots')).some(visible)
    if (pending && !Array.from(page.querySelectorAll('[data-phase="error"],[role="alert"]')).some(visible)) return
    show()
  }
  observer.observe(page, { childList: true, subtree: true, attributeFilter: ['hidden', 'open', 'class', 'style', 'data-phase', 'role'] })
  schedule()
  return cancel
}

export function revealReadyRoute(page: HTMLElement, reveal: (enter: () => void) => (() => void) | void = enter => enter(), options: RouteEntranceOptions = {}) {
  let stopAnimation: (() => void) | undefined
  let cancelWait: (() => void) | undefined
  const cancelReveal = reveal(() => {
    const enter = () => { stopAnimation = startRouteEntrance(page, options) }
    if (options.switching) cancelWait = waitForRouteContent(page, enter)
    else enter()
  })
  return () => {
    cancelReveal?.()
    cancelWait?.()
    stopAnimation?.()
  }
}
