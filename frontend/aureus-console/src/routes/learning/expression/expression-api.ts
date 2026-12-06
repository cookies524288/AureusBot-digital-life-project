import { apiData, apiFile, ApiError, jsonPost } from '../../../lib/api'

const endpoint = '/api/webui/expression'
const qualityPath = '/api/resources/learning/quality'
const grantPath = '/api/resources/learning/clusters/grants'
export const expressionKey = ['learning', 'expression'] as const
export const pageSizes = [10, 20, 50, 100] as const
export const sortLabels = { time: '最近活跃', time_asc: '最早活跃', created: '最新创建', created_asc: '最早创建' }

export interface Expression {
  id: number
  entry_key: string
  situation: string
  style: string
  chat_id: string
  chat_name: string | null
  last_active_time: number
  create_date: number | null
  checked: boolean
  modified_by: 'ai' | 'user' | null
  is_enabled: boolean
}

export interface Chat {
  chat_id: string
  chat_name: string
  account_id?: string | null
  is_legacy?: boolean
  is_other_account?: boolean
  enable_learning: boolean
  use_expression: boolean
  expression_count?: number
}

interface Statistics { total: number; recent_7days: number; chat_count: number; disabled_count: number; top_chats: Record<string, number> }
interface Group { index: number; name: string; is_global: boolean; chat_ids: string[]; members: Chat[] }
interface Success { success: boolean; message?: string; detail?: string }
interface Listing extends Success { page: number; page_size: number; total: number; data: Expression[] }
interface CountReceipt extends Success { imported_count: number; skipped_count: number; failed_count: number }
interface Body { situation: string; style: string }

export interface Filters { page: number; size: number; search: string; scope: string; sort: keyof typeof sortLabels }
export interface LegacyGroup {
  old_chat_id: string
  expression_count: number
  platform: string | null
  target_id: string | null
  chat_type: 'group' | 'private' | null
  matched_chat_name: string | null
  matched_session_id: string | null
  matched_sessions: { session_id: string; chat_name: string }[]
}
interface LegacyPreview extends Success { db_path: string; total_count: number; matched_count: number; unmatched_count: number; groups: LegacyGroup[] }
export interface LegacyMapping { old_chat_id: string; target_chat_id: string | null; target_chat_ids: string[] }

interface Grant { enabled: boolean; version?: string | null; granted?: boolean }
export interface QualityFilters { page: number; source: string; status: string; start: string; end: string }
export const qualityPageSize = 20
export interface QualityItem { id: number; status: string; reason: string; recorded_at: string; source_label: string; text: string; detail: string; actions: Array<[string, string]> }
interface QualityListing { enabled: boolean; items: QualityItem[]; total: number; sources: Array<{ key: string; label: string }> }
export type QualityAction = 'rescued' | 'withdrawn'
interface QualityPreview { id: number; scope: string; text: string; detail: string; version: string }

export interface ClusterMember { id: number; chat_name: string | null; situation: string; style: string; checked: boolean; count: number }
export interface Cluster { cluster_id: number; embedding_profile_marker: string; size: number; members: ClusterMember[] }
interface Clusters extends Success { index_exists: boolean; embedding_model: string | null; embedding_dimension: number | null; sample_count: number; total_clusters: number; clusters: Cluster[] }
interface Members extends Success { data: ClusterMember[]; total_members: number }
export const clusterSize = 50
export const memberSize = 100

export interface VectorSpace {
  space_id: string
  embedding_fingerprint: { hash: string; model_identifier?: string; model?: string; provider?: string; base_url?: string; dimension?: number }
  state: 'active' | 'syncing' | 'saved'
  can_delete: boolean
  vector_count: number
  size_bytes: number
  last_used_at: number | null
}
interface Spaces extends Success { state: 'syncing' | 'failed' | 'ready' | 'empty'; items: VectorSpace[]; last_error?: string }
interface BuildProgress { status: 'disabled' | 'unconfigured' | 'waiting_profile' | 'pending' | 'running' | 'completed'; completed: number; total: number; percent: number }

export function queryPath(path: string, values: Record<string, string | number | string[] | undefined>) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(values)) {
    if (Array.isArray(value)) value.forEach(item => params.append(key, item))
    else if (value !== undefined && value !== '') params.set(key, String(value))
  }
  return params.size ? `${path}?${params}` : path
}

async function workbench<Data extends Success>(path: string, init?: RequestInit) {
  const result = await apiData<Data>(`${endpoint}${path}`, init)
  if (!result.success) throw new ApiError(200, result.detail ?? result.message ?? '学习工作台未完成请求。')
  return result
}

export const listExpressions = (filters: Filters, chatIds: string[] | undefined, signal?: AbortSignal) =>
  workbench<Listing>(queryPath('/list', { page: filters.page, page_size: filters.size, search: filters.search,
    chat_id: filters.scope.startsWith('chat:') ? filters.scope.slice('chat:'.length) : undefined,
    chat_ids: chatIds, include_legacy: 'true', sort_by: filters.sort }), { signal })
export const getChats = (signal: AbortSignal) => workbench<Success & { data: Chat[] }>('/chats?include_legacy=true', { signal }).then(result => result.data)
export const getTargets = (signal: AbortSignal) => workbench<Success & { data: Chat[] }>('/chat-targets', { signal }).then(result => result.data)
export const getGroups = (signal: AbortSignal) => workbench<Success & { data: Group[] }>('/groups?include_legacy=true', { signal }).then(result => result.data)
export const getStatistics = (signal: AbortSignal) => workbench<Success & { data: Statistics }>('/stats/summary?include_legacy=true', { signal }).then(result => result.data)
export const getExpression = (id: number, signal: AbortSignal) => workbench<Success & { data: Expression }>(`/${id}`, { signal }).then(result => result.data)
export const createExpression = (body: Body, scope: string) => workbench<Success>('/', jsonPost({ ...body, ...(scope ? { chat_id: scope } : { is_global: true }) }))
export const editExpression = (id: number, body: Partial<Body> & { is_enabled?: boolean }) => workbench<Success>(`/${id}`, { ...jsonPost(body), method: 'PATCH' })
export const deleteExpressions = (ids: number[]) => ids.length === 1
  ? workbench<Success>(`/${ids[0]}`, { method: 'DELETE' }) : workbench<Success>('/batch/delete', jsonPost({ ids }))
export const exportSelected = (ids: number[], chatId: string | undefined, signal: AbortSignal) =>
  apiFile(`${endpoint}/export`, { ...jsonPost({ ids, chat_id: chatId }), signal })
export const importSelected = (expressions: unknown[], chatId?: string) => workbench<CountReceipt>('/import', jsonPost({ expressions, ...(chatId ? { chat_id: chatId } : { is_global: true }) }))
export const previewLegacy = (source: File | string) => {
  if (typeof source === 'string') return workbench<LegacyPreview>('/legacy-import/preview', jsonPost({ db_path: source }))
  const body = new FormData()
  body.append('file', source)
  return workbench<LegacyPreview>('/legacy-import/preview-file', { method: 'POST', body })
}
export const importLegacy = (dbPath: string, mappings: LegacyMapping[]) => workbench<CountReceipt & { ignored_group_count: number }>('/legacy-import/import', jsonPost({ db_path: dbPath, mappings }))
export const getGrant = (entryKey: string, signal: AbortSignal) => apiData<Grant>(queryPath(grantPath, { entry_key: entryKey }), { signal })
export const saveGrant = (entryKey: string, version: string | null, password: string) => apiData<object>(grantPath, { ...jsonPost({ entry_key: entryKey, version, password }), method: 'PUT' })
export const getQuality = (filters: QualityFilters, signal: AbortSignal) => apiData<QualityListing>(queryPath(qualityPath, {
  offset: (filters.page - 1) * qualityPageSize, limit: qualityPageSize,
  scope: filters.source, status: filters.status, start: filters.start, end: filters.end,
}), { signal })
export const previewQuality = (id: number, action: QualityAction) => apiData<QualityPreview>(`${qualityPath}/${id}`, jsonPost({ action }))
export const saveQuality = (id: number, action: QualityAction, version: string) => apiData<object>(`${qualityPath}/${id}`, jsonPost({ action, version }))
export const getClusters = (search: string, page: number, signal: AbortSignal) => workbench<Clusters>(queryPath('/clusters', { search, offset: (page - 1) * clusterSize, limit: clusterSize }), { signal })
export const getMembers = (cluster: Cluster, page: number, signal: AbortSignal) => workbench<Members>(queryPath(`/clusters/${cluster.cluster_id}/members`, {
  profile_marker: cluster.embedding_profile_marker, offset: (page - 1) * memberSize, limit: memberSize,
}), { signal })
export const getSpaces = (signal: AbortSignal) => workbench<Spaces>('/runtime/vectors/spaces', { signal })
export const getBuildProgress = (signal: AbortSignal) => apiData<BuildProgress>(`${endpoint}/vector-build-progress`, { signal })
export const deleteSpace = (id: string) => workbench<Success>(`/runtime/vectors/spaces/${encodeURIComponent(id)}`, { method: 'DELETE' })
