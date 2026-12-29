import { desktopBridge } from './desktop'

const THEME_KEY = 'aureus-theme'
export const THEME_CHANGE_EVENT = 'aureus-theme-change'
export type Theme = 'light' | 'dark'

const listeners = new Set<() => void>()
let boundWindow: Window | undefined

function parseTheme(value: string | null | undefined): Theme {
  return value === 'dark' ? 'dark' : 'light'
}

function syncDomTheme(theme: Theme) {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  root.dataset.theme = theme
  // 同步 .dark 类名，确保使用 Tailwind/Shadow DOM 的子页面与主壳保持一致。
  root.classList.toggle('dark', theme === 'dark')
  const scheme = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]')
  if (scheme) scheme.content = theme
  desktopBridge?.send(theme === 'dark' ? 'theme-dark' : 'theme-light')
}

function notifyThemeChange(theme: Theme) {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent<Theme>(THEME_CHANGE_EVENT, { detail: theme }))
  }
  for (const listener of listeners) listener()
}

/** 读取当前主题；SSR 或未初始化时默认为浅色。 */
export function currentTheme(): Theme {
  if (typeof document === 'undefined') return 'light'
  return parseTheme(document.documentElement.dataset.theme)
}

/** 初始化主题并监听跨标签页 storage 同步。 */
export function initializeTheme(): Theme {
  let theme: Theme = 'light'
  try {
    theme = parseTheme(localStorage.getItem(THEME_KEY))
  } catch {
    theme = 'light'
  }
  syncDomTheme(theme)
  if (typeof window !== 'undefined' && boundWindow !== window) {
    boundWindow = window
    window.addEventListener('storage', event => {
      if (event.key !== null && event.key !== THEME_KEY) return
      const next = parseTheme(event.newValue)
      syncDomTheme(next)
      notifyThemeChange(next)
    })
  }
  return theme
}

/** 切换并持久化主题，同时派发主题变更事件。 */
export function applyTheme(theme: Theme): Theme {
  syncDomTheme(theme)
  try {
    localStorage.setItem(THEME_KEY, theme)
  } catch {}
  notifyThemeChange(theme)
  return theme
}

/** 在浅色与深色主题之间切换。 */
export function toggleTheme(): Theme {
  return applyTheme(currentTheme() === 'dark' ? 'light' : 'dark')
}

/** 订阅主题变化（含本标签页切换与跨标签页同步），供 useSyncExternalStore 使用。 */
export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
