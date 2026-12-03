import { apiData, jsonPost } from '../lib/api'
import { isRecord, validatePluginManifest, type LocalPluginPackage } from './plugin-manifest'

export const pluginListKey = ['plugins', 'list'] as const

export interface PluginListError {
  readonly id: string
  readonly reason: string
}

export interface PluginListResponse {
  readonly plugins: readonly LocalPluginPackage[]
  readonly errors: readonly PluginListError[]
}

export async function fetchPluginList(signal?: AbortSignal): Promise<PluginListResponse> {
  return parsePluginListResponse(await apiData<unknown>('/api/plugins', { signal }))
}

export function confirmPlugin(plugin: LocalPluginPackage): Promise<unknown> {
  return apiData(`/api/plugins/${plugin.manifest.id}/confirm`, jsonPost({
    manifest_version: plugin.manifest.version,
    package_sha256: plugin.packageSha256,
  }))
}

export function setPluginEnabled(plugin: LocalPluginPackage, enabled: boolean, expectedPackageSha256?: string): Promise<unknown> {
  return apiData(`/api/plugins/${plugin.manifest.id}/enabled`, jsonPost({ enabled, expected_package_sha256: expectedPackageSha256 }))
}

export async function activatePluginSnapshot(plugin: LocalPluginPackage): Promise<string> {
  const { id, version, ui } = plugin.manifest
  const response = await apiData<unknown>(`/api/plugins/${id}/activate`, jsonPost({
    manifest_version: version,
    package_sha256: plugin.packageSha256,
    source: plugin.source,
  }))
  const expected = `/plugins/${id}/${plugin.packageSha256}/${ui.entry.replace(/^\.\//, '')}`
  if (!isRecord(response) || response.entry_url !== expected) throw new Error('插件执行地址与核验快照不一致。')
  return expected
}

export function parsePluginListResponse(payload: unknown): PluginListResponse {
  if (!isRecord(payload) || !Array.isArray(payload.plugins) || !Array.isArray(payload.errors)) {
    throw new Error('插件清单响应格式无效。')
  }

  const plugins: LocalPluginPackage[] = []
  const errors: PluginListError[] = payload.errors.map(parsePluginError)
  for (const value of payload.plugins) {
    try {
      plugins.push(parsePluginEntry(value))
    } catch (error) {
      errors.push({ id: entryId(value), reason: toError(error).message })
    }
  }
  return { plugins, errors }
}

function parsePluginEntry(value: unknown): LocalPluginPackage {
  if (!isRecord(value)
    || (value.source !== 'builtin' && value.source !== 'user')
    || typeof value.compatible !== 'boolean'
    || typeof value.trusted !== 'boolean'
    || typeof value.enabled !== 'boolean'
    || typeof value.package_changed !== 'boolean') {
    throw new Error('插件状态字段无效。')
  }

  const manifest = value.manifest
  validatePluginManifest(manifest)
  if (value.manifest_version !== manifest.version
    || typeof value.package_sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(value.package_sha256)) {
    throw new Error('插件确认版本或包摘要无效。')
  }
  return {
    manifest,
    source: value.source,
    packageSha256: value.package_sha256,
    compatible: value.compatible,
    trusted: value.trusted,
    enabled: value.enabled,
    packageChanged: value.package_changed,
  }
}

function parsePluginError(value: unknown): PluginListError {
  if (!isRecord(value) || typeof value.id !== 'string' || typeof value.reason !== 'string') {
    throw new Error('插件错误项格式无效。')
  }
  return { id: value.id, reason: value.reason }
}

function entryId(value: unknown): string {
  return isRecord(value) && isRecord(value.manifest) && typeof value.manifest.id === 'string'
    ? value.manifest.id
    : 'unknown'
}

function toError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error))
}
