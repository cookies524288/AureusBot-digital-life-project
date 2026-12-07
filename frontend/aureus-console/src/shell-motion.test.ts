import { afterEach, expect, test, vi } from 'vitest'

import { revealReadyRoute } from './shell-motion'

function svgStub() {
  const createdSvgs: {
    attributes: Record<string, string>
    style: Record<string, string>
    children: unknown[]
    remove: ReturnType<typeof vi.fn>
    blurs: { stdCalls: [number, number][]; attributes: Record<string, string> }[]
  }[] = []

  const body = {
    appendChild: vi.fn((node: unknown) => node),
  }

  vi.stubGlobal('document', {
    documentElement: { getAttribute: () => null },
    body,
    createElementNS: vi.fn((_ns: string, tag: string) => {
      const attributes: Record<string, string> = {}
      const children: unknown[] = []
      const node: Record<string, unknown> = {
        tagName: tag,
        attributes,
        children,
        style: {} as Record<string, string>,
        setAttribute: vi.fn((name: string, value: string) => { attributes[name] = value }),
        appendChild: vi.fn((child: unknown) => {
          children.push(child)
          if (tag === 'svg' || tag === 'defs' || tag === 'filter') {
            const currentSvg = createdSvgs.at(-1)
            if (currentSvg && (child as { tagName?: string }).tagName === 'feGaussianBlur') {
              currentSvg.blurs.push(child as { stdCalls: [number, number][]; attributes: Record<string, string> })
            }
          }
          return child
        }),
        remove: vi.fn(),
      }
      if (tag === 'feGaussianBlur') {
        const stdCalls: [number, number][] = []
        node.stdCalls = stdCalls
        node.setStdDeviation = vi.fn((x: number, y: number) => { stdCalls.push([x, y]) })
      }
      if (tag === 'svg') {
        const record = {
          attributes,
          style: node.style as Record<string, string>,
          children,
          remove: node.remove as ReturnType<typeof vi.fn>,
          blurs: [],
        }
        createdSvgs.push(record)
      }
      return node
    }),
  })

  return { createdSvgs, body }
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
    '--motion-route': '580ms',
    '--motion-route-skeleton': '200ms',
    '--motion-route-blur': '14px',
    '--motion-route-blur-x': '4px',
    '--motion-route-module-blur': '18px',
    '--motion-route-module-blur-x': '5px',
    '--motion-route-offset': '12px',
    '--motion-route-ease': 'cubic-bezier(0.16, 1, 0.3, 1)',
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
      matches: (selector: string) => selector.split(',').some(item => {
        const trimmed = item.trim()
        if (trimmed.startsWith('.')) return classes.includes(trimmed.slice(1))
        return trimmed === tag
      }),
      getBoundingClientRect: () => ({ top, bottom: top + height, width: 600, height, left: 0, right: 600 }),
    }
  }

  const icon = content('svg', 40, 16)
  const button = { ...content('button', 40, 30, [icon]), filter: 'brightness(0.8)' }
  const title = content('h1', 40, 30)
  const chart = content('canvas', 120, 220)
  const belowViewport = content('p', 800, 40)
  const clipped = content('button', 350, 30)
  const card = content('div', 20, 260, [chart, clipped, button, title], ['ui-card'])
  const container = { ...content('div', 0, 300, [card, belowViewport]), overflow: 'auto' }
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
    icon, button, title, chart, card, belowViewport, clipped, container,
  }
}

afterEach(() => vi.unstubAllGlobals())

test('首屏就绪后先让模块偏纵向模糊淡入，再让文字内容自上而下错峰模糊淡入', () => {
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

  // 阶段一：模块先以偏纵向大模糊入场
  expect(route.card.animate).toHaveBeenCalledTimes(1)
  const [cardFrames, cardTiming] = route.card.animate.mock.calls[0]
  expect(cardTiming.delay).toBe(0)
  expect(cardTiming.duration).toBeCloseTo(580 * 0.42)
  expect(cardTiming.easing).toBe('cubic-bezier(0.16, 1, 0.3, 1)')
  expect(cardFrames[0]).toMatchObject({ opacity: 0, translate: '0 10px' })
  expect(String(cardFrames[0].filter)).toMatch(/^url\(#aureus-route-blur-\d+-module-0\)$/)
  expect(cardFrames[2]).toMatchObject({ opacity: '1', translate: '0 0', filter: 'none', offset: 1 })

  // 阶段二：文字与控件随后自上而下错峰入场，并保留原有滤镜
  expect(route.title.animate).toHaveBeenCalledTimes(1)
  expect(route.button.animate).toHaveBeenCalledTimes(1)
  expect(route.chart.animate).toHaveBeenCalledTimes(1)

  const [titleFrames, titleTiming] = route.title.animate.mock.calls[0]
  const [buttonFrames, buttonTiming] = route.button.animate.mock.calls[0]
  const [, chartTiming] = route.chart.animate.mock.calls[0]

  expect(titleTiming.delay).toBeCloseTo(580 * 0.22)
  expect(buttonTiming.delay).toBeCloseTo(titleTiming.delay!)
  expect(chartTiming.delay!).toBeGreaterThan(titleTiming.delay!)
  expect(titleFrames[0]).toMatchObject({ opacity: 0, translate: '0 12px' })
  expect(String(buttonFrames[0].filter)).toMatch(/^brightness\(0\.8\) url\(#aureus-route-blur-\d+-content-\d+\)$/)
  expect(buttonFrames[2]).toMatchObject({ opacity: '1', translate: '0 0', filter: 'brightness(0.8)', offset: 1 })

  for (const staticPart of [route.page, route.container, route.icon, route.belowViewport, route.clipped]) {
    expect(staticPart.animate).not.toHaveBeenCalled()
  }

  // SVG 滤镜池：初始为偏纵向模糊（y > x > 0），推进帧后平滑归零
  expect(route.svg.createdSvgs).toHaveLength(1)
  const pool = route.svg.createdSvgs[0]
  expect(pool.attributes['data-aureus-route-blur']).toBe('')
  expect(pool.blurs.length).toBeGreaterThanOrEqual(2)
  expect(pool.blurs[0].stdCalls[0]).toEqual([5, 18])
  expect(pool.blurs[1].stdCalls[0]).toEqual([4, 14])

  route.paint(100)
  const midCall = pool.blurs[0].stdCalls.at(-1)!
  expect(midCall[1]).toBeGreaterThan(midCall[0])
  expect(midCall[1]).toBeLessThan(18)

  route.paint(1000)
  for (const blur of pool.blurs) {
    expect(blur.stdCalls.at(-1)).toEqual([0, 0])
  }

  // 最晚结束的动画完成后恢复交互并移除 SVG 滤镜池
  const chartAnim = route.chart.animate.mock.results[0].value
  chartAnim.onfinish?.()
  expect(route.page.inert).toBe(false)
  expect(pool.remove).toHaveBeenCalledOnce()
  expect(route.card.animate.mock.results[0].value.cancel).toHaveBeenCalledOnce()
  expect(chartAnim.cancel).toHaveBeenCalledOnce()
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

test('动效播放中途切走路由会清理滤镜池并取消全部动画', () => {
  const route = routeFixture()
  route.setReady(true)
  route.paint()
  route.paint()
  expect(route.svg.createdSvgs).toHaveLength(1)
  const pool = route.svg.createdSvgs[0]
  const cardAnim = route.card.animate.mock.results[0].value
  const chartAnim = route.chart.animate.mock.results[0].value

  route.stop()
  expect(pool.remove).toHaveBeenCalledOnce()
  expect(cardAnim.cancel).toHaveBeenCalledOnce()
  expect(chartAnim.cancel).toHaveBeenCalledOnce()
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
