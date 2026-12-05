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
  const style = { '--motion-route': '500ms', '--motion-route-skeleton': '200ms' }
  vi.stubGlobal('getComputedStyle', () => ({ getPropertyValue: (name: keyof typeof style) => style[name] }))
  function layer() {
    return { hidden: true, animate: vi.fn((_frames: Keyframe[], _timing: KeyframeAnimationOptions) => ({
      cancel: vi.fn(), onfinish: null as (() => void) | null,
    })) }
  }
  const page = { ...layer(), dataset: { routeWaiting: '' }, inert: true }
  const viewport = { ...layer(), dataset: {} as DOMStringMap }
  const skeleton = layer()
  const blur = layer()
  const layers = { viewport, page, skeleton, blur }
  const listeners = new Set<() => void>()
  let ready = false
  const stop = revealReadyRoute(layers as unknown as Record<keyof typeof layers, HTMLElement>, () => ready, listener => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  })
  function setReady(value: boolean) {
    ready = value
    listeners.forEach(listener => listener())
  }
  return { ...layers, paint, setReady, stop, listeners, preference }
}

afterEach(() => vi.unstubAllGlobals())

test('首屏就绪后先淡入骨架，再同步推进揭示和局部模糊', () => {
  const route = routeFixture()
  route.paint()
  expect(route.page.inert).toBe(true)
  expect(route.skeleton.hidden).toBe(true)
  route.setReady(true)
  route.paint()
  expect(route.page.dataset.routeWaiting).toBe('')
  route.setReady(false)
  route.paint()
  expect(route.skeleton.animate).not.toHaveBeenCalled()

  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.skeleton.hidden).toBe(false)
  expect(route.skeleton.animate).toHaveBeenCalledExactlyOnceWith([{ opacity: 0 }, { opacity: 1 }], {
    duration: 200, fill: 'both',
  })
  expect(route.viewport.animate).not.toHaveBeenCalled()
  expect(route.blur.hidden).toBe(true)
  expect(route.listeners.size).toBe(0)

  const fade = route.skeleton.animate.mock.results[0].value
  fade.onfinish?.()
  expect(route.page.inert).toBe(true)
  expect(route.page.dataset.routeWaiting).toBeUndefined()
  expect(route.blur.hidden).toBe(false)
  expect(route.viewport.dataset.routeRevealing).toBe('')
  expect(route.viewport.animate).toHaveBeenCalledExactlyOnceWith([
    { '--route-reveal-edge': '0%' },
    { '--route-reveal-edge': 'calc(100% + var(--route-reveal-depth))' },
  ], { duration: 500, easing: 'linear', fill: 'both' })
  const reveal = route.viewport.animate.mock.results[0].value
  reveal.onfinish?.()
  expect(route.page.inert).toBe(false)
  expect(route.skeleton.hidden).toBe(true)
  expect(route.blur.hidden).toBe(true)
  expect(route.viewport.dataset.routeRevealing).toBeUndefined()
  expect(fade.cancel).toHaveBeenCalledOnce()
  expect(reveal.cancel).toHaveBeenCalledOnce()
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
  expect(route.skeleton.animate).not.toHaveBeenCalled()
})

test('切走正在淡入骨架的路由会解除监听并丢弃后续揭示', () => {
  const route = routeFixture()
  route.setReady(true)
  route.paint()
  route.paint()
  const fade = route.skeleton.animate.mock.results[0].value
  route.stop()
  expect(route.skeleton.hidden).toBe(true)
  expect(fade.cancel).toHaveBeenCalledOnce()
  expect(fade.onfinish).toBeNull()
  expect(route.viewport.animate).not.toHaveBeenCalled()
})

test('减少动态效果时仍等待首屏，但就绪后直接显示', () => {
  const route = routeFixture(true)
  expect(route.page.inert).toBe(true)
  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.page.inert).toBe(false)
  expect(route.skeleton.animate).not.toHaveBeenCalled()
  expect(route.listeners.size).toBe(0)
})
