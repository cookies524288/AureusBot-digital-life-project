const fontKey = 'aureus-font'
type Font = 'mixed' | 'pixel' | 'system'

export function currentFont(): Font {
  if (typeof document === 'undefined') return 'mixed'
  const font = document.documentElement.dataset.font
  return font === 'pixel' || font === 'system' ? font : 'mixed'
}

export function initializeFont() {
  try {
    const stored = localStorage.getItem(fontKey)
    document.documentElement.dataset.font = stored === 'pixel' || stored === 'system' ? stored : 'mixed'
  } catch {
    document.documentElement.dataset.font = 'mixed'
  }
}

export function applyFont(font: Font, restore: boolean) {
  document.documentElement.dataset.font = font
  try {
    if (restore) localStorage.removeItem(fontKey)
    else localStorage.setItem(fontKey, font)
  } catch {}
}
