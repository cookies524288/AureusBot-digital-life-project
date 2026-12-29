import { apiData } from '../../lib/api'
import type { MemorySource } from './text-data'

const endpoint = '/api/resources/memory'
export const auditPageSize = 12

export interface AuditPage<Item> { enabled: boolean; items: Item[]; total: number; next_offset: number | null }
export interface RemovalRecord { kind: 'remove' | 'restore' | 'permanent'; changed: number; occurred_at: string }

export const eventNames = {
  profile_created: '画像创建',
  profile_override_set: '画像维护', person_merged: '人物资料合并', relation_frozen: '关系冻结',
  delete_executed: '删除操作执行', delete_restored: '删除操作恢复',
}
export type EventType = keyof typeof eventNames
export interface FlowEvent { event_type: EventType; recorded_at: string | null; summary: string; conversations: string[]; source: MemorySource | null }
export interface FlowFilters { conversation: string; type: EventType | ''; start: string; end: string }
export type FlowPage = AuditPage<FlowEvent> & { conversations: string[]; start: string | null; end: string | null }

function pageParams(page: number) {
  return new URLSearchParams({ offset: String(page * auditPageSize), limit: String(auditPageSize) })
}

export function readRemovals(page: number, signal: AbortSignal) {
  return apiData<AuditPage<RemovalRecord>>(`${endpoint}/operations?${pageParams(page)}`, { signal })
}

export interface CorrectionRecord {
  operation_id: string
  status: 'applied' | 'rolled_back'
  created_at: string
  rolled_back_at: string | null
  can_rollback: boolean
}

export function readCorrections(page: number, signal: AbortSignal) {
  return apiData<AuditPage<CorrectionRecord>>(`${endpoint}/corrections?${pageParams(page)}`, { signal })
}

export type CurationOutcome =
  | { outcome: 'duplicate' | 'persona' | 'stale_review' | 'enriched' | 'exact' | 'unused' }
  | { outcome: 'passed' | 'failed'; evidence_count: number }

export interface CurationReport {
  run_id: string
  kind: 'expression' | 'jargon' | 'emoji'
  mode: 'report' | 'apply'
  recorded_at: string
  scanned: number
  merged: number
  disabled: number
  enriched: number
  reverified: number
  items: CurationOutcome[]
}

export function readCurationReports(page: number, signal: AbortSignal) {
  return apiData<AuditPage<CurationReport>>(`${endpoint}/curation-reports?${pageParams(page)}`, { signal })
}

export async function rollBackCorrection(id: string, signal: AbortSignal) {
  const result = await apiData<{ rolled_back: boolean }>(
    `${endpoint}/corrections/${encodeURIComponent(id)}/rollback`, { method: 'POST', signal },
  )
  if (result.rolled_back !== true) throw new Error('服务未确认纠错已回滚。')
}

export function readFlow(filters: FlowFilters, page: number, signal: AbortSignal, hours?: number) {
  const params = pageParams(page)
  params.set('key_only', 'true')
  if (filters.conversation) params.set('conversation', filters.conversation)
  if (filters.type) params.set('event_type', filters.type)
  if (hours) params.set('hours', String(hours))
  else {
    if (filters.start) params.set('start', filters.start)
    if (filters.end) params.set('end', filters.end)
  }
  return apiData<FlowPage>(`${endpoint}/flow?${params}`, { signal })
}

export function localDateTime(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 19)
}
