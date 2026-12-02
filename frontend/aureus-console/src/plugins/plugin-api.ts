import type { LocalPluginPackage } from './loader'
import { validatePluginManifest } from './loader'
import type { PluginManifest } from './plugin-types'
import { apiData } from '../lib/api'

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
    || typeof value.compatible !== 'boolean'
    || typeof value.trusted !== 'boolean'
    || typeof value.enabled !== 'boolean'
    || typeof value.package_changed !== 'boolean') {
    throw new Error('插件状态字段无效。')
  }

  const manifest = value.manifest as PluginManifest
  validatePluginManifest(manifest)
  return {
    manifest,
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

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function toError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error))
}
