import { apiData, jsonPost } from '../../lib/api'
import { queryKeys } from '../../lib/query'

const root = '/api/resources/profiles'
const maintenance = `${root}/maintenance`
export const profileQueryKey = queryKeys.profiles
export const profilePageSize = 12

type Json = null | boolean | number | string | Json[] | { [key: string]: Json }

export interface ProfileRecord {
  instance: string
  kind: string
  source_key: string
  account?: [string, string] | null
  name?: string | null
  nickname?: string | null
  group_cardname?: Json
  summary?: string | null
  impression?: string | null
  profile_version?: number | null
  occurred_at?: Json
  expires_at?: Json
  aliases?: string[] | null
  relationship_state?: Json
  memory_points?: Json
  evidence?: Json
  original?: Record<string, Json> | null
}

export type ProfileEntry =
  | { entry_type: 'person'; person_id: number; name: string | null; first_seen: string | null; accounts?: [string, string][] }
  | { entry_type: 'profile'; id: number; person_id: number | null; name: string | null; pending_reason: string | null;
      can_edit_aliases: boolean; record: ProfileRecord }

export interface ProfileSelection { search: string; includeVersions: boolean; page: number }
interface ProfilePage { enabled: boolean; items: ProfileEntry[]; total: number; next_offset: number | null }

interface AliasDetails { original_aliases: string[]; local_aliases: string[] | null; effective_aliases: string[] }
export interface ProfileEdit { summary: string | null; aliases: string[] | null; evidence: number[] | null }
type Effective = { summary: string | null; aliases: string[]; evidence: number[] }
export interface MaintenanceDetails {
  choices: Json[]
  effective: Effective
  edit: ProfileEdit
  history: { id: string; applied_at: string; undone_at: string | null; can_undo: boolean }[]
}
export interface ProfilePreview { plan_id: string; choices: Json[]; before: Effective; after: Effective }

export function browseProfiles({ search, includeVersions, page }: ProfileSelection, signal: AbortSignal) {
  const params = new URLSearchParams({ q: search.trim(), offset: String(page * profilePageSize), limit: String(profilePageSize) })
  if (includeVersions) params.set('include_versions', 'true')
  return apiData<ProfilePage>(`${root}?${params}`, { signal })
}

function profileSource(record: ProfileRecord) {
  return JSON.stringify([record.instance, record.kind, record.source_key])
}

export function readMaintenance(record: ProfileRecord, signal: AbortSignal) {
  return apiData<MaintenanceDetails>(`${maintenance}?${new URLSearchParams({ source: profileSource(record) })}`, { signal })
}

export function previewMaintenance(record: ProfileRecord, edit: ProfileEdit, signal: AbortSignal) {
  return apiData<ProfilePreview>(`${maintenance}/preview`, { ...jsonPost({ source: profileSource(record), edit }), signal })
}

export function changeMaintenance(plan: string, operation: 'apply' | 'undo', signal: AbortSignal) {
  return apiData<{ ok: boolean }>(`${maintenance}/${encodeURIComponent(plan)}/${operation}`, { method: 'POST', signal })
}

export function readAliases(id: number, signal: AbortSignal) {
  return apiData<AliasDetails>(`${root}/${id}/aliases`, { signal })
}

export function writeAliases(id: number, aliases: string[] | null, signal: AbortSignal) {
  return apiData<AliasDetails>(`${root}/${id}/aliases`, { ...jsonPost({ aliases }), method: 'PATCH', signal })
}

export function draftProfileEdit(details: MaintenanceDetails, summary: string, aliases: string, evidence: number[]): ProfileEdit {
  const { effective, edit, choices } = details
  const text = summary.trim() || null
  const names = aliases.split('\n').map(name => name.trim()).filter(Boolean)
  const equal = (left: unknown[], right: unknown[]) => left.length === right.length && left.every((value, index) => value === right[index])
  return {
    summary: text === effective.summary ? edit.summary : text,
    aliases: equal(names, effective.aliases) ? edit.aliases : names.length ? names : null,
    evidence: equal(evidence, effective.evidence) ? edit.evidence : evidence.length === choices.length ? null : evidence,
  }
}

export function profileTitle(item: ProfileEntry) {
  return item.entry_type === 'person' ? item.name || item.accounts?.map(([platform, id]) => `${platform.toUpperCase()} ${id}`).join('、') || `人物 #${item.person_id}`
    : item.name || item.record.name || item.record.nickname || '待关联人物'
}

export function readableProfile(value: unknown): string {
  if (value == null || value === '') return '暂无'
  if (Array.isArray(value)) return value.length ? value.map(readableProfile).join('\n') : '暂无'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

export function profileTime(value: unknown) {
  if (typeof value !== 'number' && typeof value !== 'string') return '暂无'
  const date = new Date(typeof value === 'number' ? value * 1_000 : value)
  return Number.isNaN(date.getTime()) ? '暂无' : date.toLocaleString('zh-CN')
}
