export type PluginPermission = 'console.read'

export interface PluginManifest {
  readonly id: string
  readonly name: string
  readonly category?: string
  readonly summary?: string
  readonly author?: string
  readonly license?: string
  readonly repository?: string
  readonly version: string
  readonly apiVersion: string
  readonly compatibility: { readonly aureus: string }
  readonly ui: {
    readonly entry: string
    readonly host: 'declarative' | 'react' | 'iframe'
    readonly permissions: readonly PluginPermission[]
  }
}

export const backendStates = ['none', 'unknown', 'starting', 'running', 'stopping', 'stopped', 'restarting', 'failed'] as const

export interface LocalPluginPackage {
  readonly manifest: PluginManifest
  readonly source: 'builtin' | 'user'
  readonly packageSha256: string
  readonly trusted: boolean
  readonly packageChanged: boolean
  readonly enabled: boolean
  readonly compatible: boolean
  readonly uiCompatible: boolean
  readonly uiError: string | null
  readonly backendPermissions: readonly string[]
  readonly backendState?: typeof backendStates[number]
  readonly readme?: string | null
  readonly readmeError?: string | null
}

export function isGitHubRepository(value: unknown): value is string {
  return typeof value === 'string'
    && /^https:\/\/github\.com\/[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?\/(?!\.{1,2}$)[a-zA-Z0-9_.-]{1,100}$/.test(value)
}

export function canOpen(plugin: LocalPluginPackage) {
  return plugin.enabled && plugin.trusted && !plugin.packageChanged && plugin.compatible
    && plugin.uiCompatible && plugin.uiError === null && plugin.manifest.ui.host === 'declarative'
}

function validateEntry(entry: string, host: PluginManifest['ui']['host']) {
  const parts = entry.split('/')
  if (parts[0] === '.') parts.shift()
  if (!parts.length || parts.some(part => !/^[A-Za-z0-9._-]+$/.test(part) || part === '.' || part === '..' || part.endsWith('.'))) {
    throw new Error('插件入口路径无效。')
  }
  const file = parts.at(-1)!
  if (host === 'declarative' ? !/^.+\.json$/i.test(file) : !/\.(?:js|mjs)$/i.test(file)) {
    throw new Error('插件入口文件与宿主类型不匹配。')
  }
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
  for (const key of ['category', 'summary', 'author', 'license']) {
    const value = manifest[key]
    if (value !== undefined && (typeof value !== 'string' || !value.trim())) throw new Error('插件说明字段无效。')
  }
  if (manifest.repository !== undefined && !isGitHubRepository(manifest.repository)) {
    throw new Error('插件仓库地址无效。')
  }
  const ui = manifest.ui
  if (!isRecord(ui) || (ui.host !== 'declarative' && ui.host !== 'react' && ui.host !== 'iframe')) {
    throw new Error('插件宿主声明无效。')
  }
  if (!Array.isArray(ui.permissions) || !ui.permissions.every(permission => permission === 'console.read')) {
    throw new Error('插件声明了未知权限。')
  }
  if (typeof ui.entry !== 'string') throw new Error('插件入口路径无效。')
  validateEntry(ui.entry, ui.host)
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
