import { learningResourceKeys } from '../../../lib/query'
import { apiData, apiFile, jsonPost } from '../../../lib/api'
import type { LearningChat } from '../api'
import type { ImportReceipt } from '../overview/text-learning-data'

const base = '/api/webui/jargon'
export const jargonKey = learningResourceKeys.jargon
export const jargonStatuses = {
  total: '全部状态', confirmed_jargon: '已确认黑话', confirmed_not_jargon: '无黑话',
  manual_jargon: '手动黑话', pending: '待确认', global_count: '全局黑话', complete_count: '推断完成',
} as const
export const jargonSorts = { time: '最近活动（缺失时按创建时间）', time_asc: '最早活动（缺失时按创建时间）',
  created: '创建时间从新到旧', created_asc: '创建时间从旧到新' } as const
export type JargonStatus = keyof typeof jargonStatuses
export type JargonSort = keyof typeof jargonSorts
export interface JargonFilters {
  page: number
  pageSize: number
  search: string
  status: JargonStatus
  sort: JargonSort
  source: string
}
export interface Jargon {
  id: number
  entry_key: string
  content: string
  meaning: string | null
  chat_name: string | null
  chat_names: string[]
  session_id: string
  session_ids: string[]
  count: number
  is_global: boolean
  is_jargon: boolean
  jargon_status: 'confirmed' | 'non_jargon' | 'candidate' | null
  is_complete: boolean
  created_by: 'AI' | 'MANUAL'
  created_timestamp: number | null
  updated_timestamp: number | null
  is_enabled: boolean
}
export interface JargonChat extends LearningChat {
  session_id: string
  jargon_count?: number
}
interface JargonStats extends Partial<Record<JargonStatus, number>> {
  disabled_count: number
  chat_count: number
}
interface JargonEvidence {
  entry_key: string
  example: string
  evidence_ids: number[]
  source_refs: string[]
  package_source: string | null
}

export const jargonPageSizes = [10, 20, 50, 100] as const
export const jargonBatchLimit = 100

export function jargonFilters(params: URLSearchParams): JargonFilters {
  const page = Number(params.get('jargonPage'))
  const pageSize = jargonPageSizes.find(size => size === Number(params.get('jargonSize'))) ?? 20
  const status = Object.keys(jargonStatuses).find(key => key === params.get('jargonStatus')) as JargonStatus | undefined
  const sort = Object.keys(jargonSorts).find(key => key === params.get('jargonSort')) as JargonSort | undefined
  return { page: Number.isSafeInteger(page) && page >= 1 ? page : 1, pageSize,
    search: (params.get('jargonSearch') ?? '').slice(0, 200), status: status ?? 'total', sort: sort ?? 'time',
    source: params.get('jargonSource') ?? '' }
}

export function jargonListPath(filters: JargonFilters) {
  const params = new URLSearchParams({ page: String(filters.page), page_size: String(filters.pageSize), sort_by: filters.sort })
  if (filters.search) params.set('search', filters.search)
  if (filters.source) params.set('session_id', filters.source)
  if (filters.status === 'global_count') params.set('is_global', 'true')
  else if (filters.status === 'complete_count') params.set('is_complete', 'true')
  else if (filters.status !== 'total') params.set('jargon_status', filters.status)
  return `${base}/list?${params}`
}

export const readJargon = (id: number, signal?: AbortSignal) =>
  apiData<{ data: Jargon }>(`${base}/${id}`, { signal })
export const listJargons = (filters: JargonFilters, signal?: AbortSignal) =>
  apiData<{ data: Jargon[]; total: number }>(jargonListPath(filters), { signal })
export const readJargonChats = (signal?: AbortSignal) =>
  apiData<{ data: JargonChat[] }>(`${base}/chats?include_empty=true`, { signal })
export const readJargonStats = (signal?: AbortSignal) =>
  apiData<{ data: JargonStats }>(`${base}/stats/summary`, { signal })

export async function readJargonEvidence(item: Jargon, signal?: AbortSignal) {
  const params = new URLSearchParams({ kind: 'jargon', q: item.content.slice(0, 200), limit: '100' })
  // 资源列表没有按稳定键直读的接口，服务端搜索缩小范围后只认原件键。
  let offset = 0
  do {
    params.set('offset', String(offset))
    const result = await apiData<{ items: JargonEvidence[]; next_offset: number | null }>(`/api/resources/learning?${params}`, { signal })
    const entry = result.items.find(row => row.entry_key === item.entry_key)
    if (entry || result.next_offset === null) return entry ?? null
    offset = result.next_offset
  } while (true)
}

export type JargonDraft = { content: string; meaning: string; source: string }
export function saveJargon(draft: JargonDraft, id?: number) {
  const content = draft.content.trim()
  if (!content) throw new Error('请填写黑话。')
  const fields = { content, meaning: draft.meaning.trim() }
  return id === undefined ? apiData<{ data: Jargon }>(`${base}/`, jsonPost({
    ...fields, ...(draft.source ? { session_id: draft.source } : { is_global: true }),
  })) : patchJargon(id, fields)
}

export function patchJargon(id: number, fields: { content?: string; meaning?: string; is_enabled?: boolean; created_by?: 'AI' | 'MANUAL' }) {
  return apiData<{ data: Jargon }>(`${base}/${id}`, { ...jsonPost(fields), method: 'PATCH' })
}
export function removeJargons(ids: number[]) {
  return apiData<{ deleted_count: number }>(ids.length === 1 ? `${base}/${ids[0]}` : `${base}/batch/delete`,
    ids.length === 1 ? { method: 'DELETE' } : jsonPost({ ids }))
}
export function markJargons(ids: number[], isJargon: boolean) {
  return apiData<{ changed: number }>(`${base}/batch/set-jargon`, jsonPost({ ids, is_jargon: isJargon }))
}
export function exportJargons(ids: number[] | undefined, includeChatInfo: boolean) {
  return apiFile(`${base}/export`, jsonPost({ ids, include_chat_info: includeChatInfo }))
}
export function importJargons(records: object[], sources: string[], conflict: 'skip' | 'overwrite', global: boolean) {
  return apiData<ImportReceipt>(`${base}/import`, jsonPost({ jargons: records, target_session_ids: sources,
    conflict_strategy: conflict, ...(global ? { is_global: true } : {}) }))
}

function isJargonRecord(value: unknown): value is { content: string; meaning: string } {
  return typeof value === 'object' && value !== null && 'content' in value && typeof value.content === 'string'
    && 'meaning' in value && typeof value.meaning === 'string'
}
export async function readJargonPackage(file: File) {
  const payload: unknown = JSON.parse(await file.text())
  const items = Array.isArray(payload) ? payload : typeof payload === 'object' && payload !== null && 'jargons' in payload
    ? payload.jargons : undefined
  if (!Array.isArray(items) || !items.length || !items.every(isJargonRecord)) throw new Error('请选择包含有效黑话词条的 JSON 文件。')
  return items
}
