export type Density = 'compact' | 'comfortable' | 'spacious'

export const densityLabels: Record<Density, string> = {
  compact: '紧凑',
  comfortable: '舒适',
  spacious: '宽松',
}

const densityKey = 'aureus-density'
const defaultDensity: Density = 'comfortable'
const listeners = new Set<() => void>()
let boundWindow: Window | undefined

function parseDensity(value: string | null | undefined): Density {
  return value === 'compact' || value === 'spacious' ? value : defaultDensity
}

function setDensity(density: Density) {
  if (typeof document !== 'undefined') document.documentElement.dataset.density = density
  for (const listener of listeners) listener()
}

/** 读取控制台当前使用的排版密度。 */
export function currentDensity(): Density {
  return typeof document === 'undefined' ? defaultDensity : parseDensity(document.documentElement.dataset.density)
}

/** 初始化排版密度，并同步本地存储的跨标签页变更。 */
export function initializeDensity(): void {
  if (typeof window === 'undefined') return
  let density = defaultDensity
  try { density = parseDensity(window.localStorage.getItem(densityKey)) } catch {}
  setDensity(density)

  if (boundWindow === window) return
  boundWindow = window
  window.addEventListener('storage', event => {
    if (event.key !== null && event.key !== densityKey) return
    setDensity(parseDensity(event.newValue))
  })
}

/** 保存排版密度。恢复默认时清除本地覆写。 */
export function applyDensity(density: Density, restore = false): void {
  setDensity(restore ? defaultDensity : density)
  try {
    if (restore) window.localStorage.removeItem(densityKey)
    else window.localStorage.setItem(densityKey, density)
  } catch {}
}

/** 订阅当前和其他标签页的密度变化。 */
export function subscribeDensity(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
