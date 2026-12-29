import type { ApiEndpoints } from '../../lib/generated/api-types'
import { queryKeys } from '../../lib/query'
import { typedGet, typedPost, type EndpointBody, type EndpointResponse } from '../../lib/typed-api'

const root = '/api/resources/image-memory'
export const imageKey = [...queryKeys.pictures, 'image-memory'] as const
export const imageLimit = 20
export const detailLimit = 10
export type ImagePage = EndpointResponse<'GET /api/resources/image-memory/items'>
export type ImageItem = ImagePage['items'][number]
export type ImageDetail = EndpointResponse<'GET /api/resources/image-memory/items/{ref}'>
export type DetailRow = ImageDetail['items'][number]
export type ImageSection = ImageDetail['section']
export type Edit = EndpointBody<'POST /api/resources/image-memory/observations'>
export type Change = EndpointBody<'POST /api/resources/image-memory/changes/preview'>
export type Impact = EndpointResponse<'POST /api/resources/image-memory/changes/preview'>
export type Receipt = EndpointResponse<'POST /api/resources/image-memory/changes/apply'>
type Query = NonNullable<ApiEndpoints['GET /api/resources/image-memory/items']['query']>
export type Filters = Omit<Query, 'offset' | 'limit' | 'view'>
export type View = 'assets' | 'occurrences'

export const sourceLabels = {
  received: '收到的图片', sent: '自己发送', forward: '转发内容', maibot: 'MaiBot 迁入', package: '记忆包',
}
export const kindLabels = { image: '图片', sticker: '表情' }
export const indexLabels = { ready: '索引就绪', disabled: '索引未启用', missing: '尚无索引', stale: '索引已过期' }
export const stateLabels = { pending: '待核对', active: '已启用', disabled: '已停用' }
export const actionLabels = { disable: '停用', restore: '恢复', unlink: '解除关联', remove: '永久移除' }

export function imagePage(view: View, filters: Filters, page: number, signal: AbortSignal) {
  const { q, from_date, before_date } = filters
  if (from_date && before_date && from_date >= before_date) throw new Error('截止日期须晚于起始日期。')
  return typedGet(`${root}/items`, { query: {
    view, ...filters, q: q?.trim() || undefined, offset: (page - 1) * imageLimit, limit: imageLimit,
  }, signal })
}

export function imageDetail(ref: string, section: ImageSection, page: number, signal: AbortSignal) {
  return typedGet(`${root}/items/{ref}`, { path: { ref }, query: {
    section, offset: (page - 1) * detailLimit, limit: detailLimit,
  }, signal })
}

export function thumbnailUrl(handle: string) {
  return `/api/resources/media/${encodeURIComponent(handle)}?kind=image_memory`
}

export async function editObservation(operation: Edit, signal: AbortSignal) {
  const text = operation.text.trim()
  if (!text || text.length > 2000) throw new Error('请填写 1 至 2000 字的观察。')
  const result = await typedPost(`${root}/observations`, { ...operation, text }, { signal })
  if (!result.revision || !result.handle || result.status !== 'active') throw new Error('未收到保存回执，请刷新后核对。')
  return result
}

const countNames = {
  occurrences: '出现记录', observations: '观察', links: '关联', work: '处理任务', pending_links: '待关联记录',
  history: '历史处理位置', reinforcement: '记忆强化记录', vectors: '向量', exclusions: '防止重复导入的标记',
  surviving_occurrences: '保留的出现记录', surviving_owners: '保留的来源', shared_files: '共用原图', independent_targets: '独立记忆',
} as const
export const countKeys = Object.keys(countNames) as (keyof typeof countNames)[]

export function impactLines(counts: Impact['counts']) {
  return countKeys.map(key => [countNames[key], counts[key] ?? 0] as const)
}

export async function previewChange(change: Change, signal: AbortSignal) {
  if (!change.handles.length || change.handles.length > 100 || new Set(change.handles).size !== change.handles.length) {
    throw new Error('请选择 1 至 100 条不同的出现记录。')
  }
  const plan = await typedPost(`${root}/changes/preview`, change, { signal })
  if (!plan.reference || !plan.revision || countKeys.some(key => !Number.isSafeInteger(plan.counts?.[key]))) {
    throw new Error('未收到完整影响范围，请重新预览。')
  }
  return plan
}

export async function confirmChange(change: Change, preview: Impact, destructive: boolean, signal: AbortSignal) {
  if (destructive !== (change.action === 'remove')) throw new Error('请单独确认永久移除。')
  const counts = Object.fromEntries(countKeys.map(key => [key, preview.counts[key]])) as Record<typeof countKeys[number], number>
  const result = await typedPost(`${root}/changes/apply`, {
    ...change, reference: preview.reference, expected_revision: preview.revision, counts, destructive,
  }, { signal })
  if (!result.revision || countKeys.some(key => result.counts?.[key] !== counts[key])) {
    throw new Error('未收到与预览一致的回执，请刷新后核对。')
  }
  return result
}
