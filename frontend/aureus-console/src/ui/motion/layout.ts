import { currentMotionPreset, watchMotionPreset } from './presets'

const selector = '[data-surface-frame],.ui-tab-panel,.ui-toolbar-body,.ui-directory-detail,.cfg-section-body,.ui-event-group'
const fixed = 'nav,dialog,[hidden],.ui-page-header,.ui-tab-list,.ui-workbench-header,.ui-packed,.ui-editor-sidebar,[data-surface-frame]:has(> .ui-editor-sidebar, > .ui-collection-sidebar, > [data-layout-fixed])'
const limit = 96
const resets = new WeakMap<Element, () => void>()

/** 子页可能复用同一批节点，切换时也必须丢弃上一页的位置。 */
export function resetPanelLayout(panel: HTMLElement) {
  const page = panel.closest('.console-route')
  if (page) resets.get(page)?.()
}

interface Position { x: number; y: number }
interface Box extends Position { width: number; height: number }
interface Move extends Position { animation: Animation }

// 只读取排版坐标，滚动、悬停和逐行聚焦的位移都不属于布局变化。
function measure(page: HTMLElement) {
  const boxes = new Map<HTMLElement, Box>()
  for (const node of page.querySelectorAll<HTMLElement>(selector)) {
    if (boxes.size >= limit) break
    if (node.closest(fixed) || !node.offsetWidth || !node.offsetHeight
      || node.querySelector('.ui-page-header,.ui-tab-list,nav')) continue
    let x = 0
    let y = 0
    for (let parent: HTMLElement | null = node; parent; parent = parent.offsetParent as HTMLElement | null) {
      x += parent.offsetLeft
      y += parent.offsetTop
    }
    boxes.set(node, { x, y, width: node.offsetWidth, height: node.offsetHeight })
  }
  return boxes
}

/** 只对同一页面内持续存在的节点做重排补间。 */
export function watchLayout(page: HTMLElement) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const moves = new Map<HTMLElement, Move>()
  const reveals = new Map<HTMLElement, Animation>()
  let boxes = new Map<HTMLElement, Box>()
  let width = page.clientWidth

  function stop() {
    for (const move of moves.values()) move.animation.cancel()
    for (const reveal of reveals.values()) reveal.cancel()
    moves.clear()
    reveals.clear()
  }

  function reset() {
    stop()
    boxes.clear()
    resize.disconnect()
    resize.observe(page)
  }

  function update() {
    if (page.hasAttribute('data-route-waiting') || !page.isConnected) return
    // 占位内容不作为新页面的排版基线。
    for (const dots of page.querySelectorAll<HTMLElement>('.ui-loading-dots:not([data-inline])')) {
      if (dots.offsetHeight && !dots.closest('button,nav,.ui-page-header,.ui-region-feedback')) return
    }
    const next = measure(page)
    const enabled = !reduced.matches && width === page.clientWidth
      && currentMotionPreset('route-enter') !== 'instant' && currentMotionPreset('tab-switch') !== 'instant'
    width = page.clientWidth
    if (!enabled) stop()
    for (const node of boxes.keys()) {
      if (next.has(node)) continue
      resize.unobserve(node)
      moves.get(node)?.animation.cancel()
      moves.delete(node)
      reveals.get(node)?.cancel()
      reveals.delete(node)
    }

    // 先完成全部测量，再写入动画。嵌套卡片只补偿相对父级的差值。
    const offsets = new Map<HTMLElement, Position>()
    for (const [node, box] of next) {
      if (!boxes.has(node)) resize.observe(node)
      const before = boxes.get(node)
      if (!enabled || !before) continue
      const delta = { x: before.x - box.x, y: before.y - box.y }
      offsets.set(node, delta)
      let parent = node.parentElement
      while (parent && parent !== page && !offsets.has(parent)) parent = parent.parentElement
      const inherited = parent && offsets.get(parent)
      let x = delta.x - (inherited?.x ?? 0)
      let y = delta.y - (inherited?.y ?? 0)
      if (Math.abs(x) + Math.abs(y) >= 4) {
        const previous = moves.get(node)
        if (previous) {
          const remaining = 1 - (previous.animation.effect?.getComputedTiming().progress ?? 1)
          x += previous.x * remaining
          y += previous.y * remaining
          previous.animation.cancel()
        }
        const animation = node.animate(
          [{ transform: `translate(${x}px, ${y}px)` }, { transform: 'translate(0, 0)' }],
          { duration: 220, easing: 'ease-out', composite: 'add' },
        )
        moves.set(node, { x, y, animation })
        animation.onfinish = () => { if (moves.get(node)?.animation === animation) moves.delete(node) }
      }

      // 新增面积逐渐露出，收起时交给相邻卡片补位，避免拉伸字形。
      if (before.width === box.width && before.height === box.height) continue
      reveals.get(node)?.cancel()
      reveals.delete(node)
      const right = Math.max(0, box.width - before.width)
      const bottom = Math.max(0, box.height - before.height)
      if (right + bottom < 4) continue
      const reveal = node.animate(
        [{ clipPath: `inset(-32px ${right || -32}px ${bottom || -32}px -32px)` }, { clipPath: 'inset(-32px)' }],
        { duration: 200, easing: 'ease-out' },
      )
      reveals.set(node, reveal)
      reveal.onfinish = () => { if (reveals.get(node) === reveal) reveals.delete(node) }
    }
    boxes = next
  }

  const resize = new ResizeObserver(update)
  const changes = new MutationObserver(records => {
    if (records.some(({ attributeName, target }) => attributeName === 'data-route-waiting'
      || (attributeName === 'hidden' && target instanceof Element && target.matches('.ui-tab-panel'))
      || (attributeName === 'aria-pressed' && target instanceof Element && target.matches('.ui-directory-choice')))) reset()
    // 高频纯文本更新由 ResizeObserver 按实际尺寸变化处理。
    if (records.some(record => record.type === 'attributes'
      || [...record.addedNodes, ...record.removedNodes].some(node => node instanceof Element))) update()
  })
  resets.set(page, reset)
  changes.observe(page, { subtree: true, childList: true, attributeFilter: ['hidden', 'open', 'data-route-waiting', 'aria-pressed'] })
  resize.observe(page)
  reduced.addEventListener('change', stop)
  const unsubscribeRoute = watchMotionPreset('route-enter', stop)
  const unsubscribeTab = watchMotionPreset('tab-switch', stop)
  return () => {
    resets.delete(page)
    changes.disconnect()
    resize.disconnect()
    reduced.removeEventListener('change', stop)
    unsubscribeRoute()
    unsubscribeTab()
    stop()
  }
}
