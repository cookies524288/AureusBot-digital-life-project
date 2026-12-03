export type PluginPermission = 'console.read'

export interface PluginManifest {
  readonly id: string
  readonly name: string
  readonly version: string
  readonly apiVersion: string
  readonly compatibility: { readonly aureus: string }
  readonly ui: {
    readonly entry: string
    readonly host: 'react' | 'iframe'
    readonly permissions: readonly PluginPermission[]
  }
  readonly backend?: unknown
}

export interface LocalPluginPackage {
  readonly manifest: PluginManifest
  readonly source: 'builtin' | 'user'
  readonly packageSha256: string
  readonly trusted: boolean
  readonly packageChanged: boolean
  readonly enabled: boolean
  readonly compatible: boolean
}

export function resolvePluginEntry(pluginId: string, entry: string): string {
  if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(pluginId)) throw new Error('插件 ID 格式无效。')
  if (typeof entry !== 'string' || !entry) throw new Error('插件入口路径无效。')
  if (entry.includes('\\') || entry.includes('?') || entry.includes('#') || entry.includes(':')) {
    throw new Error('插件入口必须是本地相对路径。')
  }
  const parts = entry.split('/')
  if (parts[0] === '.') parts.shift()
  if (!parts.length || parts.some(part => !/^[A-Za-z0-9._-]+$/.test(part) || part === '.' || part === '..' || part.endsWith('.'))) {
    throw new Error('插件入口路径无效。')
  }
  return `/plugins/${pluginId}/${parts.map(encodeURIComponent).join('/')}`
}

export function validatePluginManifest(manifest: unknown): asserts manifest is PluginManifest {
  if (!isRecord(manifest)) throw new Error('插件 manifest 格式无效。')
  if (typeof manifest.id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(manifest.id)) {
    throw new Error('插件 ID 格式无效。')
  }
  if (typeof manifest.name !== 'string' || !manifest.name.trim()
    || typeof manifest.version !== 'string' || !manifest.version.trim()
    || !isRecord(manifest.compatibility)
    || typeof manifest.compatibility.aureus !== 'string' || !manifest.compatibility.aureus.trim()) {
    throw new Error('插件 manifest 缺少名称、版本或兼容范围。')
  }
  if (manifest.apiVersion !== '1') throw new Error(`不支持插件 API 版本：${manifest.apiVersion}`)
  const ui = manifest.ui
  if (!isRecord(ui) || (ui.host !== 'react' && ui.host !== 'iframe')) {
    throw new Error('插件宿主声明无效。')
  }
  if (!Array.isArray(ui.permissions) || !ui.permissions.every(permission => permission === 'console.read')) {
    throw new Error('插件声明了未知权限。')
  }
  if (typeof ui.entry !== 'string' || !/\.(?:mjs|js)$/i.test(ui.entry)) {
    throw new Error('插件入口必须是包内的 .js 或 .mjs 相对路径。')
  }
  resolvePluginEntry(manifest.id, ui.entry)
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
