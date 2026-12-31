import { useLayoutEffect, useRef, type RefObject } from 'react'
import { reserveReadingSpace } from './ScrollEdge'
import { captureMessageAnchor, restoreMessageAnchor, type MessageAnchor } from './message-anchor'

export interface ReadingPosition {
  top: number
  bottom: number
  ratio: number
  nearLatest: boolean
  record?: MessageAnchor
  summaryOffset?: number
}

function scrollArea(start: HTMLElement | null): HTMLElement | null {
  for (let node = start; node; node = node.parentElement) {
    if (/^(auto|scroll)$/.test(getComputedStyle(node).overflowY)) return node
  }
  return null
}

// 高频滚动只需读数值，切换筛选前才定位当前阅读的记录或摘要。
export function readPosition(area: HTMLElement, nearEndPixels = 2, capture = true): ReadingPosition {
  const range = area.scrollHeight - area.clientHeight
  const top = Math.max(0, area.scrollTop)
  const ratio = range > 0 ? Math.min(1, top / range) : 0
  const nearLatest = range > 0 && range - top <= nearEndPixels
  const position: ReadingPosition = { top, bottom: Math.max(0, range - top), ratio, nearLatest }
  if (!capture) return position
  const bounds = area.getBoundingClientRect()
  const summary = area.querySelector<HTMLElement>('#console-summary-title')
  if (summary && summary.getBoundingClientRect().top < bounds.bottom && scrollArea(summary.parentElement) === area) {
    position.nearLatest = false
    position.summaryOffset = (summary.getBoundingClientRect().top - bounds.top) / (area.currentCSSZoom ?? 1)
  } else if (!nearLatest && range > 0) {
    const record = captureMessageAnchor(area, 'record')
    if (record && record.offset * (area.currentCSSZoom ?? 1) < bounds.height) position.record = record
  }
  return position
}

export function restorePosition(area: HTMLElement, saved: ReadingPosition, mode: 'same' | 'switch' = 'same'): void {
  const range = Math.max(0, area.scrollHeight - area.clientHeight)
  let top = mode === 'switch' ? saved.ratio * range : saved.top
  if (saved.nearLatest) top = range
  else if (saved.record && restoreMessageAnchor(area, saved.record, 'record')) return
  else if (saved.summaryOffset !== undefined) {
    const summary = area.querySelector<HTMLElement>('#console-summary-title')
    if (summary && scrollArea(summary.parentElement) === area) {
      const offset = summary.getBoundingClientRect().top - area.getBoundingClientRect().top
      top = area.scrollTop + offset / (area.currentCSSZoom ?? 1) - saved.summaryOffset
    }
  }
  area.scrollTo({ top: Math.max(0, Math.min(range, top)), behavior: 'instant' })
}

const positions = new Map<string, number>()
const owners = new WeakMap<HTMLElement, Set<HTMLElement>>()
const maxEntries = 128

/** 同一滚动区只由最内层分区管理。缓存仅在当前窗口内保留。 */
export function useReadingPosition(
  ref: RefObject<HTMLElement | null>, key: string | undefined, firstVisit?: 'switch',
): void {
  const previous = useRef<{ top: number; range: number } | undefined>(undefined)
  useLayoutEffect(() => {
    const target = ref.current
    const area = scrollArea(target)
    if (!target || !area || key === undefined) {
      previous.current = undefined
      return
    }
    const group = owners.get(area) ?? new Set<HTMLElement>()
    owners.set(area, group)
    group.add(target)
    const owns = () => group.has(target) && !Array.from(group).some(node => node !== target && target.contains(node))
    const remember = () => {
      if (!owns() || !area.clientHeight) return
      const top = Math.max(0, area.scrollTop)
      previous.current = { top, range: area.scrollHeight - area.clientHeight }
      reserveReadingSpace(area, top)
      positions.delete(key)
      positions.set(key, top)
      if (positions.size > maxEntries) positions.delete(positions.keys().next().value!)
    }
    // 父路由在布局阶段会重置卷轴，等同一轮布局结束后、浏览器绘制前再恢复。
    let active = true
    queueMicrotask(() => {
      if (!active || !owns()) return
      // 搜索或键盘已显式定位到控件，不能再用分区缓存把它移出视口。
      if (document.activeElement !== area && area.contains(document.activeElement)) return remember()
      const prior = previous.current
      const shorter = prior && prior.range > area.scrollHeight - area.clientHeight
      const top = shorter && prior.top ? prior.top : positions.get(key) ?? (firstVisit && prior ? prior.top : 0)
      reserveReadingSpace(area, top)
      area.scrollTo({ top, behavior: 'instant' })
      remember()
    })
    area.addEventListener('scroll', remember)
    return () => {
      active = false
      if (owns()) reserveReadingSpace(area, 0)
      area.removeEventListener('scroll', remember)
      group.delete(target)
    }
  }, [ref, key, firstVisit])
}
