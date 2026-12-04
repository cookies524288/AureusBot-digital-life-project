import { apiData, apiFile, jsonPost } from '../../lib/api'

export const archivePath = '/api/resources/memory/transfer'
const bundlePath = '/api/resources/memory/bundles'

export const archiveMediaType = 'application/x-ndjson'
export const bundleMediaType = 'application/zip'
export const transferPageSize = 24

export const transferCategoryLabels: Record<string, string> = {
  messages: '消息', paragraphs: '段落', relations: '关系', fact_claims: '事实',
  episodes: '情景记忆', other: '其他文字记忆',
}

export const bundleLabels: Record<string, string> = {
  paragraphs: '段落', entities: '实体', relations: '关系', episodes: '情景',
  paragraph_entities: '段落与实体关联', paragraph_relations: '段落与关系关联',
  episode_paragraphs: '情景与段落关联', fact_claims: '事实', fact_evidence: '事实证据',
  fact_transitions: '事实状态转换', external_memory_refs: '外部引用', person_profile_snapshots: '人物画像',
  person_profile_overrides: '画像正文覆盖', person_profile_alias_overrides: '画像别名覆盖', image_assets: '图片资产',
  image_occurrences: '图片出现', image_observations: '图片观察', image_memory_links: '图片链接',
}

export type ArchivePreview = { total: number; counts: Record<string, number> }
export interface BundleSource { source_id: string; instance: string }
export interface BundleInstallPreview {
  name: string; content_level: 'knowledge' | 'full'; status: 'new' | 'installed' | 'uninstalled'
  counts: Record<string, number>; components: { status: string; name: string; reason?: string }[]
  restore_blocked: string | null
}
export interface BundleExportPreview {
  can_export: boolean; preview_digest: string; counts: Record<string, number>
  excluded: Record<string, number>; limitations: string[]
}
export interface BundleInstallation {
  installation_id: string; name: string; content_level: 'knowledge' | 'full'; installed: boolean
}

export function previewArchive(file: File, signal: AbortSignal) {
  return apiData<ArchivePreview>(`${archivePath}/preview`, {
    method: 'POST', body: file, headers: { 'Content-Type': archiveMediaType }, signal,
  })
}

export function importArchive(file: File, signal: AbortSignal) {
  return apiData<{ added: number; skipped: number }>(archivePath, {
    method: 'POST', body: file, headers: { 'Content-Type': archiveMediaType }, signal,
  })
}

export function memeImportFormat(file: File) {
  const name = file.name.toLowerCase()
  if (name.endsWith('.json')) return 'json'
  if (name.endsWith('.csv')) return 'csv'
  throw new TypeError('请选择 .json 或 .csv 格式的梗库文件。')
}

export function importMemeWiki(file: File, signal: AbortSignal) {
  const format = memeImportFormat(file)
  return apiData<{ imported: number }>(`/api/memes/import?format=${format}`, {
    method: 'POST', body: file,
    headers: { 'Content-Type': format === 'json' ? 'application/json' : 'text/csv' }, signal,
  })
}

export function listBundleSources(signal: AbortSignal) {
  return apiData<{ items: BundleSource[] }>(`${bundlePath}/sources`, { signal })
}

export function previewBundle(file: File, signal: AbortSignal) {
  return apiData<BundleInstallPreview>(`${bundlePath}/preview`, {
    method: 'POST', body: file, headers: { 'Content-Type': bundleMediaType }, signal,
  })
}

export function importBundle(file: File, mode: 'merge' | 'restore', signal: AbortSignal) {
  return apiData<{ added: number; already_installed: boolean }>(`${bundlePath}?mode=${mode}`, {
    method: 'POST', body: file, headers: { 'Content-Type': bundleMediaType }, signal,
  })
}

export interface BundleExportSelection {
  source_ids: string[]; content_level: 'knowledge' | 'full'; include_images: boolean
}

export function previewBundleExport(selection: BundleExportSelection, signal: AbortSignal) {
  return apiData<BundleExportPreview>(`${bundlePath}/export-preview`, {
    ...jsonPost(selection), signal,
  })
}

export function exportBundle(selection: BundleExportSelection, digest: string, signal: AbortSignal) {
  return apiFile(`${bundlePath}/export`, { ...jsonPost({ ...selection, preview_digest: digest }), signal })
}

export function listBundleInstallations(offset: number, signal: AbortSignal) {
  return apiData<{ items: BundleInstallation[]; next_offset: number | null }>(
    `${bundlePath}?${new URLSearchParams({ offset: String(offset), limit: String(transferPageSize) })}`, { signal },
  )
}

export function bundleDownloadPath(id: string) {
  return `${bundlePath}/${encodeURIComponent(id)}/download`
}

export function setBundleInstalled(id: string, action: 'uninstall' | 'restore', signal: AbortSignal) {
  return apiData<{ installed: boolean }>(`${bundlePath}/${encodeURIComponent(id)}/${action}`, {
    method: 'POST', signal,
  })
}

export function labelsForCounts(counts: Record<string, number>, labels: Record<string, string> = bundleLabels) {
  return Object.entries(counts).filter(([, count]) => count > 0)
    .map(([kind, count]) => `${labels[kind] ?? kind} ${count} 条`)
}
