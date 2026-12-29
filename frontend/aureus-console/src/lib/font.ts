const fontKey = 'aureus-font'
export type Font = 'mixed' | 'pixel' | 'system'

let boundWindow: Window | undefined

function parseFont(value: string | null | undefined): Font {
  return value === 'pixel' || value === 'system' || value === 'mixed' ? value : 'pixel'
}

/** 读取当前生效的字体模式，未设置时默认使用像素字体。 */
export function currentFont(): Font {
  if (typeof document === 'undefined') return 'pixel'
  return parseFont(document.documentElement.dataset.font)
}

/** 初始化字体模式并监听跨标签页 storage 同步，保留用户已保存的选择。 */
export function initializeFont() {
  if (typeof document === 'undefined') return
  try {
    document.documentElement.dataset.font = parseFont(localStorage.getItem(fontKey))
  } catch {
    document.documentElement.dataset.font = 'pixel'
  }
  if (typeof window !== 'undefined' && boundWindow !== window) {
    boundWindow = window
    window.addEventListener('storage', event => {
      if (event.key !== null && event.key !== fontKey) return
      document.documentElement.dataset.font = parseFont(event.newValue)
    })
  }
}

/** 应用字体模式；restore 为 true 时清除本地覆写以恢复默认值。 */
export function applyFont(font: Font, restore: boolean) {
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.font = font
  }
  try {
    if (restore) localStorage.removeItem(fontKey)
    else localStorage.setItem(fontKey, font)
  } catch {}
}
