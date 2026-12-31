import { afterEach, expect, test, vi } from 'vitest'

import { revealReadyRoute, startRouteEntrance } from './controller'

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

function routeFixture(reducedMotion = false, reveal?: Parameters<typeof revealReadyRoute>[1]) {
  const svg = svgStub()
  const preference = { matches: reducedMotion, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)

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
    getPropertyValue: () => '',
  }))

  function layer() {
    return {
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
  const stop = revealReadyRoute(page as unknown as HTMLElement, reveal)
  return {
    page, stop, preference, svg, content,
    icon, button, title, card, cardBottom, belowViewport, clipped, container,
  }
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('切页按标题、说明和列表项错峰上移对焦，图片单独淡入，中途切走立即清理', () => {
  const { content, stop } = routeFixture()
  stop()
  const title = { ...content('h1', 12, 60), filter: 'brightness(0.95)' }
  const paragraph = content('p', 80, 64)
  const icon = content('svg', 150, 20)
  const first = content('li', 150, 32, [icon])
  const second = content('li', 190, 32)
  const photo = content('img', 50, 180)
  const panel = {
    ...content('div', 75, 200, [paragraph, first, second], ['ui-card']),
    querySelector: (selector: string) => [paragraph, first, second].find(child => child.matches(selector)) ?? null,
  }
  const page = { ...content('div', 0, 600, [title, panel, photo]), dataset: { routeWaiting: 'switching' }, inert: true }
  const cancel = startRouteEntrance(page as unknown as HTMLElement, { switching: true })
  expect(page.inert).toBe(false)
  expect(page.animate).not.toHaveBeenCalled()
  expect(title.animate).toHaveBeenCalledWith([
    { filter: 'brightness(0.95) blur(8px)', opacity: 0, translate: '0 12px' },
    { filter: 'brightness(0.95)', opacity: '1', translate: '0 0' },
  ], expect.objectContaining({ delay: 0, duration: 600, fill: 'backwards' }))
  expect([paragraph, first, second].map(item => item.animate.mock.calls[0][1].delay)).toEqual([50, 140, 190])
  expect(photo.animate.mock.calls[0][1].delay).toBe(120)
  expect(photo.animate.mock.calls[0][0][0]).not.toHaveProperty('translate')
  expect(icon.animate).not.toHaveBeenCalled()
  expect(panel.animate).not.toHaveBeenCalled()
  cancel?.()
  for (const item of [title, paragraph, first, second, photo]) {
    expect(item.animate.mock.results[0].value.cancel).toHaveBeenCalledOnce()
  }
})

test('路由提交后立即入场，焦点标题做光学对焦淡入，主体卡片清晰错峰且不注入 SVG 滤镜池', () => {
  const route = routeFixture()
  expect(route.page.dataset.routeWaiting).toBeUndefined()
  expect(route.page.inert).toBe(true)

  // 焦点层：各向同性高斯模糊 + 微缩合焦，保留原有滤镜
  expect(route.title.animate).toHaveBeenCalledTimes(1)
  const [titleFrames, titleTiming] = route.title.animate.mock.calls[0]
  expect(titleTiming.delay).toBe(0)
  expect(titleTiming.duration).toBe(460)
  expect(titleTiming.easing).toBe('cubic-bezier(0.28, 0.2, 0.23, 1)')
  expect(titleFrames[0]).toEqual({ offset: 0, opacity: 0, filter: 'brightness(0.95) blur(5px)' })
  expect(titleFrames[1]).toEqual({
    opacity: '0.88', filter: 'brightness(0.95) blur(1.4px)', offset: 0.84,
  })
  expect(titleFrames[2]).toEqual({ opacity: '1', filter: 'brightness(0.95)', offset: 1 })

  // Stagger sharp cards without replaying their children.
  expect(route.card.animate).toHaveBeenCalledTimes(1)
  expect(route.cardBottom.animate).toHaveBeenCalledTimes(1)
  const [cardFrames, cardTiming] = route.card.animate.mock.calls[0]
  const [, cardBottomTiming] = route.cardBottom.animate.mock.calls[0]
  expect(cardFrames[0]).toEqual({ opacity: 0.72 })
  expect(cardTiming.duration).toBe(400)
  expect(cardTiming.easing).toBe(titleTiming.easing)
  expect(cardTiming.delay).toBe(70)
  expect(cardBottomTiming.delay).toBe(210)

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

test('仅启动壳可延迟路由入场，启动期间离开页面会取消待播放的动画', () => {
  const cancel = vi.fn()
  const route = routeFixture(false, () => cancel)
  expect(route.page.inert).toBe(true)
  route.stop()
  expect(cancel).toHaveBeenCalledOnce()
  expect(route.card.animate).not.toHaveBeenCalled()
})

test('动效播放中途切走路由会取消全部动画并恢复交互', () => {
  const route = routeFixture()
  const titleAnim = route.title.animate.mock.results[0].value
  const cardAnim = route.card.animate.mock.results[0].value
  const bottomAnim = route.cardBottom.animate.mock.results[0].value

  route.stop()
  expect(titleAnim.cancel).toHaveBeenCalledOnce()
  expect(cardAnim.cancel).toHaveBeenCalledOnce()
  expect(bottomAnim.cancel).toHaveBeenCalledOnce()
  expect(route.page.inert).toBe(false)
})

test('减少动态效果时路由提交后直接显示', () => {
  const route = routeFixture(true)
  expect(route.page.inert).toBe(false)
  expect(route.card.animate).not.toHaveBeenCalled()
  expect(route.svg.createdSvgs).toHaveLength(0)
})

test('切页等首屏加载完成，屏外占位不阻塞，切走后取消等待', () => {
  vi.useFakeTimers()
  let check: () => void
  let changed: () => void
  const disconnect = vi.fn()
  vi.stubGlobal('MutationObserver', class {
    constructor(callback: () => void) { changed = callback }
    observe() {}
    disconnect = disconnect
  })
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => { check = callback; return 1 })
  const cancel = vi.fn()
  vi.stubGlobal('cancelAnimationFrame', cancel)
  vi.stubGlobal('getComputedStyle', () => ({ visibility: 'visible' }))
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  const box = (top: number) => ({ getBoundingClientRect: () => ({ top, bottom: top + 50, left: 0, right: 90, width: 90, height: 50 }) })
  const indicators = [box(10), box(80)]
  const page = { ...box(0), dataset: { routeWaiting: 'switching' }, inert: true,
    querySelectorAll: (selector: string) => selector === '.ui-loading-dots' ? indicators : [] }
  const start = () => revealReadyRoute(page as unknown as HTMLElement, undefined, { switching: true, preset: 'instant' })
  const stop = start()
  stop()
  vi.advanceTimersByTime(150)
  expect(page.inert).toBe(true)
  expect(cancel).toHaveBeenCalledWith(1)
  expect(disconnect).toHaveBeenCalledOnce()
  const slow = start()
  check!()
  vi.advanceTimersByTime(149)
  expect(page.inert).toBe(true)
  vi.advanceTimersByTime(1)
  expect(page.inert).toBe(false)
  slow()

  page.inert = true
  page.dataset.routeWaiting = 'switching'
  const cleanup = start()
  check!()
  expect(page.inert).toBe(true)
  indicators.shift()
  changed!()
  check!()
  expect(page.inert).toBe(false)
  expect(page.dataset.routeWaiting).toBeUndefined()
  cleanup()
})
