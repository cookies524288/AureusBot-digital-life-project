// 42 个 16×16 单色像素图标：2px 主描边、四周留 1px 安全区，只用 M/h/v/z 落在整数像素网格上。
const shellPaths = {
  close: 'M2 2h2v1h1v1h1v1h1v1h2v-1h1v-1h1v-1h1v-1h2v1h-1v1h-1v1h-1v1h-1v1h-1v2h1v1h1v1h1v1h1v1h1v1h-2v-1h-1v-1h-1v-1h-1v-1h-2v1h-1v1h-1v1h-1v1h-2v-1h1v-1h1v-1h1v-1h1v-1h1v-2h-1v-1h-1v-1h-1v-1h-1v-1h-1z',
  plus: 'M7 2h2v5h5v2h-5v5h-2v-5h-5v-2h5z',
  zap: 'M9 1h4v1h-1v1h-1v1h-1v1h-1v1h-1v1h5v2h-1v1h-1v1h-1v1h-1v1h-2v1h-2v1h-2v-1h1v-1h1v-1h1v-1h1v-1h1v-1h-6v-2h2v-1h1v-1h1v-1h1v-1h1v-1h1z',
  callDetail: 'M3 2h10v1h1v10h-1v1h-10v-1h-1v-10h1zM5 4v1h-1v6h1v1h6v-1h1v-6h-1v-1zM5 5h2v2h-2zM11 5v2h-3v-2zM5 8h2v2h-2zM8 8h2v2h-2z',
  power: 'M7 1h2v7h-2zM3 3h2v1h-1v2h-1v4h1v1h1v1h1v1h4v-1h1v-1h1v-1h1v-4h-1v-2h-1v-1h2v1h1v2h1v5h-1v2h-1v1h-2v1h-6v-1h-2v-1h-1v-2h-1v-5h1v-2h1z',
  refresh: 'M11 1h2v2h1v2h-1v1h-2v-1h1v-1h-6v1h-1v1h-1v1h-1v3h1v1h1v1h1v1h4v-1h1v-1h1v-1h1v-3h2v4h-1v2h-1v1h-2v1h-6v-1h-2v-1h-1v-2h-1v-5h1v-2h1v-1h2v-1h6z',
  terminal: 'M2 3h2v1h1v1h1v1h1v1h1v1h-1v1h-1v1h-1v1h-1v1h-2v-1h1v-1h1v-1h1v-1h1v-1h-1v-1h-1v-1h-1v-1h-1zM8 11h6v2h-6z',
  home: 'M7 2h2v1h1v1h1v1h1v1h1v1h1v7h-2v-6h-8v6h-2v-7h1v-1h1v-1h1v-1h1v-1h1zM6 11h4v3h-4z',
  chat: 'M3 2h10v1h1v8h-1v1h-6v1h-1v1h-1v1h-1v-3h-1v-1h-1v-8h1zM4 4v6h1v1h6v-1h1v-6zM5 6h6v1h-6zM5 8h4v1h-4z',
  pulse: 'M6 3h2v2h1v2h1v3h1v-2h3v2h-1v2h-1v2h-2v-2h-1v-2h-1v-3h-2v1h-1v2h-4v-2h3v-1h1v-2h1z',
  timeline: 'M2 1h4v4h-1v1h1v4h-1v1h1v4h-4v-4h1v-1h-1v-4h1v-1h-1zM7 1h7v3h-7zM7 6h7v3h-7zM7 11h7v3h-7z',
  inbox: 'M3 2h10v1h1v11h-12v-11h1zM4 4v3h3v1h2v-1h3v-3zM4 9v4h8v-4h-2v1h-4v-1z',
  people: 'M3 2h2v1h1v2h-1v1h-2v-1h-1v-2h1zM10 3h2v1h1v2h-2v1h-2v-3h1zM2 7h4v1h1v3h-6v-3h1zM9 8h4v1h1v3h-6v-3h1z',
  learning: 'M1 3h3v1h2v1h4v-1h2v-1h3v10h-3v1h-2v1h-4v-1h-2v-1h-3zM4 5h-1v6h1v1h2v1h1v-2h-2v-5h-1zM13 5h-1v1h-1v5h-2v-5h-2v5h2v2h1v-1h2v-1h1z',
  memory: 'M3 2h10v1h1v10h-1v1h-10v-1h-1v-10h1zM4 4v8h8v-8zM5 5h6v2h-6zM5 9h6v2h-6z',
  prompt: 'M3 1h8v1h2v1h1v11h-1v1h-10v-1h-1v-12h1zM4 3v10h8v-9h-1v-1zM5 6h5v1h-5zM5 8h4v1h-4zM5 10h5v1h-5z',
  persona: 'M5 1h6v1h1v1h1v5h-1v1h-8v-1h-1v-5h1v-1h1zM6 3v1h-1v3h1v1h4v-1h1v-3h-1v-1zM4 10h8v1h2v1h1v2h-2v-1h-1v-1h-2v-1h-4v1h-2v1h-1v1h-2v-2h1v-1h2z',
  model: 'M5 1h2v2h2v-2h2v2h2v2h2v2h-2v2h2v2h-2v2h-2v2h-2v-2h-2v2h-2v-2h-2v-2h-2v-2h2v-2h-2v-2h2v-2h2zM6 5v2h-1v2h1v2h4v-2h1v-2h-1v-2zM7 7h2v2h-2z',
  organ: 'M1 2h4v4h-1v1h8v-1h-1v-4h4v4h-1v3h-5v1h1v4h-4v-4h1v-1h-5v-3h-1z',
  sliders: 'M9 3h4v1h2v2h-2v1h-4v-1h-8v-2h8zM3 9h4v1h8v2h-8v1h-4v-1h-2v-2h2z',
  key: 'M2 4h5v1h1v1h8v4h-2v-2h-2v2h-2v-2h-2v2h-1v1h-5v-1h-1v-5h1zM3 6v3h3v-3z',
  theme: 'M5 1h6v1h2v1h1v1h-1v1h1v5h-1v1h1v1h-1v1h-2v1h-6v-1h-2v-1h-1v-1h-1v-7h1v-1h1v-1h2zM6 3v1h-2v1h-1v5h1v1h2v1h2v-9z',
  logout: 'M1 2h6v2h-4v8h4v2h-6zM9 5h2v1h1v1h1v2h-1v1h-1v1h-2v-2h-5v-2h5z',
  more: 'M2 6h3v3h-3zM7 6h3v3h-3zM12 6h3v3h-3z',
  plugin: 'M4 1h2v2h4v-2h2v2h2v6h-1v1h-3v4h-4v-4h-3v-1h-1v-6h2zM4 5v3h8v-3z',
  password: 'M5 1h6v1h1v1h1v3h1v9h-12v-9h1v-3h1v-1h1zM5 3v3h6v-3zM4 8v5h2v-1h1v-3h2v3h1v1h2v-5z',
  arrowRight: 'M9 4h2v1h1v1h1v1h1v2h-1v1h-1v1h-1v1h-2v-1h1v-1h1v-1h-9v-2h9v-1h-1v-1h-1z',
} as const

const actionPaths = {
  search: 'M4 2h6v1h2v9h1v1h1v1h1v1h-2v-1h-1v-1h-1v-1h-9v-9h2zM5 4v1h-1v5h1v1h4v-1h1v-5h-1v-1z',
  upload: 'M7 1h2v1h1v1h1v1h1v1h1v1h-2v-1h-1v-1h-1v-1h-2v1h-1v1h-1v1h-2v-1h1v-1h1v-1h1v-1h1zM7 4h2v7h-2zM1 8h2v4h10v-4h2v6h-14z',
  download: 'M7 2h2v5h-2zM3 5h2v1h1v1h1v1h2v-1h1v-1h1v-1h2v1h-1v1h-1v1h-1v1h-1v1h-2v-1h-1v-1h-1v-1h-1v-1h-1zM1 10h2v1h10v-1h2v3h-14z',
  check: 'M12 5h2v1h-1v1h-1v1h-1v1h-1v1h-1v2h-1v1h-2v-1h-1v-1h-1v-1h-1v-1h-1v-1h2v1h1v1h1v1h1v-1h1v-1h1v-1h1v-1h1v-1h1z',
  warning: 'M7 1h2v1h1v2h1v2h1v2h1v1h-2v-1h-1v-2h-1v-2h-2v2h-1v2h-1v2h-1v2h3v-2h2v2h3v-2h1v-1h2v1h-1v2h1v2h-14v-2h1v-2h1v-2h1v-2h1v-2h1v-2h1zM7 6h2v3h-2z',
  error: 'M5 1h6v1h2v1h1v1h1v7h-1v1h-1v1h-2v1h-6v-1h-2v-1h-1v-1h-1v-7h1v-1h1v-1h2zM6 3v1h-2v1h-1v6h2v-1h1v-1h1v-2h-1v-1h-1v-1h2v1h2v-1h2v1h-1v1h-1v2h1v1h1v1h2v-6h-1v-1h-2v-1zM7 10v1h-1v1h4v-1h-1v-1z',
  info: 'M5 1h6v1h2v1h1v1h1v7h-1v1h-1v1h-2v1h-6v-1h-2v-1h-1v-1h-1v-7h1v-1h1v-1h2zM6 3v1h-2v1h-1v6h3v1h4v-1h3v-6h-1v-1h-2v-1zM7 4h2v2h-2zM7 7h2v4h-2z',
  chevronDown: 'M2 5h2v1h1v1h1v1h1v1h2v-1h1v-1h1v-1h1v-1h2v1h-1v1h-1v1h-1v1h-1v1h-1v1h-2v-1h-1v-1h-1v-1h-1v-1h-1v-1h-1z',
  chevronRight: 'M4 2h2v1h1v1h1v1h1v1h1v1h1v2h-1v1h-1v1h-1v1h-1v1h-1v1h-2v-1h1v-1h1v-1h1v-1h1v-1h1v-2h-1v-1h-1v-1h-1v-1h-1v-1h-1z',
  trash: 'M6 2h4v2h5v8h-1v1h-1v1h-10v-1h-1v-1h-1v-8h5zM3 6v6h2v-5h2v5h2v-5h2v5h2v-6z',
  copy: 'M2 2h9v2h-7v7h-2zM5 5h9v2h-1v5h1v2h-9zM7 7v5h4v-5z',
  eye: 'M6 3h4v1h2v1h2v1h1v4h-1v1h-2v1h-2v1h-4v-1h-2v-1h-2v-1h-1v-4h1v-1h2v-1h2zM6 5v1h-2v1h-1v2h1v1h2v-4h4v-1zM10 6v4h-4v1h4v-1h2v-1h1v-2h-1v-1z',
  edit: 'M12 1h3v1h-1v1h-1v1h-3v-1h1v-1h1v-1zM8 5h3v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v1h-1v-3h1v-1h1v-1h1v-1h1v-1h1v-1h1v-1h1v-1z',
  filter: 'M1 2h14v2h-1v1h-1v1h-1v1h-1v1h-1v1h-1v5h-2v-5h-1v-1h-1v-1h-1v-1h-1v-1h-1v-1h-1zM4 4v1h1v1h1v1h1v1h2v-1h1v-1h1v-1h1v-1z',
  sparkle: 'M7 1h2v2h1v2h1v1h1v1h3v2h-3v1h-1v1h-1v2h-1v2h-2v-2h-1v-2h-1v-1h-1v-1h-3v-2h3v-1h1v-1h1v-2h1z',
} as const

export type ShellIconName = keyof typeof shellPaths
export const ICON_PATHS = { ...shellPaths, ...actionPaths }
export type IconName = keyof typeof ICON_PATHS
export const ICON_NAMES = Object.keys(ICON_PATHS) as IconName[]

export interface IconOverride {
  src: string
  mode?: 'mask' | 'image'
}

type IconOverrides = Partial<Record<IconName, IconOverride>>
const listeners = new Set<() => void>()
let activeOverrides: IconOverrides = {}

/** 用一整份图标映射替换当前材质包的覆写。 */
export function setIconOverrides(overrides: IconOverrides): void {
  activeOverrides = {}
  for (const name of ICON_NAMES) {
    const override = overrides[name]
    if (override) activeOverrides[name] = { ...override }
  }
  for (const listener of listeners) listener()
}

export function getIconOverride(name: IconName): IconOverride | undefined {
  return activeOverrides[name]
}

export function subscribeIcons(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
