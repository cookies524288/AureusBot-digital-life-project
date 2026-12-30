import { afterEach, expect, test, vi } from 'vitest'

import { startRouteEntrance } from './controller'
import {
  applyMotionPresets, currentMotionPreset, DEFAULT_MOTION_PRESETS, MOTION_SLOT_NAMES, motionPresetAttributes,
  resetMotionPresets, watchMotionPreset, type MotionPresetMap, type MotionSlot,
} from './presets'

// Each row represents a distinct transition owner exercised in the production gallery.
const quiet: Required<MotionPresetMap> = {
  'route-enter': 'instant', 'dialog-enter': 'instant', 'drawer-enter': 'instant',
  press: 'none', notice: 'instant', 'status-pulse': 'none', 'activity-blink': 'none',
  'flow-dash': 'none', 'ambient-orbit': 'none', 'nav-expand': 'instant', 'card-hover': 'none',
  'tab-switch': 'instant', 'control-feedback': 'instant', 'item-enter': 'instant',
}

function documentFixture() {
  const dataset: Record<string, string> = {}
  const datasetKey = (attribute: string) => attribute.slice(5).replace(/-([a-z])/g, (_, letter: string) => letter.toUpperCase())
  vi.stubGlobal('document', { documentElement: {
    dataset,
    getAttribute: (name: string) => dataset[datasetKey(name)] ?? null,
    setAttribute: (name: string, value: string) => { dataset[datasetKey(name)] = value },
  } })
  return dataset
}

function routeFixture(reducedMotion = false) {
  const preference = { matches: reducedMotion, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)
  const tokens = { '--motion-route': '500ms' }
  vi.stubGlobal('getComputedStyle', () => ({ opacity: '0.9', getPropertyValue: (name: keyof typeof tokens) => tokens[name] }))
  const animation = { cancel: vi.fn(), onfinish: null as (() => void) | null }
  const page = { dataset: { routeWaiting: '' }, inert: true, animate: vi.fn(() => animation) }
  return { page, element: page as unknown as HTMLElement, animation, preference }
}

afterEach(() => vi.unstubAllGlobals())

test.each(MOTION_SLOT_NAMES)('%s 只中断自己的动效，重复读取与停止订阅不再触发', slot => {
  documentFixture()
  const changed: MotionSlot[] = []
  const detach = MOTION_SLOT_NAMES.map(name => watchMotionPreset(name, () => changed.push(name)))
  const options = { [slot]: quiet[slot] }
  applyMotionPresets(options)
  expect(currentMotionPreset(slot)).toBe(quiet[slot])
  expect(changed).toEqual([slot])
  applyMotionPresets(options)
  expect(changed).toEqual([slot])
  resetMotionPresets()
  expect(currentMotionPreset(slot)).toBe(DEFAULT_MOTION_PRESETS[slot])
  expect(changed).toEqual([slot, slot])
  detach.forEach(stop => stop())
  applyMotionPresets(options)
  expect(changed).toEqual([slot, slot])
})

test('根节点的数据属性提供全站预设，独立预览可复用属性名', () => {
  const dataset = documentFixture()
  expect(currentMotionPreset('notice')).toBe('fade-progress')
  applyMotionPresets({ 'route-enter': 'fade', 'dialog-enter': 'pop', notice: 'slide-progress' })
  expect(dataset).toMatchObject({ motionRouteEnter: 'fade', motionDialogEnter: 'pop', motionNotice: 'slide-progress' })
  expect(Object.keys(dataset)).toHaveLength(14)
  expect(currentMotionPreset('route-enter')).toBe('fade')
  expect(motionPresetAttributes('notice', 'instant')).toEqual({ 'data-motion-notice': 'instant' })
})

test('拒绝不适用于此槽位的预设，并可恢复全部默认值', () => {
  const dataset = documentFixture()
  applyMotionPresets({ press: 'flat' })
  applyMotionPresets({ 'route-enter': 'pop' } as unknown as MotionPresetMap)
  expect(dataset.motionRouteEnter).toBe('blur-reveal')
  expect(dataset.motionPress).toBe('tactile-3d')
  dataset.motionRouteEnter = 'pop'
  expect(currentMotionPreset('route-enter')).toBe('blur-reveal')
  resetMotionPresets()
  for (const slot of MOTION_SLOT_NAMES) expect(currentMotionPreset(slot)).toBe(DEFAULT_MOTION_PRESETS[slot])
})

test.each(['fade', 'slide-up'] as const)('按 %s 预设播放，并支持中途取消', preset => {
  documentFixture()
  applyMotionPresets({ 'route-enter': preset })
  const { element, page, animation, preference } = routeFixture()
  const stop = startRouteEntrance(element)
  expect(page.inert).toBe(false)
  expect(page.dataset.routeWaiting).toBeUndefined()
  expect(page.animate).toHaveBeenCalledExactlyOnceWith(
    preset === 'fade' ? [{ opacity: 0 }, { opacity: '0.9' }]
      : [{ opacity: 0 }, { opacity: '0.9', offset: 0.85 }, { opacity: '0.9' }],
    { duration: 500 },
  )
  expect(preference.addEventListener).toHaveBeenCalledExactlyOnceWith('change', stop)
  stop?.()
  expect(animation.cancel).toHaveBeenCalledOnce()
  expect(preference.removeEventListener).toHaveBeenCalledExactlyOnceWith('change', stop)
})

test.each([{ reduced: true, preset: 'slide-up' }, { reduced: false, preset: 'instant' }] as const)(
  '减少动态或使用即时预设时立即显示页面', ({ reduced, preset }) => {
    const { element, page } = routeFixture(reduced)
    expect(startRouteEntrance(element, { preset })).toBeUndefined()
    expect(page.inert).toBe(false)
    expect(page.dataset.routeWaiting).toBeUndefined()
    expect(page.animate).not.toHaveBeenCalled()
  },
)

test('新增交互槽位可逐项静默、覆盖与恢复', () => {
  const dataset = documentFixture()
  applyMotionPresets({
    'card-hover': 'none', 'tab-switch': 'instant', 'control-feedback': 'instant', 'item-enter': 'fade',
  })
  expect(dataset).toMatchObject({
    motionCardHover: 'none', motionTabSwitch: 'instant', motionControlFeedback: 'instant', motionItemEnter: 'fade',
  })
  resetMotionPresets()
  expect(currentMotionPreset('card-hover')).toBe('lift')
  expect(currentMotionPreset('tab-switch')).toBe('reveal')
  expect(currentMotionPreset('control-feedback')).toBe('responsive')
  expect(currentMotionPreset('item-enter')).toBe('rise')
})

test('blur-reveal 仅对焦点标题做各向同性对焦模糊，主体卡片清晰错峰且不注入 SVG 滤镜池', () => {
  const dataset = documentFixture()
  const preference = { matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)
  const tokens: Record<string, string> = {
    '--motion-route': '400ms',
    '--motion-route-blur': '8px',
    '--motion-route-ease': 'cubic-bezier(0.2, 0, 0, 1)',
  }
  const makeAnimation = () => ({ cancel: vi.fn(), onfinish: null as (() => void) | null })
  const makeNode = (selectorMatch: string, top: number, children: unknown[] = []) => ({
    matches: (selector: string) => selector.split(',').some(part => part.trim() === selectorMatch),
    querySelector: () => null,
    getBoundingClientRect: () => ({ top, right: 300, bottom: top + 40, left: 0, width: 300, height: 40 }),
    children,
    textContent: '文本',
    animate: vi.fn(() => makeAnimation()),
    parentElement: null as unknown,
  })
  const heading = makeNode('h1', 20)
  const cardTop = makeNode('.ui-card', 100)
  const cardBottom = makeNode('.ui-card', 260)
  const page = {
    dataset: { routeWaiting: '' },
    inert: true,
    children: [heading, cardTop, cardBottom],
    getBoundingClientRect: () => ({ top: 0, right: 800, bottom: 600, left: 0, width: 800, height: 600 }),
    animate: vi.fn(() => makeAnimation()),
  }
  heading.parentElement = page
  cardTop.parentElement = page
  cardBottom.parentElement = page

  vi.stubGlobal('getComputedStyle', () => ({
    display: 'block',
    visibility: 'visible',
    overflowX: 'visible',
    overflowY: 'visible',
    backgroundColor: 'rgba(0, 0, 0, 0)',
    borderTopWidth: '0px',
    borderRightWidth: '0px',
    borderBottomWidth: '0px',
    borderLeftWidth: '0px',
    boxShadow: 'none',
    filter: 'none',
    opacity: '1',
    getPropertyValue: (name: string) => tokens[name] ?? '',
  }))

  const stop = startRouteEntrance(page as unknown as HTMLElement, { preset: 'blur-reveal' })
  expect(dataset).toEqual({})
  expect(page.dataset.routeWaiting).toBeUndefined()
  expect(heading.animate).toHaveBeenCalledOnce()
  const [headingFrames, headingOptions] = heading.animate.mock.calls[0] as unknown as [Keyframe[], KeyframeAnimationOptions]
  expect(headingFrames[0]).toMatchObject({ opacity: 0, filter: 'blur(8px)' })
  expect(headingFrames[1]).toMatchObject({ filter: 'blur(2.2px)', offset: 0.84 })
  expect(headingOptions.duration).toBe(368)
  expect(headingOptions.easing).toBe('cubic-bezier(0.2, 0, 0, 1)')

  expect(cardTop.animate).toHaveBeenCalledOnce()
  expect(cardBottom.animate).toHaveBeenCalledOnce()
  const [cardTopFrames, cardTopOptions] = cardTop.animate.mock.calls[0] as unknown as [Keyframe[], KeyframeAnimationOptions]
  const [cardBottomFrames, cardBottomOptions] = cardBottom.animate.mock.calls[0] as unknown as [Keyframe[], KeyframeAnimationOptions]
  expect(cardTopFrames[0]).toEqual({ opacity: 0.72 })
  expect(cardBottomFrames[0]).toEqual({ opacity: 0.72 })
  expect(cardTopOptions).toMatchObject({ delay: 56, duration: 320 })
  expect(cardBottomOptions).toMatchObject({ delay: 196, duration: 320 })

  stop?.()
  expect(page.inert).toBe(false)
})

test('同框工具条子项按从右到左顺序原位淡入，且不被重复当作主体动画', () => {
  documentFixture()
  const preference = { matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }
  vi.stubGlobal('matchMedia', () => preference)
  const tokens: Record<string, string> = {
    '--motion-route': '400ms',
    '--motion-route-blur': '10px',
    '--motion-route-ease': 'cubic-bezier(0.2, 0, 0, 1)',
  }
  const makeAnimation = () => ({ cancel: vi.fn(), onfinish: null as (() => void) | null })
  const makeItem = (label: string, left: number) => ({
    matches: (selector: string) => selector.split(',').some(part => part.trim() === 'button'),
    querySelector: () => null,
    getBoundingClientRect: () => ({ top: 20, right: left + 80, bottom: 56, left, width: 80, height: 36 }),
    children: [],
    textContent: label,
    animate: vi.fn(() => makeAnimation()),
    parentElement: null as unknown,
  })
  const firstBtn = makeItem('第一个', 400)
  const lastBtn = makeItem('最后一个', 500)
  const toolbar = {
    matches: (selector: string) => selector.split(',').some(part => part.trim() === '.ui-page-header-actions'),
    querySelector: () => null,
    getBoundingClientRect: () => ({ top: 20, right: 600, bottom: 56, left: 400, width: 200, height: 36 }),
    children: [firstBtn, lastBtn],
    textContent: '',
    animate: vi.fn(() => makeAnimation()),
    parentElement: null as unknown,
  }
  const heading = {
    matches: (selector: string) => selector.split(',').some(part => part.trim() === 'h1'),
    querySelector: () => null,
    getBoundingClientRect: () => ({ top: 20, right: 200, bottom: 56, left: 0, width: 200, height: 36 }),
    children: [],
    textContent: '标题',
    animate: vi.fn(() => makeAnimation()),
    parentElement: null as unknown,
  }
  const page = {
    dataset: { routeWaiting: '' },
    inert: true,
    children: [heading, toolbar],
    getBoundingClientRect: () => ({ top: 0, right: 800, bottom: 600, left: 0, width: 800, height: 600 }),
    animate: vi.fn(() => makeAnimation()),
  }
  heading.parentElement = page
  toolbar.parentElement = page
  firstBtn.parentElement = toolbar
  lastBtn.parentElement = toolbar

  vi.stubGlobal('getComputedStyle', () => ({
    display: 'block',
    visibility: 'visible',
    overflowX: 'visible',
    overflowY: 'visible',
    backgroundColor: 'rgba(0, 0, 0, 0)',
    borderTopWidth: '0px',
    borderRightWidth: '0px',
    borderBottomWidth: '0px',
    borderLeftWidth: '0px',
    boxShadow: 'none',
    filter: 'none',
    opacity: '1',
    getPropertyValue: (name: string) => tokens[name] ?? '',
  }))

  const stop = startRouteEntrance(page as unknown as HTMLElement, { preset: 'blur-reveal' })
  expect(toolbar.animate).not.toHaveBeenCalled()
  expect(firstBtn.animate).toHaveBeenCalledOnce()
  expect(lastBtn.animate).toHaveBeenCalledOnce()

  const [lastFrames, lastOptions] = lastBtn.animate.mock.calls[0] as unknown as [Keyframe[], KeyframeAnimationOptions]
  const [firstFrames, firstOptions] = firstBtn.animate.mock.calls[0] as unknown as [Keyframe[], KeyframeAnimationOptions]
  expect(lastFrames).toEqual([{ opacity: 0.72 }, { opacity: '1' }])
  expect(firstFrames).toEqual([{ opacity: 0.72 }, { opacity: '1' }])
  expect(lastOptions).toMatchObject({ delay: 24, duration: 288 })
  expect(firstOptions).toMatchObject({ delay: 64, duration: 288 })

  stop?.()
})

test('切页尊重减少动态效果设置', () => {
  documentFixture()
  const { element, page } = routeFixture(true)
  expect(startRouteEntrance(element, { switching: true })).toBeUndefined()
  expect(page.animate).not.toHaveBeenCalled()
  expect(page.inert).toBe(false)
})
