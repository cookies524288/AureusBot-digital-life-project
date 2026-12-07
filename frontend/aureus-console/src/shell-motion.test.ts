import { afterEach, expect, test, vi } from 'vitest'

import { revealReadyRoute } from './shell-motion'

function svgStub() {
  const createdSvgs: unknown[] = []
  vi.stubGlobal('document', {
    documentElement: { getAttribute: () => null },
    body: { appendChild: vi.fn((node: unknown) => node) },
    createElementNS: vi.fn((_ns: string, tag: string) => {
      if (tag === 'svg') createdSvgs.push(tag)
      return { tagName: tag, style: {}, setAttribute: vi.fn(), appendChild: vi.fn(), remove: vi.fn() }
    }),
  })
  return { createdSvgs }
}

function routeFixture(reducedMotion = false) {
  let frameId = 0
  const frames = new Map<number, (time: number) => void>()
  let now = 100
  vi.stubGlobal('performance', { now: () => now })
  vi.stubGlobal('requestAnimationFrame', (callback: (time: number) => void) => {
    const id = ++frameId
    frames.set(id, callback)
    return id
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
  function paint(advanceMs = 16) {
    now += advanceMs
    const pending = Array.from(frames.values())
    frames.clear()
    pending.forEach(callback => callback(now))
  }

  const svg = svgStub()
  const preference = { matches: reducedMotion, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)

  const styleTokens: Record<string, string> = {
    '--motion-route': '400ms',
    '--motion-route-skeleton': '180ms',
    '--motion-route-blur': '8px',
    '--motion-route-offset': '6px',
    '--motion-route-ease': 'cubic-bezier(0.2, 0, 0, 1)',
  }
  vi.stubGlobal('getComputedStyle', (node: { overflow?: string; filter?: string }) => ({
    display: 'block',
    visibility: 'visible',
    opacity: '1',
    filter: node.filter ?? 'none',
    overflowX: 'visible',
    overflowY: node.overflow ?? 'visible',
    backgroundColor: 'rgba(0, 0, 0, 0)',
    borderTopWidth: '0px',
    borderRightWidth: '0px',
    borderBottomWidth: '0px',
    borderLeftWidth: '0px',
    boxShadow: 'none',
    lineHeight: '20px',
    getPropertyValue: (name: string) => styleTokens[name] ?? '',
  }))

  function layer() {
    return {
      hidden: true,
      animate: vi.fn((_frames: Keyframe[], _timing: KeyframeAnimationOptions) => ({
        cancel: vi.fn(),
        onfinish: null as (() => void) | null,
      })),
    }
  }

  function content(
    tag: string,
    top: number,
    height: number,
    children: ReturnType<typeof layer>[] = [],
    classes: string[] = [],
  ) {
    return {
      ...layer(),
      children,
      parentElement: null as unknown,
      querySelector: () => null,
      matches: (selector: string) => selector.split(',').some(item => {
        const trimmed = item.trim()
        if (trimmed.startsWith('.')) return classes.includes(trimmed.slice(1))
        return trimmed === tag
      }),
      getBoundingClientRect: () => ({ top, bottom: top + height, width: 600, height, left: 0, right: 600 }),
    }
  }

  const icon = content('svg', 80, 16)
  const button = content('button', 80, 30, [icon])
  const title = { ...content('h1', 12, 32), filter: 'brightness(0.95)' }
  const belowViewport = content('p', 800, 40)
  const clipped = content('button', 350, 30)
  const card = content('div', 60, 120, [button], ['ui-card'])
  const cardBottom = content('div', 200, 90, [], ['ui-card'])
  const container = { ...content('div', 0, 300, [title, card, cardBottom, belowViewport, clipped]), overflow: 'auto' }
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
  return {
    ...layers, paint, setReady, stop, listeners, preference, svg,
    icon, button, title, card, cardBottom, belowViewport, clipped, container,
  }
}

afterEach(() => vi.unstubAllGlobals())

test('首屏就绪后焦点标题做光学对焦淡入，主体卡片清晰错峰且不注入 SVG 滤镜池', () => {
  const route = routeFixture()
  route.paint()
  expect(route.page.inert).toBe(true)
  expect(route.skeleton.hidden).toBe(true)

  route.setReady(true)
  route.paint()
  expect(route.page.dataset.routeWaiting).toBe('')
  route.setReady(false)
  route.paint()
  expect(route.card.animate).not.toHaveBeenCalled()
  expect(route.title.animate).not.toHaveBeenCalled()

  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.skeleton.hidden).toBe(true)
  expect(route.skeleton.animate).not.toHaveBeenCalled()
  expect(route.page.dataset.routeWaiting).toBeUndefined()
  expect(route.page.inert).toBe(true)
  expect(route.listeners.size).toBe(0)

  // 焦点层：各向同性高斯模糊 + 微缩合焦，保留原有滤镜
  expect(route.title.animate).toHaveBeenCalledTimes(1)
  const [titleFrames, titleTiming] = route.title.animate.mock.calls[0]
  expect(titleTiming.delay).toBe(0)
  expect(titleTiming.duration).toBeCloseTo(400 * 0.92)
  expect(titleTiming.easing).toBe('cubic-bezier(0.2, 0, 0, 1)')
  expect(titleFrames[0]).toMatchObject({ opacity: 0, filter: 'brightness(0.95) blur(8px)', scale: '0.985', translate: '0 4px' })
  expect(titleFrames[1]).toMatchObject({ filter: 'brightness(0.95) blur(2.6px)', offset: 0.38 })
  expect(titleFrames[2]).toMatchObject({ opacity: '1', filter: 'brightness(0.95)', scale: '1', translate: '0 0', offset: 1 })

  // 主体层：清晰无模糊，自上而下轻浮错峰，不重复动画卡片内部子节点
  expect(route.card.animate).toHaveBeenCalledTimes(1)
  expect(route.cardBottom.animate).toHaveBeenCalledTimes(1)
  const [cardFrames, cardTiming] = route.card.animate.mock.calls[0]
  const [, cardBottomTiming] = route.cardBottom.animate.mock.calls[0]
  expect(cardFrames[0]).toEqual({ opacity: 0, translate: '0 6px' })
  expect(cardTiming.duration).toBeCloseTo(400 * 0.72)
  expect(cardTiming.easing).toBe('cubic-bezier(0.2, 0, 0, 1)')
  expect(cardBottomTiming.delay!).toBeGreaterThan(cardTiming.delay!)

  for (const staticPart of [route.page, route.container, route.button, route.icon, route.belowViewport, route.clipped]) {
    expect(staticPart.animate).not.toHaveBeenCalled()
  }
  expect(route.svg.createdSvgs).toHaveLength(0)

  // 最晚结束的动画完成后恢复交互并清理监听
  const bottomAnim = route.cardBottom.animate.mock.results[0].value
  bottomAnim.onfinish?.()
  expect(route.page.inert).toBe(false)
  expect(route.title.animate.mock.results[0].value.cancel).toHaveBeenCalledOnce()
  expect(route.card.animate.mock.results[0].value.cancel).toHaveBeenCalledOnce()
  expect(bottomAnim.cancel).toHaveBeenCalledOnce()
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
  expect(route.card.animate).not.toHaveBeenCalled()
  expect(route.svg.createdSvgs).toHaveLength(0)
})

test('动效播放中途切走路由会取消全部动画并恢复交互', () => {
  const route = routeFixture()
  route.setReady(true)
  route.paint()
  route.paint()
  const titleAnim = route.title.animate.mock.results[0].value
  const cardAnim = route.card.animate.mock.results[0].value
  const bottomAnim = route.cardBottom.animate.mock.results[0].value

  route.stop()
  expect(titleAnim.cancel).toHaveBeenCalledOnce()
  expect(cardAnim.cancel).toHaveBeenCalledOnce()
  expect(bottomAnim.cancel).toHaveBeenCalledOnce()
  expect(route.page.inert).toBe(false)
})

test('减少动态效果时仍等待首屏，但就绪后直接显示', () => {
  const route = routeFixture(true)
  expect(route.page.inert).toBe(true)
  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.page.inert).toBe(false)
  expect(route.skeleton.animate).not.toHaveBeenCalled()
  expect(route.card.animate).not.toHaveBeenCalled()
  expect(route.svg.createdSvgs).toHaveLength(0)
  expect(route.listeners.size).toBe(0)
})
