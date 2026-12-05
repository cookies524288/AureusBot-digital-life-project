const shellPaths = {
  close: 'M3 2h1v1h1v1h1v1h1v1h2V5h1V4h1V3h1V2h2v2h-1v1h-1v1h-1v1h-1v2h1v1h1v1h1v1h1v2h-2v-1h-1v-1h-1v-1H9v-1H7v1H6v1H5v1H4v1H2v-2h1v-1h1v-1h1V9h1V7H5V6H4V5H3V4H2V2z',
  plus: 'M7 2h2v5h5v2H9v5H7V9H2V7h5z',
  zap: 'M9 1h3v2h-1v2h-1v2h4v2h-2v2h-2v2H8v2H5v-2h1v-2h1V9H2V7h2V5h2V3h3z',
  callDetail: 'M1 2h14v12H1zm2 2v8h10V4zm1 1h2v1h1v1H6v1H4V7h1V6H4zm4 4h4v1H8z',
  power: 'M7 1h2v7H7zM4 3h2v2H4v2H3v4h1v2h2v1h4v-1h2v-2h1V7h-1V5h-2V3h2v1h2v2h1v6h-1v2h-2v1H4v-1H2v-2H1V6h1V4h2z',
  refresh: 'M5 2h6v1h2V1h2v6H9V5h2V4H5v1H4v1H3v2H1V5h1V4h1V3h2zM1 9h6v2H5v1h6v-1h1v-1h1V8h2v3h-1v1h-1v1h-2v1H5v-1H3v2H1z',
  terminal: 'M2 3h2v1h1v1h1v1h1v1h1v2H7v1H6v1H5v1H4v1H2v-2h1v-1h1V9h1V7H4V6H3V5H2zm7 8h5v2H9z',
  home: 'M7 1h2v1h1v1h1v1h1v1h1v1h1v1h1v2h-2v5h-3v-4H6v4H3V9H1V7h1V6h1V5h1V4h1V3h1V2h1z',
  chat: 'M3 2h10v1h1v8h-1v1H8v1H7v1H6v1H4v-3H3v-1H2V3h1zm1 2v6h2v2h1v-1h1v-1h4V4zm1 1h6v1H5zm0 2h4v1H5z',
  pulse: 'M1 8h3V6h1V4h1V2h2v3h1v3h1v3h1V9h1V7h3v2h-2v2h-1v3h-2v-2H9v-3H8V6H7V5H6v3H5v2H1z',
  timeline: 'M2 1h3v3H4v2h1v4H4v2h1v3H2v-3h1v-2H2V6h1V4H2zm5 1h7v1H7zm0 5h5v2H7zm0 6h7v1H7z',
  inbox: 'M3 1h10v1h1v6h-2V5h-1v1h-2v1H7V6H5V5H4v3H2V2h1zm1 2v1h2v1h4V4h2V3zM1 8h5v2h4V8h5v6h-1v1H2v-1H1zm2 2v3h10v-3h-1v2H4v-2z',
  people: 'M2 2h4v4H2zm7 1h4v4H9zM1 8h6v6H1zm7 1h6v5H8z',
  learning: 'M1 2h5v1h2v1h1V3h2V2h4v11h-4v1H9v1H7v-1H5v-1H1zm2 2v7h3v1h1V6H6V5H4V4zm10 0h-1v1h-2v1H9v6h1v-1h3z',
  memory: 'M3 1h10v1h1v12h-1v1H3v-1H2V2h1zm1 2v4h8V3zm0 6v4h8V9zm2-5h4v2H6zm0 6h4v2H6z',
  prompt: 'M3 1h7v1h1v1h1v1h1v1h1v9h-1v1H3v-1H2V2h1zm1 2v10h8V6H9V3zm7 0v1h1v1h-1zM5 6h2v1h1v1h1v1H8v1H7v1H5V9h1V8H5zm4 4h2v1H9z',
  persona: 'M6 1h4v1h1v1h1v4h-1v1h-1v1H6V8H5V7H4V3h1V2h1zm0 3v2h1v1h2V6h1V4H9V3H7v1zm-1 6h6v1h2v2h1v2H2v-2h1v-2h2zm1 2v1H4v1h8v-1h-2v-1z',
  model: 'M7 1h2v1h2v1h2v1h1v8h-1v1h-2v1H9v1H7v-1H5v-1H3v-1H2V4h1V3h2V2h2zm0 2v1H5v1h2v1h2V5h2V4H9V3zM4 7v4h1v1h2V8H5V7zm7 0v1H9v4h2v-1h1V7z',
  organ: 'M1 1h4v1h1v4h1v1h2V6h1V2h1V1h4v1h1v4h-4v1h-1v1h-1v3h1v4H5v-4h2V9H6V8H5V7H4V6H0V2h1zm1 2v1h2V3zm10 0v1h2V3zM7 12v1h2v-1z',
  sliders: 'M8 2h4v1h1v1h2v2h-2v1h-1v1H8V7H7V6H1V4h6V3h1zm1 2v2h2V4zM4 9h4v1h1v1h6v2H9v1H8v1H4v-1H3v-1H1v-2h2v-1h1zm1 2v2h2v-2z',
  key: 'M9 1h4v1h1v1h1v5h-1v1H9v1H8v2H6v2H4v1H1v-4h1v-1h1V9h1V8h1V7h1V4h1V2h2zm1 2v1H8v3h1v1h3V7h1V4h-1V3zm0 1h2v2h-2z',
  theme: 'M5 1h6v1h2v1h1v2h1v6h-1v2h-1v1h-2v1H5v-1H3v-1H2v-2H1V5h1V3h1V2h2zm0 2v1H4v1H3v6h1v1h1v1h3V3z',
  logout: 'M2 1h6v2H3v10h5v2H2v-1H1V2h1zm8 3h2v1h1v1h1v1h1v2h-1v1h-1v1h-1v1h-2v-2h1V9H6V7h5V6h-1z',
  more: 'M1 7h3v3H1zm5 0h3v3H6zm5 0h3v3h-3z',
  plugin: 'M6 1h4v2h1v1h2v3h-2v1h1v2h-2v2H8v2H6v-2H4v-2H2V8h2V7H2V4h2V3h2zm0 4H4v3h2v2h4V8h2V5h-2V3H6z',
  password: 'M5 2h6v1h1v3h2v8H2V6h2V3h1zm1 2v2h4V4zm-2 4v4h8V8zm3 1h2v2H7z',
  arrowRight: 'M2 7h7V5h2v2h2v2h-2v2H9V9H2z',
} as const

const actionPaths = {
  search: 'M4 2h5v1h2v2h1v4h-1v2h1v1h1v1h1v2h-2v-1h-1v-1h-1v-2H9v1H4v-1H2V9H1V5h1V3h2zm0 2v1H3v4h1v1h5V9h1V5H9V4z',
  upload: 'M7 1h2v1h1v1h1v1h1v2h-2V5H9v6H7V5H6v1H4V4h1V3h1V2h1zM2 10h2v3h8v-3h2v5H2z',
  download: 'M7 1h2v6h1V6h2v2h-1v1h-1v1H9v1H7v-1H6V9H5V8H4V6h2v1h1zM2 10h2v3h8v-3h2v5H2z',
  check: 'M13 3h2v2h-1v1h-1v1h-1v1h-1v1h-1v1H9v1H8v1H6v-1H5v-1H4V9H3V8H2V6h2v1h1v1h1v1h2V8h1V7h1V6h1V5h1V4h1z',
  warning: 'M7 1h2v2h1v2h1v2h1v2h1v2h1v3H2v-3h1V9h1V7h1V5h1V3h1zm0 4v5h2V5zm0 6v2h2v-2z',
  error: 'M5 1h6v1h2v1h1v2h1v6h-1v2h-1v1h-2v1H5v-1H3v-1H2v-2H1V5h1V3h1V2h2zm0 4v2h1v2H5v2h2v-1h2v1h2V9h-1V7h1V5H9v1H7V5z',
  info: 'M5 1h6v1h2v1h1v2h1v6h-1v2h-1v1h-2v1H5v-1H3v-1H2v-2H1V5h1V3h1V2h2zm2 3v2h2V4zm0 3v5h2V7z',
  chevronDown: 'M2 5h2v1h1v1h1v1h1v1h2V8h1V7h1V6h1V5h2v2h-1v1h-1v1h-1v1h-1v1H9v1H7v-1H6v-1H5V9H4V8H3V7H2z',
  chevronRight: 'M5 2h2v1h1v1h1v1h1v1h1v1h1v2h-1v1h-1v1H9v1H8v1H7v1H5v-2h1v-1h1v-1h1V9h1V7H8V6H7V5H6V4H5z',
  trash: 'M5 1h6v2h4v2H1V3h4zm-2 5h2v7h6V6h2v8h-1v1H4v-1H3zm3 0h1v6H6zm3 0h1v6H9z',
  copy: 'M5 1h10v10h-2V3H5zM1 5h10v10H1zm2 2v6h6V7z',
  eye: 'M5 3h6v1h2v1h1v1h1v4h-1v1h-1v1h-2v1H5v-1H3v-1H2v-1H1V6h1V5h1V4h2zm0 2v1H3v4h2v1h6v-1h2V6h-2V5zm2 1h2v1h1v2H9v1H7V9H6V7h1z',
  edit: 'M11 1h2v1h1v1h1v2h-1v1h-1v1h-1v1h-1v1h-1v1H9v1H8v1H7v1H5v1H2v-3h1V9h1V8h1V7h1V6h1V5h1V4h1V3h1V2h1zm-1 4v1h1v1h1V5h-1V4h-1zM4 11v1h2v-2H5v1z',
  filter: 'M1 2h14v3h-1v1h-1v1h-1v1h-1v1h-1v5H6V9H5V8H4V7H3V6H2V5H1zm2 2v1h1v1h1v1h1v1h2v4h1V8h1V7h1V6h1V5h1V4z',
  sparkle: 'M7 1h2v3h1v2h2v1h3v2h-3v1h-2v2H9v3H7v-3H6v-2H4V9H1V7h3V6h2V4h1z',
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
