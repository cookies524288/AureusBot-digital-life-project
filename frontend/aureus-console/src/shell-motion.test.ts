import { afterEach, expect, test, vi } from 'vitest'

import { revealReadyRoute } from './shell-motion'

function routeFixture(reducedMotion = false) {
  let frameId = 0
  const frames = new Map<number, () => void>()
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => {
    const id = ++frameId
    frames.set(id, callback)
    return id
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
  function paint() {
    const pending = Array.from(frames.values())
    frames.clear()
    pending.forEach(callback => callback())
  }
  const preference = { matches: reducedMotion, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)
  const style = { '--motion-route': '1500ms', '--motion-route-blur': '5px', '--motion-route-offset': '7px' }
  vi.stubGlobal('getComputedStyle', () => ({ getPropertyValue: (name: keyof typeof style) => style[name] }))
  const animation = { cancel: vi.fn(), onfinish: () => {} }
  const animate = vi.fn((_keyframes: Keyframe[], _timing: KeyframeAnimationOptions) => animation)
  const page = { dataset: { routeWaiting: '' }, inert: true, animate }
  const listeners = new Set<() => void>()
  let ready = false
  const stop = revealReadyRoute(page as unknown as HTMLElement, () => ready, listener => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  })
  function setReady(value: boolean) {
    ready = value
    listeners.forEach(listener => listener())
  }
  return { page, paint, setReady, stop, animate, animation, listeners, preference }
}

afterEach(() => vi.unstubAllGlobals())

test('首屏仍在加载时保持隐藏，就绪并绘制后按从上到下的顺序显现', () => {
  const route = routeFixture()
  route.paint()
  expect(route.page.inert).toBe(true)
  expect(route.animate).not.toHaveBeenCalled()
  route.setReady(true)
  route.paint()
  expect(route.page.dataset.routeWaiting).toBe('')
  route.setReady(false)
  route.paint()
  expect(route.animate).not.toHaveBeenCalled()

  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.page.inert).toBe(false)
  expect(route.page.dataset.routeWaiting).toBeUndefined()
  expect(route.animate).toHaveBeenCalledExactlyOnceWith([
    expect.objectContaining({ maskPosition: '50% 100%', filter: 'blur(5px)' }),
    expect.objectContaining({ maskPosition: '50% 0%', filter: 'blur(0)' }),
  ], expect.objectContaining({ duration: 1500, easing: 'linear' }))
  expect(route.listeners.size).toBe(0)
  route.setReady(false)
  expect(route.page.inert).toBe(false)
  route.animation.onfinish()
  expect(route.preference.removeEventListener).toHaveBeenCalledWith('change', expect.any(Function))
})

test('切走等待中的路由会解除监听并取消待绘制帧', () => {
  const route = routeFixture()
  route.setReady(true)
  route.paint()
  route.stop()
  route.paint()
  expect(route.listeners.size).toBe(0)
  expect(route.page.inert).toBe(true)
  expect(route.animate).not.toHaveBeenCalled()
})

test('减少动态效果时仍等待首屏，但就绪后直接显示', () => {
  const route = routeFixture(true)
  expect(route.page.inert).toBe(true)
  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.page.inert).toBe(false)
  expect(route.animate).not.toHaveBeenCalled()
  expect(route.listeners.size).toBe(0)
})
