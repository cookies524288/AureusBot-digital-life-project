import { apiData, ApiError } from '../../lib/api'
import { getAuth } from '../../lib/auth'
import { readTimeline, type TimelinePage } from '../timeline-data'

export const MONITOR_SAMPLE_MS = 10_000

export const monitorKeys = {
  status: ['monitor', 'status'],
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
export const initialIssueFilter: IssueFilter = { hours: 24, level: '', source: '' }

export interface Issue {
  key: string
  title: string
  level: keyof typeof issueLevels
  source: keyof typeof issueSources
  category: string
  impact: string
  suggestion: string
  module?: string
  function?: string
  count: number
  first_seen: string
  last_seen: string
}

export interface IssuesPage {
  enabled: boolean
  log_readable: boolean
  truncated: boolean
  items: Issue[]
}

export interface MonitorOverview {
  thinking: boolean
  maintenance_paused?: boolean
  current_task: string
  energy_level: number | null
  energy_tier: string
  state_text: string
}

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
  const params = new URLSearchParams({ hours: String(filter.hours), level: filter.level, source: filter.source })
  const result = await apiData<IssuesPage>(`/api/monitor/issues?${params}`, { signal })
  ensureCurrent(signal, auth)
  return result
}

export async function readMonitorStatus(signal: AbortSignal): Promise<MonitorStatus> {
  const auth = getAuth()
  const [overview, ...feeds] = await Promise.all([
    apiData<MonitorOverview>('/api/overview', { signal }),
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

export function issueNotices(data: IssuesPage) {
  if (!data.enabled) return '日志未接入。'
  return [
    !data.items.length && '这段时间没有记录到问题。',
    !data.log_readable && '没有可读取的日志。',
    data.truncated && '已达到读取或显示上限，只显示部分记录（最多 100 组）。',
  ].filter(Boolean).join(' ')
}
