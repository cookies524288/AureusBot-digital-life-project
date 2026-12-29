import { afterEach, expect, test, vi } from 'vitest'

import { startRouteEntrance, watchNavigation } from './controller'
import { applyMotionPresets } from './presets'
import { listChanges, revealPanel } from './updates'

afterEach(() => vi.unstubAllGlobals())

function preferences() {
  const root = new Map()
  vi.stubGlobal('document', { documentElement: { getAttribute: root.get.bind(root), setAttribute: root.set.bind(root) } })
  const preference = Object.assign(new EventTarget(), { matches: false })
  vi.stubGlobal('matchMedia', () => preference)
  return preference
}

test('同一列表不重播，滚动窗口只引入新条目，移除不保留已删内容', () => {
  const [a, b, c, d] = ['a', 'b', 'c', 'd'].map(id => ({ id } as Element))
  const rows = [a, b, c]
  expect(listChanges(rows, [...rows])).toEqual([])
  expect(listChanges(rows, [d, a, b])).toEqual([{ element: d, change: 'insert' }])
  expect(listChanges(rows, [c, b, a])).toEqual([
    { element: c, change: 'up' }, { element: a, change: 'down' },
  ])
  expect(listChanges(rows, [a, c])).toEqual([{ element: c, change: 'remove' }])
  expect(listChanges(rows, [a, b])).toEqual([{ element: b, change: 'remove' }])
  expect(listChanges(rows, [])).toEqual([])
})

test('切换材质包与系统偏好立即清除选中面板，恢复预设不重播', () => {
  const preference = preferences()
  const classes = new Set<string>()
  const panel = Object.assign(new EventTarget(), {
    closest: () => null, classList: { add: classes.add.bind(classes), remove: classes.delete.bind(classes) },
    getAnimations: () => classes.size ? [{
      animationName: 'motion-tab-reveal', finished: Promise.resolve(), playState: 'running', cancel: vi.fn(),
    }] : [],
  }) as unknown as HTMLElement
  revealPanel(panel)
  expect(classes.has('ui-anim-tab-switch')).toBe(true)
  applyMotionPresets({ 'tab-switch': 'instant' })
  expect(classes.size).toBe(0)
  expect(revealPanel(panel)).toBeUndefined()
  applyMotionPresets({})
  expect(classes.size).toBe(0)
  revealPanel(panel)
  preference.matches = true
  preference.dispatchEvent(new Event('change'))
  expect(classes.size).toBe(0)
  expect(revealPanel(panel)).toBeUndefined()
})

test('路由和导航各自中断，不取消无关动画', () => {
  preferences()
  class Transition { cancel = vi.fn() }
  vi.stubGlobal('CSSTransition', Transition)
  const nav = new Transition()
  const backdrop = new Transition()
  const unrelated = { cancel: vi.fn() }
  const stop = watchNavigation({
    getAnimations: () => [nav, unrelated], nextElementSibling: { getAnimations: () => [backdrop] },
  } as unknown as HTMLElement)
  const animation = { cancel: vi.fn() }
  vi.stubGlobal('getComputedStyle', () => ({ opacity: '1', getPropertyValue: () => '' }))
  const page = { dataset: { routeWaiting: '' }, inert: true, animate: () => animation }
  applyMotionPresets({ 'route-enter': 'fade' })
  startRouteEntrance(page as unknown as HTMLElement)
  applyMotionPresets({ 'nav-expand': 'instant', 'route-enter': 'fade' })
  expect(nav.cancel).toHaveBeenCalledOnce()
  expect(backdrop.cancel).toHaveBeenCalledOnce()
  expect(unrelated.cancel).not.toHaveBeenCalled()
  expect(animation.cancel).not.toHaveBeenCalled()
  applyMotionPresets({ 'route-enter': 'instant' })
  expect(animation.cancel).toHaveBeenCalledOnce()
  expect(page.inert).toBe(false)
  stop()
})
