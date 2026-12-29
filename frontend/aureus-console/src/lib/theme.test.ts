import { afterEach, describe, expect, test, vi } from 'vitest'

import { applyTheme, currentTheme, initializeTheme, subscribeTheme, THEME_CHANGE_EVENT, toggleTheme } from './theme'

function createFakeEnv(initial: Record<string, string> = {}) {
  const store = new Map<string, string>(Object.entries(initial))
  const listeners = new Map<string, Array<(event: StorageEvent) => void>>()
  const dispatched: string[] = []
  const classes = new Set<string>()
  const dataset: Record<string, string | undefined> = {}
  const scheme = { content: 'light dark' }

  vi.stubGlobal('document', {
    querySelector: (selector: string) => selector === 'meta[name="color-scheme"]' ? scheme : null,
    documentElement: {
      dataset,
      classList: {
        toggle: (name: string, force?: boolean) => {
          if (force === undefined) {
            if (classes.has(name)) classes.delete(name)
            else classes.add(name)
          } else if (force) {
            classes.add(name)
          } else {
            classes.delete(name)
          }
          return classes.has(name)
        },
        contains: (name: string) => classes.has(name),
      },
    },
  })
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
    dispatchEvent: (event: CustomEvent) => {
      dispatched.push(event.type)
      return true
    },
  })

  return {
    scheme,
    dataset,
    classes,
    store,
    dispatched,
    fireStorage: (key: string | null, newValue: string | null) => {
      for (const handler of listeners.get('storage') ?? []) {
        handler({ key, newValue } as StorageEvent)
      }
    },
  }
}

afterEach(() => { vi.unstubAllGlobals() })

describe('theme.ts', () => {
  test('初始化、切换与 .dark 类名同步及事件通知', () => {
    const env = createFakeEnv({ 'aureus-theme': 'dark' })
    expect(initializeTheme()).toBe('dark')
    expect(env.scheme.content).toBe('dark')
    expect(env.dataset.theme).toBe('dark')
    expect(env.classes.has('dark')).toBe(true)
    expect(currentTheme()).toBe('dark')

    const onSub = vi.fn()
    const stop = subscribeTheme(onSub)
    expect(toggleTheme()).toBe('light')
    expect(env.scheme.content).toBe('light')
    expect(env.dataset.theme).toBe('light')
    expect(env.classes.has('dark')).toBe(false)
    expect(env.store.get('aureus-theme')).toBe('light')
    expect(env.dispatched).toContain(THEME_CHANGE_EVENT)
    expect(onSub).toHaveBeenCalledTimes(1)

    applyTheme('dark')
    expect(env.classes.has('dark')).toBe(true)
    expect(onSub).toHaveBeenCalledTimes(2)
    stop()
  })

  test('跨标签 storage 变化同步主题与 .dark', () => {
    const env = createFakeEnv()
    initializeTheme()
    expect(currentTheme()).toBe('light')

    const onSub = vi.fn()
    const stop = subscribeTheme(onSub)
    env.fireStorage('aureus-theme', 'dark')
    expect(env.scheme.content).toBe('dark')
    expect(env.dataset.theme).toBe('dark')
    expect(env.classes.has('dark')).toBe(true)
    expect(onSub).toHaveBeenCalledTimes(1)

    env.fireStorage('aureus-theme', null)
    expect(env.scheme.content).toBe('light')
    expect(env.dataset.theme).toBe('light')
    expect(env.classes.has('dark')).toBe(false)
    stop()
  })
})
