import { afterEach, expect, test, vi } from 'vitest'

import { applyDensity, currentDensity, initializeDensity, subscribeDensity } from './density'

function createFakeEnvironment(saved?: string) {
  const storage = new Map<string, string>()
  if (saved !== undefined) storage.set('aureus-density', saved)
  const dataset: Record<string, string> = {}
  const addEventListener = vi.fn<(type: string, listener: (event: StorageEvent) => void) => void>()
  vi.stubGlobal('document', { documentElement: { dataset } })
  vi.stubGlobal('window', {
    localStorage: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: storage.set.bind(storage),
      removeItem: storage.delete.bind(storage),
    },
    addEventListener,
  })
  return {
    storage,
    dataset,
    addEventListener,
    storageChanged(key: string | null, newValue: string | null) {
      const listener = addEventListener.mock.calls[0][1]
      listener({ key, newValue } as StorageEvent)
    },
  }
}

afterEach(() => vi.unstubAllGlobals())

test.each([undefined, 'unrecognized'])('未保存或非法密度 %s 使用舒适档', saved => {
  const { dataset } = createFakeEnvironment(saved)
  initializeDensity()
  expect(currentDensity()).toBe('comfortable')
  expect(dataset.density).toBe('comfortable')
})

test('切换密度立即生效，重新初始化可读回保存值，恢复默认清除覆写', () => {
  const { storage, dataset, addEventListener } = createFakeEnvironment('compact')
  initializeDensity()
  expect(dataset.density).toBe('compact')
  applyDensity('spacious')
  expect(dataset.density).toBe('spacious')
  expect(storage.get('aureus-density')).toBe('spacious')
  delete dataset.density
  initializeDensity()
  expect(currentDensity()).toBe('spacious')
  expect(addEventListener).toHaveBeenCalledOnce()
  applyDensity('spacious', true)
  expect(currentDensity()).toBe('comfortable')
  expect(storage.has('aureus-density')).toBe(false)
})

test('跨标签页同步并通知订阅者，忽略其他偏好', () => {
  const environment = createFakeEnvironment()
  initializeDensity()
  const observed: string[] = []
  const unsubscribe = subscribeDensity(() => observed.push(currentDensity()))
  try {
    environment.storageChanged('aureus-font', 'system')
    environment.storageChanged('aureus-density', 'compact')
    environment.storageChanged(null, null)
    expect(observed).toEqual(['compact', 'comfortable'])
    expect(environment.storage.size).toBe(0)
  } finally {
    unsubscribe()
  }
})

test('存储不可用时初次显示舒适档，仍可在当前标签切换', () => {
  createFakeEnvironment()
  Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked') } })
  expect(initializeDensity).not.toThrow()
  expect(currentDensity()).toBe('comfortable')
  expect(() => applyDensity('compact')).not.toThrow()
  expect(currentDensity()).toBe('compact')
})
