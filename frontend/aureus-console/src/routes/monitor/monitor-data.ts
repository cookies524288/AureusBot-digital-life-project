import { ApiError, apiFile } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { typedDelete, typedGet, typedPatch, typedPost, type EndpointResponse } from '../../lib/typed-api'
import { readTimeline } from '../timeline-data'

export const MONITOR_SAMPLE_MS = 10_000
const PSEUDO_CLI_RETRY_MS = 250

export const monitorKeys = {
  status: ['monitor', 'status'],
  feed: (id: StatusFeed['id']) => ['monitor', 'status', id] as const,
  pseudoCli: ['monitor', 'pseudo-cli'],
  issues: ['monitor', 'issues'],
  logs: (filter: IssueFilter) => ['monitor', 'issues', filter.hours, filter.level, filter.source] as const,
  filter: ['monitor-filter'],
} as const

export const issueSources = { model: '模型', channel: '通道', background: '后台', startup: '启动' } as const
export const issueLevels = { warn: '警告', error: '错误' } as const
export interface IssueFilter {
  hours: 1 | 24 | 168
  level: '' | keyof typeof issueLevels
  source: '' | keyof typeof issueSources
}

export type PseudoCliSnapshot = EndpointResponse<'GET /api/monitor/pseudo-cli'>
export type RequestImage = NonNullable<PseudoCliSnapshot['request_images']>[number]

export async function readRequestImage(ref: string, signal: AbortSignal): Promise<Blob> {
  const auth = getAuth()
  const file = await apiFile('/api/monitor/pseudo-cli/images/' + encodeURIComponent(ref), { signal })
  ensureCurrent(signal, auth)
  return file
}

export async function readPseudoCli(signal: AbortSignal): Promise<PseudoCliSnapshot> {
  const auth = getAuth()
  const read = () => typedGet('/api/monitor/pseudo-cli', { signal, query: { include_memory: false } })
  const snapshot = await read().catch(async error => {
    if (!(error instanceof ApiError && error.status === 0)) throw error
    await new Promise(resolve => setTimeout(resolve, PSEUDO_CLI_RETRY_MS))
    ensureCurrent(signal, auth)
    return read()
  })
  ensureCurrent(signal, auth)
  return snapshot
}
export const initialIssueFilter: IssueFilter = { hours: 24, level: '', source: '' }

export type IssuesPage = EndpointResponse<'GET /api/monitor/issues'>
export type Issue = IssuesPage['items'][number]
export type MonitorOverview = Pick<EndpointResponse<'GET /api/overview'>,
  'thinking' | 'maintenance_paused' | 'current_task' | 'energy_level' | 'energy_tier' | 'state_text'
  | 'thoughts' | 'memos' | 'memos_enabled' | 'memos_max_items' | 'memos_over_capacity'>
export type Memo = NonNullable<MonitorOverview['memos']>[number]
export type MemoTarget = Pick<Memo, 'id' | 'revision' | 'content'>

export function createMemo(content: string) {
  return typedPost('/api/memos', { content })
}

export function updateMemo({ id, revision }: MemoTarget, content: string) {
  return typedPatch('/api/memos/{memo_id}', { content, revision }, { path: { memo_id: id } })
}

export function deleteMemo({ id, revision }: MemoTarget) {
  return typedDelete('/api/memos/{memo_id}', { path: { memo_id: id }, query: { revision } })
}

export function memoConflict(error: unknown, target: MemoTarget): MemoTarget | undefined {
  if (!(error instanceof ApiError) || error.status !== 409 || error.detail?.code !== 'memo_revision_conflict') return
  const row = error.detail.current
  if (typeof row !== 'object' || !row || !('id' in row) || row.id !== target.id
    || !('content' in row) || typeof row.content !== 'string'
    || !('revision' in row) || typeof row.revision !== 'number' || !Number.isSafeInteger(row.revision)
    || row.revision <= target.revision) return
  return { id: target.id, content: row.content, revision: row.revision }
}

export const statusFeeds = [
  { id: 'hormones', title: '激素', hours: 72, limit: 10, types: 'hormone_triggered,judgment',
    empty: '最近 3 天没有激素触发或判断记录。' },
  { id: 'recent', title: '最近活动', hours: 24, limit: 12, types: '', empty: '最近 24 小时没有记录。' },
  { id: 'persona', title: '人设变化', hours: 720, limit: 6, types: 'persona_changed,identity_changed',
    empty: '最近 30 天人设没有变化。' },
] as const

export type StatusFeed = typeof statusFeeds[number]

export function permissionDenied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : '请求失败。'
}

function ensureCurrent(signal: AbortSignal, auth: ReturnType<typeof getAuth>) {
  signal.throwIfAborted()
  if (getAuth() !== auth) throw new DOMException('会话已改变。', 'AbortError')
}

export async function readIssues(filter: IssueFilter, signal: AbortSignal): Promise<IssuesPage> {
  const auth = getAuth()
  const result = await typedGet('/api/monitor/issues', { signal, query: filter })
  ensureCurrent(signal, auth)
  return result
}

export async function readMonitorOverview(signal: AbortSignal): Promise<MonitorOverview> {
  const auth = getAuth()
  const overview = await typedGet('/api/overview', { signal })
  ensureCurrent(signal, auth)
  return overview
}

export async function readMonitorFeed(feed: StatusFeed, signal: AbortSignal) {
  const auth = getAuth()
  const result = await readTimeline(feed.hours, feed.limit, signal, feed.types)
  ensureCurrent(signal, auth)
  return result
}

export function issueNotices(data: Pick<IssuesPage, 'enabled' | 'items' | 'log_readable' | 'truncated'>) {
  if (!data.enabled) return '日志未接入。'
  return [
    !data.log_readable && '没有可读取的日志。',
    data.truncated && '已达到读取或显示上限，只显示部分记录（最多 100 组）。',
  ].filter(Boolean).join(' ') || (data.items.length ? data.items.length + ' 组问题' : '这段时间没有记录到问题。')
}
