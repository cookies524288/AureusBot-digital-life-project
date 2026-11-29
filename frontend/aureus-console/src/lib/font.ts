const fontKey = 'aureus-font'
type Font = 'pixel' | 'system'

export function currentFont(): Font {
  return typeof document !== 'undefined' && document.documentElement.dataset.font === 'system' ? 'system' : 'pixel'
}

export function initializeFont() {
  try {
    document.documentElement.dataset.font = localStorage.getItem(fontKey) === 'system' ? 'system' : 'pixel'
  } catch {
    document.documentElement.dataset.font = 'pixel'
  }
}

export function applyFont(font: Font, restore: boolean) {
  document.documentElement.dataset.font = font
  try {
    if (restore) localStorage.removeItem(fontKey)
    else localStorage.setItem(fontKey, font)
  } catch {}
}
