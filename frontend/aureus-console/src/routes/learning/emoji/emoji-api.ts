import { apiData, apiFile, jsonPost } from '../../../lib/api'

const path = '/api/webui/emoji'
const resources = '/api/resources/emoji'

export const statuses = { adopted: '已登记', known: '已识别', unknown: '待识别', discarded: '已封禁' }
export const reviews = { unreviewed: '待审核', approved: '已通过', rejected: '已拒绝' }
export const sorts = { recent: '最近收集', most_used: '使用次数', most_collected: '收集次数', last_used: '最后使用' }
export type Status = keyof typeof statuses
export type Review = keyof typeof reviews
export type Verdict = Exclude<Review, 'unreviewed'>
export type Sort = keyof typeof sorts

export interface Emoji {
  id: number
  entry_key: string
  emoji_hash: string
  format: string
  description: string
  emotion: string | null
  query_count: number
  usage_count: number
  record_time: number
  register_time: number | null
  last_used_time: number | null
  is_registered: boolean
  is_banned: boolean
  status: Status
  review: Review
  waiting_registration: boolean
  registration_block_reason: 'missing_description' | null
}

export interface Filters {
  page: number
  size: number
  search: string
  status: Status | 'all'
  review: Review | 'all'
  format: string
  sort: Sort
  order: 'asc' | 'desc'
}

type Envelope<Data> = { success: true; data: Data; message?: string }
type Receipt = { success: true; message: string }
export interface Counts { registration_limit: number; review_auto_register: boolean; adopted: number; known: number; unknown: number; discarded: number; total: number; candidate_count: number; formats: Record<string, number> }
interface Coverage {
  sendable_count: number
  sample_count: number | null
  routes: { kind: 'emoji_emotion' | 'emoji_content' | 'emoji_image'; route: number | null; established: number | null; eligible: number }[]
}
export interface EmojiPatch { description?: string; emotion?: string; is_registered?: boolean; is_banned?: boolean }
export interface Replacement {
  incoming: string
  outgoing: string
  incoming_version: number
  outgoing_version: number
  incoming_description: string
  outgoing_description: string
  expires: number
  token: string
}
export interface CacheStats { total_count: number; total_size_mb: number; emoji_count: number; coverage_percent: number }
export type CacheAction = 'cleanup' | 'clear' | 'preheat'
export type CacheReceipt = Receipt & ({ cleaned_count: number; kept_count: number } | { generated_count: number; skipped_count: number; failed_count: number })
export type UploadReceipt = Receipt & { total: number; uploaded: number; failed: number; details: (
  { filename: string; success: false; error: string } | { filename: string; success: true; id: number; existed: boolean; registered: boolean }
)[] }
export type SingleUploadReceipt = { success: true; digest: string; created: boolean; registered: boolean }

const patch = (body: object) => ({ ...jsonPost(body), method: 'PATCH' })
const post = { method: 'POST' }

export function listEmojis(filters: Filters, signal?: AbortSignal) {
  const query = new URLSearchParams({ page: String(filters.page), page_size: String(filters.size), sort_by: filters.sort, sort_order: filters.order })
  if (filters.search.trim()) query.set('search', filters.search.trim())
  if (filters.status !== 'all') query.set('status', filters.status)
  if (filters.review !== 'all') query.set('review', filters.review)
  if (filters.format !== 'all') query.set('format', filters.format)
  return apiData<Envelope<Emoji[]> & { total: number }>(`${path}/list?${query}`, { signal })
}

export const emojiStats = (signal?: AbortSignal) => apiData<Envelope<Counts>>(`${path}/stats/summary`, { signal })
export const emojiCoverage = (signal?: AbortSignal) => apiData<Envelope<{
  candidate_count: number; vector_coverage: Coverage | null
}>>(`${path}/stats/vector-coverage`, { signal })
export const emojiDetail = (id: number, signal?: AbortSignal) => apiData<Envelope<Emoji>>(`${path}/${id}`, { signal })
export const editEmoji = (id: number, fields: EmojiPatch) => apiData<Envelope<Emoji>>(`${path}/${id}`, patch(fields))
export const reviewEmoji = (id: number, verdict: Verdict) => apiData<Envelope<Emoji>>(`${path}/${id}/review`, patch({ verdict }))
export const setEmojiStatus = (id: number, action: 'register' | 'ban' | 'unban' | 'unregister' | Verdict) => {
  if (action === 'unban') return editEmoji(id, { is_banned: false })
  if (action === 'unregister') return editEmoji(id, { is_registered: false })
  if (action === 'approved' || action === 'rejected') return reviewEmoji(id, action)
  return apiData<Envelope<Emoji>>(`${path}/${id}/${action}`, post)
}
export const deleteEmoji = (id: number) => apiData<Receipt>(`${path}/${id}`, { method: 'DELETE' })
export const batchDelete = (ids: number[]) => apiData<Receipt>(`${path}/batch/delete`, jsonPost({ emoji_ids: ids }))
export const emojiImage = (id: number, original: boolean, signal: AbortSignal) => apiFile(
  `${path}/${id}/thumbnail${original ? '?original=true' : ''}`, { signal },
)

export function uploadEmoji(file: File, tags: string) {
  const form = new FormData()
  form.append('file', file)
  form.append('description', tags)
  return apiData<SingleUploadReceipt>(`${path}/upload`, { method: 'POST', body: form })
}

export function uploadEmojis(files: File[], tags: string, register: boolean) {
  const form = new FormData()
  for (const file of files) form.append('files', file)
  form.append('emotion', tags)
  form.append('is_registered', String(register))
  return apiData<UploadReceipt>(`${path}/batch/upload`, { method: 'POST', body: form })
}

export const thumbnailStats = (signal?: AbortSignal) => apiData<CacheStats>(`${path}/thumbnail-cache/stats`, { signal })
export const maintainThumbnails = (action: CacheAction, limit: number) => apiData<CacheReceipt>(
  `${path}/thumbnail-cache/${action}${action === 'preheat' ? `?limit=${limit}` : ''}`,
  { method: action === 'clear' ? 'DELETE' : 'POST' },
)
export const replacementChoices = (digest: string, offset: number, signal?: AbortSignal) => apiData<{
  items: Replacement[]; has_next: boolean; page_size: number; suggestion_enabled: boolean
}>(`${resources}/replacement/${encodeURIComponent(digest)}?offset=${offset}`, { signal })
export const suggestReplacement = (digest: string) => apiData<{ item: Replacement | null }>(
  `${resources}/replacement/${encodeURIComponent(digest)}/suggest`, post,
)
export function confirmReplacement(item: Replacement) {
  const { incoming, outgoing, incoming_version, outgoing_version, expires, token } = item
  return apiData<{ ok: boolean }>(`${resources}/replacement/confirm`, jsonPost({ incoming, outgoing, incoming_version, outgoing_version, expires, token }))
}
export const exportEmojiPackage = (keys: string[], source_license: string) =>
  apiFile(`${resources}/materials/export`, jsonPost({ keys, source_license }))
