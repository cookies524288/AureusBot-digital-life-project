import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../../lib/api'
import { createConsoleQueryClient } from '../../lib/query'
import type { TimelinePage } from '../timeline-data'
import { initialIssueFilter, issueNotices, monitorKeys, readIssues, readMonitorStatus,
  type Issue, type MonitorStatus } from './monitor-data'
import { IssueCard, StatusView } from './monitor-view'
import { monitorDestination } from './paths'

afterEach(() => vi.unstubAllGlobals())

const issue: Issue = {
  key: 'synthetic', title: '合成投递失败', level: 'error', source: 'channel', category: '投递失败',
  impact: '可能延迟', suggestion: '检查通道', module: 'safe.module', function: 'send', count: 3,
  first_seen: '2026-11-30T00:00:00Z', last_seen: '2026-11-30T01:00:00Z', samples: ['原始私有异常不显示'],
}
const emptyPage: TimelinePage = { summary: {}, records: [], next_before_id: null, since_id: 0,
  has_more: false, context: { message_limit: 0, boundary_id: null } }
const status: MonitorStatus = {
  overview: { thinking: false, maintenance_paused: false, current_task: '', energy_level: 0, energy_tier: '', state_text: '第一行\n\n第二行' },
  feeds: [{ data: emptyPage }, { error: '合成读取失败' }, { data: emptyPage }],
}

test('旧日志书签精确指向日志，未知子路径不降级状态页', () => {
  expect(monitorDestination('/', '#monitor/logs')).toBe('/monitor/logs')
  expect(monitorDestination('/', '#monitor')).toBe('/monitor')
  expect(monitorDestination('/monitor/logs')).toBe('/monitor/logs')
  expect(monitorDestination('/', '#monitor/unknown')).toBeUndefined()
  expect(monitorDestination('/timeline', '#monitor/logs')).toBeUndefined()
})

test('日志仅渲染安全聚合字段，samples 即使存在也不显示', () => {
  const markup = renderToStaticMarkup(<IssueCard issue={issue} />)
  for (const value of ['合成投递失败', '错误', '通道', '3 次', '可能延迟', '检查通道', '投递失败', 'safe.module', 'send']) {
    expect(markup).toContain(value)
  }
  expect(markup).not.toContain('原始私有异常')
  expect(markup).toMatch(/<details\b[^>]*><summary\b[^>]*>详情<\/summary>/)
})

test('未装配、空列表、不可读与截断分别显示真实状态', () => {
  const base = { enabled: true, items: [], truncated: false, log_readable: true }
  expect(issueNotices({ ...base, enabled: false })).toBe('日志未接入。')
  expect(issueNotices(base)).toBe('这段时间没有记录到问题。')
  expect(issueNotices({ ...base, log_readable: false, truncated: true })).toContain('没有可读取的日志')
  expect(issueNotices({ ...base, truncated: true })).toContain('最多 100 组')
})

test('状态展示零能量、无限能量、当前任务与局部读取失败', () => {
  const zero = renderToStaticMarkup(<StatusView status={status} />)
  expect(zero).toContain('0%')
  expect(zero.replace(/<[^>]+>/g, '')).toContain('当前任务：待机')
  expect(zero).toContain('第一行')
  expect(zero).toContain('第二行')
  expect(zero).toContain('合成读取失败')
  const unlimited = renderToStaticMarkup(<StatusView status={{ ...status,
    overview: { ...status.overview, thinking: true, current_task: '合成任务', energy_level: null } }} />)
  expect(unlimited).toContain('不限')
  expect(unlimited).toContain('正在想')
  expect(unlimited).toContain('合成任务')
  expect(unlimited).not.toContain('暂未提供身体信号曲线')
  const paused = renderToStaticMarkup(<StatusView status={{ ...status,
    overview: { ...status.overview, thinking: false, maintenance_paused: true } }} />)
  expect(paused).toContain('维护暂停中')
})

test('生命节律有名称和百分比，关闭或待机的读数不渲染进度条', () => {
  const markup = renderToStaticMarkup(<StatusView status={{ ...status, overview: { ...status.overview,
    vital_signs: { circadian_vitality: 0.88, circadian_label: '晚间活跃期',
      social_need: 0.76, social_need_high: true, active_weariness: null, global_boredom: null },
  } }} />)
  expect(markup).toMatch(/<article class="ov-slot vital-signs-panel" role="region" aria-label="生命节律与活力"><div class="ov-face">/)
  expect(markup).toContain('待机中')
  expect(markup).toContain('晚间活跃期')
  expect(markup).toContain('想聊天')
  expect(markup).toMatch(/class="monitor-meter" role="progressbar" aria-label="昼夜活力" aria-valuenow="88"/)
  expect(markup).toMatch(/class="monitor-meter" role="progressbar" aria-label="社交需求" aria-valuenow="76"/)
  expect(markup).not.toContain('全局无聊值')
})

test('活动私聊厌倦值和最近解闷记录使用同一面板', () => {
  const markup = renderToStaticMarkup(<StatusView status={{ ...status, overview: { ...status.overview,
    vital_signs: { active_weariness: 0.8,
      active_weariness_high: true, active_weariness_scope: 'private', global_boredom: 0,
      last_boredom_relief: '回看旧记忆 · 刚刚' },
  } }} />)
  expect(markup).toContain('已关闭')
  expect(markup).toContain('偏高')
  expect(markup).toContain('当前会话厌倦值 · 私聊')
  expect(markup).toContain('最近解闷：回看旧记忆 · 刚刚')
  expect(markup).toMatch(/class="monitor-meter" role="progressbar" aria-label="全局无聊值" aria-valuenow="0"/)
})

test('心流显示百分比和兴致状态，关闭时省去进度条', () => {
  const render = (flow_level: number | null, flow_high: boolean) => renderToStaticMarkup(<StatusView status={{
    ...status, overview: { ...status.overview, vital_signs: { flow_level, flow_high, expression_pace: 0.78 } },
  }} />)
  expect(render(0.82, true)).toMatch(/data-tone="ok">聊得兴起<\/span>/)
  expect(render(0.82, true)).toContain('aria-label="当前兴致（心流）" aria-valuenow="82"')
  expect(render(0.82, true)).toContain('防抖与打字时长 0.78 倍')
  expect(render(0, false)).toContain('aria-label="当前兴致（心流）" aria-valuenow="0"')
  expect(render(null, false)).toMatch(/当前兴致（心流）<\/strong><span[^>]*>已关闭<\/span>/)
  expect(render(null, false)).not.toContain('aria-label="当前兴致（心流）"')
})

test('观察状态严格读取旧版四接口，局部失败不吞权限错误', async () => {
  const fetch = vi.fn().mockImplementation(async (path: string) => {
    if (path === '/api/overview') return Response.json(status.overview)
    if (path.includes('limit=12')) return Response.json({ detail: '合成后台繁忙' }, { status: 503 })
    return Response.json({ records: [] })
  })
  vi.stubGlobal('fetch', fetch)
  const result = await readMonitorStatus(new AbortController().signal)
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    '/api/overview', '/api/timeline?hours=72&limit=10&types=hormone_triggered%2Cjudgment',
    '/api/timeline?hours=24&limit=12', '/api/timeline?hours=720&limit=6&types=persona_changed%2Cidentity_changed',
  ])
  expect(result.feeds[1].error).toBe('合成后台繁忙')
  fetch.mockImplementation(async () => Response.json({ detail: '撤权' }, { status: 403 }))
  await expect(readMonitorStatus(new AbortController().signal)).rejects.toMatchObject({ status: 403 })
})

test('日志请求使用真实筛选并按完整筛选隔离缓存，拒绝保留旧数据', async () => {
  const client = createConsoleQueryClient()
  const filter = { ...initialIssueFilter, hours: 168 as const, level: 'warn' as const, source: 'startup' as const }
  const fetch = vi.fn().mockResolvedValue(Response.json({ enabled: true, items: [issue] }))
  vi.stubGlobal('fetch', fetch)
  await client.fetchQuery({ queryKey: monitorKeys.logs(filter), queryFn: ({ signal }) => readIssues(filter, signal) })
  expect(fetch.mock.calls[0][0]).toBe('/api/monitor/issues?hours=168&level=warn&source=startup')
  expect(client.getQueryData(monitorKeys.logs(initialIssueFilter))).toBeUndefined()
  fetch.mockResolvedValue(Response.json({ detail: '合成拒绝' }, { status: 403 }))
  await expect(client.fetchQuery({ queryKey: monitorKeys.logs(filter), staleTime: 0,
    queryFn: ({ signal }) => readIssues(filter, signal) })).rejects.toBeInstanceOf(ApiError)
  expect(client.getQueryData(monitorKeys.logs(filter))).toBeUndefined()
  client.clear()
})

test('无视取消的迟到日志结果也不能重新进入页面', async () => {
  const controller = new AbortController()
  let finish!: (response: Response) => void
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(resolve => { finish = resolve })))
  const read = readIssues(initialIssueFilter, controller.signal)
  controller.abort()
  finish(Response.json({ enabled: true, items: [issue] }))
  await expect(read).rejects.toMatchObject({ name: 'AbortError' })
})
