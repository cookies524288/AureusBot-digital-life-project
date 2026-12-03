import { apiData, jsonPost } from '../lib/api'
import { isRecord } from './plugin-manifest'

export const marketplaceKey = ['plugins', 'marketplace'] as const

export interface MarketplacePermissionPreview {
  readonly ui: readonly string[]
  readonly backend: readonly string[]
}

export interface MarketplaceVersion {
  readonly version: string
  readonly compatibility: { readonly aureus: string }
  readonly permissions: MarketplacePermissionPreview
  readonly packageSha256: string
  readonly downloadUrl: string
  readonly size: number | null
  readonly compatible: boolean
}

export interface InstalledMarketplacePlugin {
  readonly source: 'builtin' | 'user'
  readonly manifestVersion: string
  readonly packageSha256: string
  readonly enabled: boolean
  readonly trusted: boolean
  readonly packageChanged: boolean
  readonly compatible: boolean
  readonly error: string | null
}

export interface MarketplacePlugin {
  readonly id: string
  readonly name: string
  readonly summary: string
  readonly source: 'official'
  readonly versions: readonly MarketplaceVersion[]
  readonly latestVersion: string | null
  readonly latestPackageSha256: string | null
  readonly installed: InstalledMarketplacePlugin | null
  readonly updateAvailable: boolean
}

export interface MarketplaceListResponse {
  readonly plugins: readonly MarketplacePlugin[]
}

export async function fetchMarketplace(signal?: AbortSignal): Promise<MarketplaceListResponse> {
  return parseMarketplaceResponse(await apiData<unknown>('/api/marketplace', { signal }))
}

export function installMarketplacePlugin(
  plugin: MarketplacePlugin,
  version: MarketplaceVersion,
): Promise<unknown> {
  return apiData(`/api/marketplace/${encodeURIComponent(plugin.id)}/install`, jsonPost({
    version: version.version,
    package_sha256: version.packageSha256,
  }))
}

export function uninstallMarketplacePlugin(
  pluginId: string,
  packageSha256: string,
): Promise<unknown> {
  return apiData(`/api/marketplace/${encodeURIComponent(pluginId)}/uninstall`, jsonPost({
    package_sha256: packageSha256,
  }))
}

export function parseMarketplaceResponse(payload: unknown): MarketplaceListResponse {
  if (!isRecord(payload) || !Array.isArray(payload.plugins)) {
    throw new Error('插件市场响应格式无效。')
  }
  return { plugins: payload.plugins.map(parseMarketplacePlugin) }
}

function parseMarketplacePlugin(value: unknown): MarketplacePlugin {
  if (!isRecord(value)
    || typeof value.id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(value.id)
    || typeof value.name !== 'string' || !value.name.trim()
    || typeof value.summary !== 'string'
    || value.source !== 'official'
    || !Array.isArray(value.versions) || value.versions.length === 0
    || (value.latest_version !== null && typeof value.latest_version !== 'string')
    || (value.latest_package_sha256 !== null && !isDigest(value.latest_package_sha256))
    || (value.installed !== null && !isRecord(value.installed))
    || typeof value.update_available !== 'boolean') {
    throw new Error('插件市场条目格式无效。')
  }
  return {
    id: value.id,
    name: value.name,
    summary: value.summary,
    source: 'official',
    versions: value.versions.map(parseMarketplaceVersion),
    latestVersion: value.latest_version,
    latestPackageSha256: value.latest_package_sha256,
    installed: value.installed === null ? null : parseInstalledPlugin(value.installed),
    updateAvailable: value.update_available,
  }
}

function parseMarketplaceVersion(value: unknown): MarketplaceVersion {
  if (!isRecord(value)
    || typeof value.version !== 'string' || !value.version.trim()
    || !isRecord(value.compatibility) || typeof value.compatibility.aureus !== 'string'
    || !value.compatibility.aureus.trim()
    || !isRecord(value.permissions)
    || !isStringArray(value.permissions.ui)
    || !isStringArray(value.permissions.backend)
    || !isDigest(value.package_sha256)
    || typeof value.download_url !== 'string' || !value.download_url
    || (value.size !== null && (typeof value.size !== 'number' || value.size < 0))
    || typeof value.compatible !== 'boolean') {
    throw new Error('插件市场版本格式无效。')
  }
  return {
    version: value.version,
    compatibility: { aureus: value.compatibility.aureus },
    permissions: { ui: [...value.permissions.ui], backend: [...value.permissions.backend] },
    packageSha256: value.package_sha256,
    downloadUrl: value.download_url,
    size: value.size,
    compatible: value.compatible,
  }
}

function parseInstalledPlugin(value: Record<string, unknown>): InstalledMarketplacePlugin {
  if ((value.source !== 'builtin' && value.source !== 'user')
    || typeof value.manifest_version !== 'string'
    || typeof value.package_sha256 !== 'string'
    || (value.package_sha256 !== '' && !isDigest(value.package_sha256))
    || typeof value.enabled !== 'boolean'
    || typeof value.trusted !== 'boolean'
    || typeof value.package_changed !== 'boolean'
    || typeof value.compatible !== 'boolean'
    || (value.error !== null && typeof value.error !== 'string')) {
    throw new Error('插件安装状态格式无效。')
  }
  return {
    source: value.source,
    manifestVersion: value.manifest_version,
    packageSha256: value.package_sha256,
    enabled: value.enabled,
    trusted: value.trusted,
    packageChanged: value.package_changed,
    compatible: value.compatible,
    error: value.error,
  }
}

function isDigest(value: unknown): value is string {
  return typeof value === 'string' && /^[0-9a-f]{64}$/.test(value)
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string')
}
