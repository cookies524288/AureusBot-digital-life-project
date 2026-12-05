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
  const style = { '--motion-route': '500ms', '--motion-route-skeleton': '200ms', '--motion-route-blur': '5px' }
  vi.stubGlobal('getComputedStyle', (node: { overflow?: string; filter?: string }) => ({
    display: 'block', visibility: 'visible', opacity: '1', filter: node.filter ?? 'none', overflowX: 'visible',
    overflowY: node.overflow ?? 'visible', lineHeight: '20px',
    getPropertyValue: (name: keyof typeof style) => style[name],
  }))
  function layer() {
    return { hidden: true, animate: vi.fn((_frames: Keyframe[], _timing: KeyframeAnimationOptions) => ({
      cancel: vi.fn(), onfinish: null as (() => void) | null,
    })) }
  }
  function content(tag: string, top: number, height: number, children: ReturnType<typeof layer>[] = []) {
    return { ...layer(), children,
      matches: (selector: string) => selector.split(',').includes(tag),
      getBoundingClientRect: () => ({ top, bottom: top + height, width: 600, height, left: 0, right: 600 }),
    }
  }
  const icon = content('svg', 40, 16)
  const button = { ...content('button', 40, 30, [icon]), filter: 'brightness(0.8)' }
  const title = content('h1', 40, 30)
  const chart = content('canvas', 80, 220)
  const belowViewport = content('p', 800, 40)
  const clipped = content('button', 350, 30)
  const container = { ...content('div', 0, 300, [chart, belowViewport, clipped, button, title]), overflow: 'auto' }
  const page = { ...content('div', 0, 700, [container]), dataset: { routeWaiting: '' }, inert: true }
  const skeleton = layer()
  const layers = { page, skeleton }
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
  return { ...layers, paint, setReady, stop, listeners, preference, icon, button, title, chart, belowViewport, clipped, container }
}

afterEach(() => vi.unstubAllGlobals())

test('首屏就绪后先淡入骨架，按实际纵坐标错峰显示可见内容', () => {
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
  expect(route.title.animate).not.toHaveBeenCalled()
  expect(route.listeners.size).toBe(0)

  const fade = route.skeleton.animate.mock.results[0].value
  fade.onfinish?.()
  expect(route.page.inert).toBe(true)
  expect(route.page.dataset.routeWaiting).toBeUndefined()
  const first = { duration: 200, delay: 0, fill: 'backwards' }
  expect(route.title.animate).toHaveBeenCalledExactlyOnceWith([
    { opacity: 0, filter: 'blur(5px)', offset: 0 },
    { opacity: '1', filter: 'blur(0px)', offset: 1 },
  ], first)
  expect(route.button.animate).toHaveBeenCalledExactlyOnceWith([
    { opacity: 0, filter: 'brightness(0.8) blur(5px)', offset: 0 },
    { opacity: '1', filter: 'brightness(0.8) blur(0px)', offset: 1 },
  ], first)
  expect(route.chart.animate).toHaveBeenCalledExactlyOnceWith(expect.any(Array), { ...first, delay: 300 })
  for (const staticPart of [route.page, route.container, route.icon, route.belowViewport, route.clipped]) {
    expect(staticPart.animate).not.toHaveBeenCalled()
  }
  const fadeOut = route.skeleton.animate.mock.results[1].value
  fadeOut.onfinish?.()
  expect(route.page.inert).toBe(false)
  expect(route.skeleton.hidden).toBe(true)
  expect(fade.cancel).toHaveBeenCalledOnce()
  expect(fadeOut.cancel).toHaveBeenCalledOnce()
  expect(route.chart.animate.mock.results[0].value.cancel).toHaveBeenCalledOnce()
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
  expect(route.title.animate).not.toHaveBeenCalled()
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
