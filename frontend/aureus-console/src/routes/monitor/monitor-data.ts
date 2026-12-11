import { ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { typedGet, type EndpointResponse } from '../../lib/typed-api'
import { readTimeline, type TimelinePage } from '../timeline-data'

export const MONITOR_SAMPLE_MS = 10_000

export const monitorKeys = {
  status: ['monitor', 'status'],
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

export async function readPseudoCli(signal?: AbortSignal): Promise<PseudoCliSnapshot> {
  return typedGet('/api/monitor/pseudo-cli', { signal })
}
export const initialIssueFilter: IssueFilter = { hours: 24, level: '', source: '' }

export type IssuesPage = EndpointResponse<'GET /api/monitor/issues'>
export type Issue = IssuesPage['items'][number]
type MonitorOverview = Pick<EndpointResponse<'GET /api/overview'>,
  'thinking' | 'maintenance_paused' | 'current_task' | 'energy_level' | 'energy_tier' | 'state_text'
  | 'open_loops' | 'thought_todos'>

export const statusFeeds = [
  { id: 'hormones', title: '激素', hours: 72, limit: 10, types: 'hormone_triggered,judgment',
    empty: '最近 3 天没有激素触发或判断记录。' },
  { id: 'recent', title: '最近活动', hours: 24, limit: 12, types: '', empty: '最近 24 小时没有记录。' },
  { id: 'persona', title: '人设变化', hours: 720, limit: 6, types: 'persona_changed,identity_changed',
    empty: '最近 30 天人设没有变化。' },
] as const

export interface MonitorStatus {
  overview: MonitorOverview
  feeds: ({ data: TimelinePage; error?: never } | { error: string; data?: never })[]
}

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

export async function readMonitorStatus(signal: AbortSignal): Promise<MonitorStatus> {
  const auth = getAuth()
  const [overview, ...feeds] = await Promise.all([
    typedGet('/api/overview', { signal }),
    ...statusFeeds.map(async feed => {
      try {
        return { data: await readTimeline(feed.hours, feed.limit, signal, feed.types) }
      } catch (error) {
        if (signal.aborted || permissionDenied(error)) throw error
        return { error: errorMessage(error) }
      }
    }),
  ])
  ensureCurrent(signal, auth)
  return { overview, feeds }
}

export function issueNotices(data: Pick<IssuesPage, 'enabled' | 'items' | 'log_readable' | 'truncated'>) {
  if (!data.enabled) return '日志未接入。'
  return [
    !data.items.length && '这段时间没有记录到问题。',
    !data.log_readable && '没有可读取的日志。',
    data.truncated && '已达到读取或显示上限，只显示部分记录（最多 100 组）。',
  ].filter(Boolean).join(' ')
}
