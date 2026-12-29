import { afterEach, describe, expect, test, vi } from 'vitest'

import { applyFont, currentFont, initializeFont } from './font'

function createFakeEnv(initial: Record<string, string> = {}) {
  const store = new Map<string, string>(Object.entries(initial))
  const listeners = new Map<string, Array<(event: StorageEvent) => void>>()
  const dataset: Record<string, string | undefined> = {}

  vi.stubGlobal('document', { documentElement: { dataset } })
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => { store.set(key, value) },
    removeItem: (key: string) => { store.delete(key) },
  })
  vi.stubGlobal('window', {
    addEventListener: (type: string, handler: (event: StorageEvent) => void) => {
      const list = listeners.get(type) ?? []
      list.push(handler)
      listeners.set(type, list)
    },
  })

  return {
    dataset,
    store,
    fireStorage: (key: string | null, newValue: string | null) => {
      for (const handler of listeners.get('storage') ?? []) {
        handler({ key, newValue } as StorageEvent)
      }
    },
  }
}

afterEach(() => { vi.unstubAllGlobals() })

describe('font.ts', () => {
  test('未保存字体时默认使用 pixel，不覆盖已有选择', () => {
    const env = createFakeEnv()
    initializeFont()
    expect(env.dataset.font).toBe('pixel')
    expect(currentFont()).toBe('pixel')

    const savedEnv = createFakeEnv({ 'aureus-font': 'system' })
    initializeFont()
    expect(savedEnv.dataset.font).toBe('system')
    expect(currentFont()).toBe('system')
  })

  test('applyFont 支持写入与恢复默认，并响应跨标签 storage 同步', () => {
    const env = createFakeEnv()
    initializeFont()
    applyFont('system', false)
    expect(env.dataset.font).toBe('system')
    expect(env.store.get('aureus-font')).toBe('system')

    applyFont('pixel', true)
    expect(env.dataset.font).toBe('pixel')
    expect(env.store.has('aureus-font')).toBe(false)

    env.fireStorage('aureus-font', 'system')
    expect(env.dataset.font).toBe('system')
    env.fireStorage('aureus-font', null)
    expect(env.dataset.font).toBe('pixel')
  })
})
