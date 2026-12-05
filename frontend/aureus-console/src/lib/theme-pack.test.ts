import { afterEach, expect, test, vi } from 'vitest'

import { applyTheme } from './theme'
import { getIconOverride } from '../ui/icons/registry'
import { currentMotionPreset } from '../ui/motion/presets'

const pack = {
  active_id: 'sample', revision: 'one', fallback_to_default: false, fallback_reason: null,
  pack: {
    id: 'sample', name: '测试材质', version: '1', modes: ['light'],
    entry_css: ['/themes/sample/tokens.css', '/themes/sample/motion.css'],
    icons: { home: { src: '/themes/sample/home.png' } }, motion_presets: { 'route-enter': 'instant' },
  },
} as const

afterEach(() => vi.unstubAllGlobals())

test('公开首屏等待有序样式加载并在单模式切换时复位图标和动效', async () => {
  const styles = new Set<HTMLLinkElement>()
  const root = { dataset: { theme: 'light' }, classList: { toggle: vi.fn() }, attrs: new Map<string, string>(),
    setAttribute(name: string, value: string) { this.attrs.set(name, value) },
    getAttribute(name: string) { return this.attrs.get(name) },
  }
  const receive = vi.fn(() => new Response(JSON.stringify(pack)))
  vi.stubGlobal('fetch', receive)
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal('localStorage', { setItem: vi.fn() })
  vi.stubGlobal('location', { origin: 'http://localhost' })
  vi.stubGlobal('document', {
    documentElement: root,
    head: { prepend: vi.fn(), append: (node: HTMLLinkElement) => { styles.add(node) } },
    createElement: () => {
      const node = { dataset: {}, remove: () => styles.delete(node as unknown as HTMLLinkElement) }
      return node
    },
  })
  const { initializeThemePack, themePackMessage, THEME_PACK_CHANGE } = await import('./theme-pack')
  const changes = vi.fn()
  window.addEventListener(THEME_PACK_CHANGE, changes)
  const startup = initializeThemePack()
  await vi.waitFor(() => expect(styles.size).toBe(2))
  expect(receive).toHaveBeenCalledWith('/api/theme-packs/active', expect.objectContaining({ credentials: 'same-origin' }))
  const [tokens, motion] = [...styles]
  expect(tokens.href).toBe('/themes/sample/tokens.css?revision=one')
  expect(motion.href).toBe('/themes/sample/motion.css?revision=one')
  tokens.onload?.(new Event('load'))
  expect(tokens.media).toBe('not all')
  motion.onload?.(new Event('load'))
  await startup
  expect([...styles].map(node => node.media)).toEqual(['all', 'all'])
  expect(getIconOverride('home')?.src).toBe('/themes/sample/home.png?revision=one')
  expect(currentMotionPreset('route-enter')).toBe('instant')

  applyTheme('dark')
  await vi.waitFor(() => expect(styles.size).toBe(0))
  expect(getIconOverride('home')).toBeUndefined()
  expect(currentMotionPreset('route-enter')).toBe('blur-reveal')
  const event = changes.mock.lastCall?.[0] as CustomEvent
  expect(themePackMessage(event.detail)).toContain('默认材质')
})
