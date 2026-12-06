import { afterEach, expect, test, vi } from 'vitest'

import { startRouteEntrance } from './controller'
import { applyMotionPresets, currentMotionPreset, DEFAULT_MOTION_PRESETS, MOTION_SLOT_NAMES, motionPresetAttributes, resetMotionPresets, type MotionPresetMap } from './presets'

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
  const tokens = { '--motion-route': '500ms', '--motion-route-offset': '12px' }
  vi.stubGlobal('getComputedStyle', () => ({ opacity: '0.9', getPropertyValue: (name: keyof typeof tokens) => tokens[name] }))
  const animation = { cancel: vi.fn(), onfinish: null as (() => void) | null }
  const page = { dataset: { routeWaiting: '' }, inert: true, animate: vi.fn(() => animation) }
  return { page, element: page as unknown as HTMLElement, animation, preference }
}

afterEach(() => vi.unstubAllGlobals())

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
      : [{ opacity: 0, translate: '0 12px' }, { opacity: '0.9', translate: '0 0' }],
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
