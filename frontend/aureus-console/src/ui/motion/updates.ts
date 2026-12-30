import { useLayoutEffect, useRef } from 'react'

import { focusPanelContent, motionDuration } from './controller'
import { resetPanelLayout } from './layout'
import { currentMotionPreset, watchMotionPreset } from './presets'

const reducedMotion = '(prefers-reduced-motion: reduce)'
const maxAnimatedRows = 12

type Change = 'insert' | 'remove' | 'up' | 'down' | 'status'
type Update = { element: Element; change: Change }

/** React keeps the DOM node of a keyed row. Its index alone is not identity.
 * A rolling feed may evict one record on every insert: only the new rows enter. */
export function listChanges(before: readonly Element[], after: readonly Element[]): Update[] {
  const old = new Map(before.map((row, index) => [row, index]))
  const inserted = after.filter(row => !old.has(row))
  if (inserted.length) return inserted.map(element => ({ element, change: 'insert' }))
  if (before.length > after.length) {
    // Remove content immediately and acknowledge the gap on its closest survivor.
    const gap = before.findIndex((row, index) => row !== after[index])
    return after.length ? [{ element: after[Math.min(gap, after.length - 1)], change: 'remove' }] : []
  }
  return after.flatMap<Update>((element, index) => {
    const from = old.get(element)!
    return from === index ? [] : [{ element, change: from < index ? 'down' : 'up' }]
  })
}

function playUpdates(root: Element, updates: Update[]) {
  if (!updates.length || root.closest('[inert], [hidden], [data-route-waiting]')) return
  const slot = updates[0].change === 'status' ? 'control-feedback' : 'item-enter'
  const preset = currentMotionPreset(slot)
  const preference = matchMedia(reducedMotion)
  if (preset === 'instant' || preference.matches) return
  const style = getComputedStyle(document.documentElement)
  const duration = motionDuration(style, '--motion-base', 200)
  const easing = style.getPropertyValue('--motion-ease').trim()
  const animations = updates.slice(0, maxAnimatedRows).map(({ element, change }) => {
    const first: Keyframe = { opacity: change === 'insert' ? 0 : 0.68 }
    if (preset === 'rise') first.easing = 'ease-out'
    // An implicit end keyframe preserves the element's actual resting opacity.
    return element.animate([first, {}], { id: `ui-${change}`, duration, easing })
  })
  const unsubscribe = watchMotionPreset(slot, stop)
  preference.addEventListener('change', stop)
  for (const animation of animations) animation.onfinish = animation.oncancel = stop

  function stop() {
    unsubscribe()
    preference.removeEventListener('change', stop)
    for (const animation of animations.splice(0)) {
      animation.onfinish = animation.oncancel = null
      animation.cancel()
    }
  }
  return stop
}

export function useListUpdates<T extends HTMLUListElement | HTMLOListElement | HTMLTableElement = HTMLUListElement>() {
  const list = useRef<T>(null)
  const previous = useRef<Element[]>(undefined)
  const cancel = useRef<(() => void) | undefined>(undefined)
  useLayoutEffect(() => {
    if (!list.current) return
    const rows = Array.from(list.current instanceof HTMLTableElement ? list.current.tBodies : list.current.children)
    const before = previous.current
    previous.current = rows
    if (!before || (before.length === rows.length && before.every((row, index) => row === rows[index]))) return
    const changes = listChanges(before, rows)
    cancel.current?.()
    cancel.current = playUpdates(list.current, changes)
  })
  useLayoutEffect(() => () => cancel.current?.(), [])
  return list
}

/** Status changes only. Timers and repeated reads leave the same label in place. */
export function useStatusChange(state: string) {
  const label = useRef<HTMLSpanElement>(null)
  const previous = useRef(state)
  useLayoutEffect(() => {
    const changed = previous.current !== state
    previous.current = state
    const element = label.current
    if (changed && element) return playUpdates(element, [{ element, change: 'status' }])
  }, [state])
  return label
}

/** 只观察占位符所在层，在同一次提交中接替它的新节点才参与聚焦。 */
export function watchLoadingContent(dots: HTMLSpanElement | null) {
  const parent = dots?.parentElement
  if (!dots || !parent || parent.closest('button, .ui-page-header, nav, .ui-region-feedback')) return
  const observer = new MutationObserver(reveal)
  function reveal(records: MutationRecord[]) {
    if (!dots || !parent) return
    if (!records.some(record => Array.from(record.removedNodes).includes(dots))) return
    observer.disconnect()
    if (!parent.isConnected || dots.isConnected) return
    const added = records.flatMap(record => Array.from(record.addedNodes))
      .filter((node): node is Element => node instanceof Element && node.parentElement === parent
        && !node.matches('.ui-loading-dots, .ui-page-header, nav, [role="tablist"]'))
    if (added.length) focusPanelContent(parent, added)
  }
  observer.observe(parent, { childList: true })
  return () => queueMicrotask(() => {
    reveal(observer.takeRecords())
    observer.disconnect()
  })
}

/** The selected panel owns entry. Discard the trigger on interruption, including
 * instant or reduced motion, so restoring a preference cannot replay this switch. */
export function revealPanel(panel: HTMLElement) {
  resetPanelLayout(panel)
  if (panel.closest('[inert], [hidden], [data-route-waiting]')) return
  const preference = matchMedia(reducedMotion)
  if (currentMotionPreset('tab-switch') === 'instant' || preference.matches) return
  if (typeof panel.animate === 'function' && currentMotionPreset('route-enter') === 'blur-reveal') {
    return focusPanelContent(panel)
  }
  // A same-frame replacement can reuse the panel. Resolve the removed class
  // before attaching it again, then observe only this particular CSS animation.
  panel.getAnimations()
  panel.classList.add('ui-anim-tab-switch')
  const effect = panel.getAnimations().find(animation =>
    'animationName' in animation && animation.animationName === 'motion-tab-reveal')
  if (!effect) {
    panel.classList.remove('ui-anim-tab-switch')
    return
  }
  let active = true
  const unsubscribe = watchMotionPreset('tab-switch', clear)
  function clear() {
    if (!active) return
    active = false
    unsubscribe()
    preference.removeEventListener('change', clear)
    panel.classList.remove('ui-anim-tab-switch')
    if (effect?.playState === 'running' || effect?.playState === 'paused') effect.cancel()
  }
  preference.addEventListener('change', clear)
  void effect.finished.then(clear, clear)
  return clear
}

/** Keep offsets relative to each anchored edge. Appending to the reversed
 * stack changes its top, even though none of its existing cards moved. */
export function useNoticeReflow(deck: HTMLElement | null) {
  const positions = useRef(new Map<HTMLElement, number>())
  useLayoutEffect(() => {
    // A removed dialog takes its deck out of the document until the modal
    // observer runs. Neither its geometry nor its motion tokens exist then.
    if (!deck?.isConnected || !deck.getClientRects().length) {
      positions.current.clear()
      return
    }
    const next = new Map<HTMLElement, number>()
    const moves = new Map<HTMLElement, number>()
    for (const stack of Array.from(deck.children)) {
      if (!(stack instanceof HTMLElement)) continue
      const origin = stack.dataset.corner === 'bottom' ? stack.offsetHeight : 0
      let distance = 0
      for (const card of Array.from(stack.children)) {
        if (!(card instanceof HTMLElement) || card.hidden) continue
        const position = card.offsetTop - origin
        const before = positions.current.get(card)
        // A replacement enters behind the surviving cards as the gap closes.
        if (before !== undefined) distance = before - position
        if (distance) moves.set(card, distance)
        next.set(card, position)
      }
    }
    positions.current = next
    if (!moves.size || currentMotionPreset('notice') === 'instant' || matchMedia(reducedMotion).matches) return
    const style = getComputedStyle(deck)
    const duration = motionDuration(style, '--motion-fast', 120)
    const easing = style.getPropertyValue('--motion-ease').trim()
    for (const [card, distance] of moves) {
      card.animate([{ transform: `translateY(${distance}px)` }, {}], { duration, easing })
    }
  })
}
