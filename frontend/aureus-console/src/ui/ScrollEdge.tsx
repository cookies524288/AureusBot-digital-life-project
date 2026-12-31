import type { ReactNode } from 'react'

import { uiClassName } from './class-name'

// 提前为当前视口留出空间，内容缩短时浏览器就不会先截断 scrollTop。
export function reserveReadingSpace(area: HTMLElement, top: number) {
  if (top > 0) {
    const height = top + 'px'
    if (area.style.getPropertyValue('--ui-reading-space') === height) return
    area.toggleAttribute('data-reading-space', true)
    area.style.setProperty('--ui-reading-space', height)
  } else if (area.hasAttribute('data-reading-space')) {
    delete area.dataset.readingSpace
    area.style.removeProperty('--ui-reading-space')
  }
}

export interface ScrollEdgeProps {
  children: ReactNode
  className?: string
  fill?: boolean
}

function markEdges(area: Element) {
  // Overflow may change without resizing the observed boxes. Read the current
  // range before updating either edge and allow for rounded CSS pixel heights.
  const { scrollTop, scrollHeight, clientHeight } = area
  const below = clientHeight > 0 && scrollHeight - clientHeight - scrollTop > 1 &&
    /^(auto|scroll)$/.test(getComputedStyle(area).overflowY)
  area.toggleAttribute('data-scrolled', scrollTop > 0)
  area.toggleAttribute('data-scroll-below', below)
}

function trackEdges(frame: HTMLDivElement) {
  const rail = frame.querySelector<HTMLDivElement>(':scope > [data-edge-rail]')!
  const spacer = rail.firstElementChild as HTMLElement
  let owner: HTMLElement | undefined
  let railTop = 0
  let contentTop = 0

  // 分别记录两端实际位置，忽略同步产生的异步滚动事件。
  function syncRail(area: HTMLElement) {
    contentTop = area.scrollTop
    if (rail.scrollTop !== contentTop) rail.scrollTop = contentTop
    railTop = rail.scrollTop
  }

  function onScroll({ target }: Event) {
    if (target === rail) {
      if (!owner || rail.scrollTop === railTop) return
      railTop = rail.scrollTop
      // 拖动时绕过页面的平滑滚动，避免动画中间位置把滑块拉回。
      owner.scrollTo({ top: railTop, behavior: 'instant' })
      contentTop = owner.scrollTop
    } else if (target instanceof HTMLElement && target.parentElement === frame) {
      if (!target.hasAttribute('data-managed-scroll')) reserveReadingSpace(target, target.scrollTop)
      markEdges(target)
      if (target === owner && target.scrollHeight - target.clientHeight !== rail.scrollHeight - rail.clientHeight) {
        updateEdges()
      } else if (target === owner && target.scrollTop !== contentTop) syncRail(target)
    }
  }

  frame.addEventListener('scroll', onScroll, true)
  function updateEdges() {
    const previous = owner
    owner = undefined
    for (const area of frame.children) {
      if (!(area instanceof HTMLElement) || area.ariaHidden === 'true') continue
      markEdges(area)
      if (!area.clientHeight || area.scrollHeight <= area.clientHeight) continue
      const style = getComputedStyle(area)
      if (style.scrollbarWidth === 'none' && style.getPropertyValue('--ui-card-gutter') &&
          /^(auto|scroll)$/.test(style.overflowY)) owner = area
    }
    if (owner !== previous) {
      previous?.removeAttribute('data-edge-owner')
      owner?.setAttribute('data-edge-owner', '')
      rail.hidden = !owner
    }
    if (owner) {
      spacer.style.height = (owner.scrollHeight - owner.clientHeight + rail.clientHeight) + 'px'
      if (owner !== previous || owner.scrollTop !== contentTop) syncRail(owner)
    }
  }
  const size = new ResizeObserver(updateEdges)
  // A fixed-height viewport does not resize when its content grows. Track its
  // immediate content boxes and rebind only when either level replaces children.
  const changes = new MutationObserver(bind)
  function bind() {
    size.disconnect()
    changes.disconnect()
    changes.observe(frame, { childList: true })
    for (const area of frame.children) {
      if (area.ariaHidden === 'true') continue
      changes.observe(area, { childList: true })
      size.observe(area)
      for (const content of area.children) size.observe(content)
    }
  }
  bind()
  return () => {
    owner?.removeAttribute('data-edge-owner')
    rail.hidden = true
    frame.removeEventListener('scroll', onScroll, true)
    changes.disconnect()
    size.disconnect()
  }
}

/** Keep the blur outside the scrolling child so it never counts as a list row. */
export function ScrollEdge({ children, className, fill }: ScrollEdgeProps) {
  return <div ref={trackEdges} className={uiClassName('ui-scroll-edge', className)} data-fill={fill || undefined}>
    {children}
    <div aria-hidden="true" data-edge-rail="" hidden tabIndex={-1}><div /></div>
    <div aria-hidden="true" data-edge-blur="" />
  </div>
}
