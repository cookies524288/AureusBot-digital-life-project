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
  if (!parts.length || parts.some(part => !/^[A-Za-z0-9._-]+$/.test(part) || part === '.' || part === '..')) {
    throw new Error('插件入口路径无效。')
  }
  return `/plugins/${pluginId}/${parts.map(encodeURIComponent).join('/')}`
}

export function validatePluginManifest(manifest: unknown): asserts manifest is PluginManifest {
  if (typeof manifest !== 'object' || manifest === null || Array.isArray(manifest)) {
    throw new Error('插件 manifest 格式无效。')
  }
  const candidate = manifest as Record<string, unknown>
  if (typeof candidate.id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(candidate.id)) {
    throw new Error('插件 ID 格式无效。')
  }
  const compatibility = candidate.compatibility
  if (typeof candidate.name !== 'string' || !candidate.name.trim()
    || typeof candidate.version !== 'string' || !candidate.version.trim()
    || typeof compatibility !== 'object' || compatibility === null || Array.isArray(compatibility)
    || typeof (compatibility as Record<string, unknown>).aureus !== 'string'
    || !(compatibility as Record<string, string>).aureus.trim()) {
    throw new Error('插件 manifest 缺少名称、版本或兼容范围。')
  }
  if (candidate.apiVersion !== '1') throw new Error(`不支持插件 API 版本：${candidate.apiVersion}`)
  const ui = candidate.ui
  if (typeof ui !== 'object' || ui === null || Array.isArray(ui)) throw new Error('插件宿主声明无效。')
  const pluginUI = ui as Record<string, unknown>
  if (pluginUI.host !== 'react' && pluginUI.host !== 'iframe') throw new Error('插件宿主声明无效。')
  if (!Array.isArray(pluginUI.permissions)
    || !pluginUI.permissions.every(permission => permission === 'console.read')) {
    throw new Error('插件声明了未知权限。')
  }
  resolvePluginEntry(candidate.id, typeof pluginUI.entry === 'string' ? pluginUI.entry : '')
}
