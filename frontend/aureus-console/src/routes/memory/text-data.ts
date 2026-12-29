import { apiData, jsonPost } from '../../lib/api'
import { queryKeys } from '../../lib/query'
import { typedGet, typedPost, type EndpointResponse } from '../../lib/typed-api'

const root = '/api/resources/memory'
const maintenance = `${root}/maintenance`
export const textMemoryKey = queryKeys.textMemory
export const textCatalogKey = [...textMemoryKey, 'records'] as const
export const textPageSize = 12
export const historyPageSize = 20
export const categories = { paragraphs: '段落', episodes: '情景记忆', fact_claims: '事实' } as const
export type Category = keyof typeof categories
type SourceKeyPart = string | number | Record<string, string>
type FactDetail = EndpointResponse<'GET /api/resources/memory/facts/detail'>

export interface MemorySource { instance: string; role: string; table: string; key: SourceKeyPart[] }
interface Evidence { kind: string; reference?: string; source?: MemorySource | null; status?: string | null }
interface MemoryState { is_enabled: boolean; is_removed: boolean; is_frozen?: boolean; is_protected?: boolean }
export interface TextMemory extends MemoryState {
  kind: 'history' | 'live' | 'summary' | 'summary_delta'
  entry_id: number
  removal_version?: string
  labels: [Category]
  text: string
  original_text?: string | null
  actor_label?: string | null
  person_key?: string | null
  recorded_at?: string | null
  received_at?: string | null
  source?: MemorySource | null
  source_id?: string
  status?: FactDetail['status']
  evidence?: Evidence[]
  supports?: FactDetail['supports']
  possible_duplicates?: FactDetail['possible_duplicates']
  superseded_by?: FactDetail['superseded_by']
  valid_from?: FactDetail['valid_from']
  valid_to?: FactDetail['valid_to']
  is_recallable: boolean
  lived_episode?: boolean
}

export function memoryLabel(item: TextMemory) {
  if (item.labels[0] !== 'episodes') return categories[item.labels[0]]
  if (item.kind === 'history') return '导入经历'
  if (item.kind === 'summary_delta') return '会话事件'
  return item.lived_episode ? '亲历事件' : '本地经历'
}

export const recallScopes = { enabled: '参与召回', disabled: '未参与召回', all: '全部', removed: '恢复旧版记录' } as const
export interface TextSelection { search: string; category: Category | ''; scope: keyof typeof recallScopes; page: number }
interface TextPage { enabled: boolean; has_legacy_removals?: boolean; items: TextMemory[]; total: number; counts: Partial<Record<Category, number>>; next_offset: number | null }
export const lifecycleLabels = {
  correct: '修正正文', enable: '恢复召回', disable: '停用召回', freeze: '冻结关系',
  unfreeze: '解除冻结', protect: '保护关系', unprotect: '解除保护', remove: '旧版停用', restore: '撤销旧版停用',
} as const
export type LifecycleAction = keyof typeof lifecycleLabels
export interface LifecyclePlan {
  plan_id: string
  original_version: string
  before_text: string
  after_text: string
  before: MemoryState
  state: MemoryState
  expires_at: string
}
interface LifecycleOperation { plan_id: string; action: LifecycleAction; applied_at: string; undone_at: string | null; can_undo: boolean }

export function browseText(
  { search, category, scope, page }: TextSelection,
  signal: AbortSignal,
) {
  const query = new URLSearchParams({ q: search.trim(), kind: 'all', category, removed: String(scope === 'removed'),
    recall: scope === 'all' || scope === 'removed' ? '' : scope, offset: String(page * textPageSize), limit: String(textPageSize) })
  if (scope === 'removed') query.set('recoverable_only', 'true')
  return apiData<TextPage>(`${root}?${query}`, { signal })
}

export function sourceKey({ instance, role, table, key }: MemorySource) {
  return JSON.stringify([instance, role, table, key])
}

export function memoryId({ kind, entry_id }: TextMemory) { return `${kind}-${entry_id}` }
export function isGuided(item: TextMemory) {
  return item.kind === 'summary' || item.kind === 'summary_delta' || ['fact_claims', 'relations', 'episodes', 'summary_deltas'].includes(item.source?.table ?? '')
}

export function displayText(text?: string | null) {
  return text?.replace(/^(?:statement|paragraph):[0-9a-f]{32,}:\s*/i, '') ?? ''
}

export function sourceLabel(source?: MemorySource | null) {
  if (!source) return '本地经历'
  const key = source.key.map(part => typeof part === 'object' ? JSON.stringify(part) : part).join(' / ')
  return [source.instance, source.role + '/' + source.table, key].join('\n')
}

export function factHash(value?: string | null) { return value && /^[0-9a-f]{32,}$/i.test(value) ? value : null }

export function readableText(text: string | null | undefined, category: Category) {
  const body = displayText(text)
  return category === 'fact_claims' && factHash(body.trim()) ? '' : body
}

export function readSummary(source: MemorySource, signal: AbortSignal) {
  return typedGet('/api/resources/memory/facts/detail', { query: { source: sourceKey(source) }, signal })
}

export function readEvidence(source: MemorySource, original: MemorySource, signal: AbortSignal) {
  return typedPost('/api/resources/memory/facts/evidence', {
    source: sourceKey(source), original: sourceKey(original),
  }, { signal })
}

function ordinaryTarget(item: TextMemory) { return { kind: item.kind, entry_id: item.entry_id } }

export function updateText(item: TextMemory, edit: { text: string } | { is_enabled: boolean }, signal: AbortSignal) {
  return apiData<{ ok: boolean }>(root, { ...jsonPost({ ...ordinaryTarget(item), ...edit }), method: 'PATCH', signal })
}

export function setTextRemoved(items: TextMemory[], removed: boolean, signal: AbortSignal) {
  return apiData<{ changed: number }>(`${root}/batch`, {
    ...jsonPost({ targets: items.map(ordinaryTarget), removed }), method: 'PATCH', signal,
  })
}

export const removalHint = '永久移除正文、编辑记录和检索副本，无法恢复。'

export function removable(item: TextMemory) {
  return !!item.removal_version && !item.is_frozen && !item.is_protected && (item.kind !== 'summary' || item.status === 'active')
}

export async function permanentlyRemove(items: TextMemory[], signal: AbortSignal) {
  if (!items.length || !items.every(removable)) throw new Error('请刷新后重新核对所选记忆。')
  const targets = items.map(item => ({ ...ordinaryTarget(item), removal_version: item.removal_version }))
  const result = await apiData<{ changed: number }>(root + '/permanent-removal', {
    ...jsonPost({ action: 'permanently_remove', confirmed_count: targets.length, targets }), signal,
  })
  if (result.changed !== targets.length) throw new Error('移除数量不符，请刷新核对。')
}

export function previewLifecycle(source: MemorySource, action: LifecycleAction, text: string | undefined, signal: AbortSignal) {
  return apiData<LifecyclePlan>(`${maintenance}/preview`, { ...jsonPost({ source: sourceKey(source), action, text }), signal })
}

export function lifecycleHistory(source: MemorySource, offset: number, signal: AbortSignal) {
  const query = new URLSearchParams({ source: sourceKey(source), offset: String(offset), limit: String(historyPageSize) })
  return apiData<{ items: LifecycleOperation[]; total: number }>(`${maintenance}/history?${query}`, { signal })
}

export function changeLifecycle(plan: string, operation: 'apply' | 'undo', signal: AbortSignal) {
  return apiData<{ status: 'applied' | 'undone' }>(`${maintenance}/${encodeURIComponent(plan)}/${operation}`, { method: 'POST', signal })
}

export type CardAction = 'correct' | 'enable' | 'disable' | 'remove' | 'restore'

export async function writeMemory(item: TextMemory, action: CardAction, signal: AbortSignal, text?: string) {
  if (isGuided(item)) {
    if (!item.source) throw new Error('缺少可核验的记忆来源。')
    const plan = await previewLifecycle(item.source, action, text, signal)
    return changeLifecycle(plan.plan_id, 'apply', signal)
  }
  if (action === 'remove' || action === 'restore') return setTextRemoved([item], action === 'remove', signal)
  if (action === 'correct') {
    if (!text?.trim()) throw new Error('请填写记忆正文。')
    return updateText(item, { text }, signal)
  }
  return updateText(item, { is_enabled: action === 'enable' }, signal)
}
