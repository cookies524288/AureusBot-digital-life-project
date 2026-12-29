import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { ApiError } from '../../lib/api'
import * as auth from '../../lib/auth'
import { createConsoleQueryClient } from '../../lib/query'
import { initialIssueFilter, issueNotices, monitorKeys, readIssues, readMonitorFeed, readMonitorOverview,
  readPseudoCli, readRequestImage, statusFeeds, type Issue, type MonitorOverview } from './monitor-data'
import { IssueCard, OverviewCards } from './monitor-view'
import { monitorDestination } from './paths'

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const issue: Issue = {
  key: 'synthetic', title: '合成投递失败', level: 'error', source: 'channel', category: '投递失败',
  impact: '可能延迟', suggestion: '检查通道', module: 'safe.module', function: 'send', count: 3,
  first_seen: '2026-11-30T00:00:00Z', last_seen: '2026-11-30T01:00:00Z', samples: ['原始私有异常不显示'],
}
const overview: MonitorOverview = {
  memos_max_items: 20, memos_over_capacity: false,
  thinking: false, maintenance_paused: false, current_task: '', energy_level: 0, energy_tier: '', state_text: '第一行\n\n第二行',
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
  expect(markup).toContain('role="article"')
  expect(markup).toContain('data-level="error"')
  for (const value of ['合成投递失败', '错误', '通道', '3 次', '可能延迟', '检查通道', '投递失败', 'safe.module', 'send']) {
    expect(markup).toContain(value)
  }
  expect(markup).not.toContain('原始私有异常')
  expect(markup.match(/<time\b/g)).toHaveLength(2)
  expect(markup).toContain('首次')
  expect(markup).toContain('最近')
  expect(markup).toMatch(/<details\b[^>]*><summary\b[^>]*>详情<\/summary>/)
})

test('同一时刻的问题只展示一次时间', () => {
  const markup = renderToStaticMarkup(<IssueCard issue={{ ...issue, count: 1, last_seen: issue.first_seen }} />)
  expect(markup.match(/<time\b/g)).toHaveLength(1)
  expect(markup).toContain('<dt>时间</dt>')
  expect(markup).not.toMatch(/首次|最近/)
})

test('未装配、空列表、不可读与截断分别显示真实状态', () => {
  const base = { enabled: true, items: [], truncated: false, log_readable: true }
  expect(issueNotices({ ...base, enabled: false })).toBe('日志未接入。')
  expect(issueNotices(base)).toBe('这段时间没有记录到问题。')
  expect(issueNotices({ ...base, items: [issue] })).toBe('1 组问题')
  expect(issueNotices({ ...base, log_readable: false, truncated: true })).toContain('没有可读取的日志')
  expect(issueNotices({ ...base, truncated: true })).toContain('最多 100 组')
})

test('状态展示零精力、无限精力与当前任务', () => {
  const zero = renderToStaticMarkup(<OverviewCards overview={overview} />)
  expect(zero).toContain('aria-label="精力"')
  expect(zero).not.toContain('无档位')
  expect(zero).toContain('0%')
  expect(zero).not.toMatch(/当前任务|待机/)
  expect(zero).toContain('第一行')
  expect(zero).toContain('第二行')
  const unlimited = renderToStaticMarkup(<OverviewCards overview={{ ...overview,
    thinking: true, current_task: '合成任务', energy_level: null, energy_tier: '不限' }} />)
  expect(unlimited).toContain('不限')
  expect(unlimited).not.toContain('不限档')
  expect(unlimited).toContain('正在想')
  expect(unlimited).toMatch(/当前任务.*合成任务/s)
  expect(unlimited).not.toContain('暂未提供身体信号曲线')
  const paused = renderToStaticMarkup(<OverviewCards overview={{ ...overview, maintenance_paused: true }} />)
  expect(paused).toContain('维护暂停中')
  expect(paused).not.toContain('当前任务')
})

test.each(['   ', '待机', ' 待机 '])('省略空闲任务占位行 %s', current_task => {
  const markup = renderToStaticMarkup(<OverviewCards overview={{ ...overview, current_task }} />)
  expect(markup).not.toContain('当前任务')
  expect(markup).toContain('空闲')
})

test('观察页只过滤重复读数，保留有效信心、差异和异常', () => {
  const render = (state_text: string) => renderToStaticMarkup(<OverviewCards overview={{ ...overview,
    energy_tier: '节省', state_text }} />)
  const idle = render('我现在待机中。\n精力 0%（节省档），信心 回复：没有数据')
  expect(idle).not.toMatch(/状态摘要|待机|信心/)
  expect(idle).toContain('节省档')
  const readings = ['我现在在待机。但有障碍：精力低电量。', '精力 0%（节省档），信心 回复：0%',
    '精力 10%（节省档）', '精力 状态读取失败。']
  const html = render(readings.join('\n'))
  expect(html).toContain('状态摘要')
  expect(html).not.toContain('精力 0%（节省档）')
  for (const line of [readings[0], '信心 回复：0%', readings[2], readings[3]]) expect(html).toContain(line)
})

test('剩余读数和最近活动只出现在状态摘要内', () => {
  const lines = ['疲劳 0%，全局无聊值 68%', '当前兴致（心流）已关闭', '最近解闷：翻阅收件箱 · 刚刚']
  const markup = renderToStaticMarkup(<OverviewCards overview={{ ...overview, state_text: lines.join('\n') }} />)
  const summary = markup.split('aria-label="状态摘要"')[1]?.split('</article>')[0]
  for (const line of lines) {
    expect(summary).toContain(line)
    expect(markup.split(line)).toHaveLength(2)
  }
  expect(markup).not.toContain('生命节律与活力')
})

test('备忘录展示条数、更新时间和规范的操作按钮', () => {
  const empty = renderToStaticMarkup(<OverviewCards overview={overview} />)
  expect(empty).toContain('还没有记下备忘录')
  expect(empty).toContain('aria-label="新增备忘录"')
  const memos = [
    { id: 1, revision: 1, content: '整理插件文档', created_at: '2026-12-23T00:00:00Z', updated_at: '2026-12-23T01:00:00Z' },
    { id: 2, revision: 2, content: '跟进测试修复', created_at: '2026-12-23T00:10:00Z', updated_at: '2026-12-23T02:00:00Z' },
  ]
  const markup = renderToStaticMarkup(<OverviewCards overview={{ ...overview, memos, memos_enabled: true }} />)
  expect(markup).toContain('aria-label="备忘录"')
  expect(markup).toContain('>2 / 20</span>')
  expect(markup).toContain('整理插件文档')
  expect(markup).toContain('跟进测试修复')
  expect(markup).toContain('aria-label="编辑备忘录 #1"')
  expect(markup).toContain('aria-label="删除备忘录 #1"')
  expect(markup).toContain('更新于')
  const disabled = renderToStaticMarkup(<OverviewCards overview={{ ...overview, memos: [], memos_enabled: false }} />)
  expect(disabled).toContain('备忘录当前未开启')
  expect(disabled).not.toContain('aria-label="新增备忘录"')
})

test('观察状态严格读取旧版四接口，局部失败不吞权限错误', async () => {
  const fetch = vi.fn().mockImplementation(async (path: string) => {
    if (path === '/api/overview') return Response.json(overview)
    if (path.includes('limit=12')) return Response.json({ detail: '合成后台繁忙' }, { status: 503 })
    return Response.json({ records: [] })
  })
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  expect(await readMonitorOverview(signal)).toEqual(overview)
  const results = await Promise.allSettled(statusFeeds.map(feed => readMonitorFeed(feed, signal)))
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    '/api/overview', '/api/timeline?hours=72&limit=10&types=hormone_triggered%2Cjudgment',
    '/api/timeline?hours=24&limit=12', '/api/timeline?hours=720&limit=6&types=persona_changed%2Cidentity_changed',
  ])
  expect(results.map(result => result.status)).toEqual(['fulfilled', 'rejected', 'fulfilled'])
  expect(results[1]).toMatchObject({ reason: { message: '合成后台繁忙' } })
  fetch.mockImplementation(async () => Response.json({ detail: '撤权' }, { status: 403 }))
  await expect(readMonitorFeed(statusFeeds[1], signal)).rejects.toMatchObject({ status: 403 })
  await expect(readMonitorOverview(signal)).rejects.toMatchObject({ status: 403 })
})

test('伪 CLI 首次断连后只重读一次快照，保留模型请求原文', async () => {
  vi.useFakeTimers()
  const snapshot = { model_context_text: '精选消息\n[12-21 10:23] 合成正文' }
  const fetch = vi.fn().mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(Response.json(snapshot))
  vi.stubGlobal('fetch', fetch)
  const result = expect(readPseudoCli(new AbortController().signal)).resolves.toEqual(snapshot)
  await vi.advanceTimersByTimeAsync(0)
  expect(fetch).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(1000)
  await result
  expect(fetch.mock.calls.map(([path]) => path)).toEqual(Array(2).fill('/api/monitor/pseudo-cli?include_memory=false'))
})

test.each([0, 401, 403, 503])('伪 CLI 持续失败时只重读一次网络错误，保留最终错误 %i', async status => {
  vi.useFakeTimers()
  const fetch = vi.fn().mockImplementation(async () => {
    if (!status) throw new TypeError('Failed to fetch')
    return Response.json({ detail: '合成故障' }, { status })
  })
  vi.stubGlobal('fetch', fetch)
  const result = expect(readPseudoCli(new AbortController().signal)).rejects.toMatchObject({ status })
  await vi.advanceTimersByTimeAsync(1000)
  await result
  expect(fetch).toHaveBeenCalledTimes(status ? 1 : 2)
})

test.each(['取消', '会话变更'])('伪 CLI 等待重读期间%s不会再次请求', async reason => {
  vi.useFakeTimers()
  const controller = new AbortController()
  const fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
  vi.stubGlobal('fetch', fetch)
  const result = expect(readPseudoCli(controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
  await vi.advanceTimersByTimeAsync(0)
  if (reason === '取消') controller.abort()
  else vi.spyOn(auth, 'getAuth').mockReturnValue({ mode: 'login' })
  await vi.advanceTimersByTimeAsync(1000)
  await result
  expect(fetch).toHaveBeenCalledTimes(1)
})

test('伪 CLI 丢弃取消后仍然返回的上下文', async () => {
  const controller = new AbortController()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ model_context_text: '旧请求' })))
  const result = readPseudoCli(controller.signal)
  controller.abort()
  await expect(result).rejects.toMatchObject({ name: 'AbortError' })
})

test.each(['完成', '取消', '会话变更', '过期'])('请求图片校验当前会话和有效引用，处理%s', async state => {
  const controller = new AbortController()
  const file = new Blob(['合成图片'], { type: 'image/png' })
  const fetch = vi.fn().mockResolvedValue(state === '过期' ? new Response(null, { status: 404 }) : new Response(file))
  vi.stubGlobal('fetch', fetch)
  const result = readRequestImage('fake/ref?', controller.signal)
  if (state === '取消') controller.abort()
  if (state === '会话变更') vi.spyOn(auth, 'getAuth').mockReturnValue({ mode: 'login' })
  expect(fetch).toHaveBeenCalledWith('/api/monitor/pseudo-cli/images/fake%2Fref%3F', expect.objectContaining({
    signal: controller.signal, credentials: 'same-origin', cache: 'no-store',
  }))
  if (state === '完成') expect(await (await result).text()).toBe('合成图片')
  else if (state === '过期') await expect(result).rejects.toMatchObject({ status: 404 })
  else await expect(result).rejects.toMatchObject({ name: 'AbortError' })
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

test('维护暂停立即隐藏旧任务，恢复后显示当前状态', () => {
  const paused = renderToStaticMarkup(<OverviewCards overview={{ ...overview, maintenance_paused: true,
    thinking: true, current_task: '已被取消的任务' }} />)
  expect(paused).toContain('维护暂停中')
  expect(paused).not.toMatch(/当前任务|已被取消的任务/)
  expect(paused).not.toContain('已关机')
  expect(renderToStaticMarkup(<OverviewCards overview={overview} />)).toContain('空闲')
  expect(renderToStaticMarkup(<OverviewCards overview={{ ...overview, current_task: '待机检查' }} />)).toMatch(/当前任务.*待机检查/s)
})
