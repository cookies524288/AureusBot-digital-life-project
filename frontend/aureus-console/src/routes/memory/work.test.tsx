import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

import { queryKeys } from '../../lib/query'
import { auditPageSize } from './audit-data'
import { HistoryControls, HistoryOverview, MemoryHistory } from './backfill'
import { changeHistory, pageHistory, previewHistory, readHistory, type HistoryJob, type HistoryPlan } from './backfill-data'
import { profileTime } from './profile-data'
import { memoryLabel, sourceKey, textMemoryKey, type TextMemory } from './text-data'
import { TextEditor } from './text-editor'
import { MemoryWork, readWork, resumeWork, WorkList } from './work'

type WorkPage = Awaited<ReturnType<typeof readWork>>
const row: WorkPage['rows'][number] = {
  key: 'a'.repeat(64), revision: 9, state: 'paused', stage: 'pending', scope: 'QQ 群聊 · 合成会话',
  lane: 'new', start: 36, end: 72, attempts: 2, accepted_count: 0, pending_count: 1, reason: 'format',
  field: 'facts', next_check: null, updated_at: '2026-09-01T08:00:00Z', purpose: 'summary', can_resume: true,
}
const page: WorkPage = {
  total: 14, pending_count: 3, paused_count: 1, accepted_count: 8, completed_count: 2,
  oldest_eligible_at: null, last_success_at: null, rows: [row], status: '今日可选预算已用完', person_status: null,
}

afterEach(() => { vi.unstubAllGlobals() })

function render(data?: WorkPage) {
  const client = new QueryClient()
  if (data) client.setQueryData([...queryKeys.memoryFlow, 'work', '', 0], data)
  return renderToStaticMarkup(<QueryClientProvider client={client}><WorkList /></QueryClientProvider>)
}

it('折叠时无需查询服务，加载时不把未知数量写成零', () => {
  const html = renderToStaticMarkup(<MemoryWork />)
  expect(html).toContain('会话整理进度')
  expect(html).not.toContain('刷新进度')
  expect(render()).toContain('数量暂未确定')
  expect(render({ ...page, total: 0, rows: [] })).toContain('没有符合条件的整理任务')
})

it('显示经授权的范围、失败位置、真实状态和页数，仅可维护的任务有确认入口', () => {
  const html = render(page)
  for (const text of [row.scope, '37–72', '已尝试 2 次', '已暂停', '输出格式有误（facts）', '核对并继续',
    '待处理 3 项', '写入 8 项事实', '今日可选预算已用完', '整理任务分页']) expect(html).toContain(text)
  expect(html).not.toContain(row.key)
  expect(render({ ...page, rows: [{ ...row, can_resume: false }] })).not.toContain('核对并继续')
  const person = render({ ...page, rows: [{ ...row, purpose: 'person' }], person_status: '等待空闲' })
  expect(person).toContain('回复后提取 · 等待空闲')
  expect(person).toContain('QQ 群聊 · 合成会话 · 回复后提取')
  const blocked = render({ ...page, rows: [{ ...row, reason: 'no_summarizer', field: '' }] })
  expect(blocked).toContain('语义去重需要启用总结器官')
})

it('分页携带筛选条件，续跑必须绑定版本并核对回执', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json({ key: row.key, state: 'pending', revision: 10 }))
    .mockResolvedValueOnce(Response.json({ key: row.key, state: 'pending', revision: 9 }))
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  await readWork(1, 'paused', signal)
  expect(fetch.mock.calls[0][0]).toBe(`/api/resources/memory/work?offset=${auditPageSize}&limit=${auditPageSize}&state=paused&include_stages=true`)
  await resumeWork(row, signal)
  expect(fetch.mock.calls[1][0]).toBe(`/api/resources/memory/work/${row.key}/resume`)
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ revision: 9, reviewed: true })
  await expect(resumeWork(row, signal)).rejects.toThrow('有效的整理回执')
})

it('过期和网络失败均不自动重发', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: '任务已更新' }, { status: 409 }))
    .mockRejectedValueOnce(new TypeError('offline'))
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  await expect(resumeWork(row, signal)).rejects.toThrow('任务已更新')
  await expect(resumeWork(row, signal)).rejects.toThrow('连不上')
  expect(fetch).toHaveBeenCalledTimes(2)
})

const plan: HistoryPlan = {
  mode: 'priority', reference: 'a'.repeat(32), offset: 0, total: 21, eligible: 42, excluded: 3, windows: 27,
  input_chars: 724, estimated_cost: null, output_limit: null,
  bounds: [{ conversation: '合成群一', start: 3, end: 7, eligible: 2 }],
}
const job: HistoryJob = {
  mode: plan.mode, key: 'b'.repeat(32), revision: 8, state: 'paused', processed: 2, outstanding: 40, excluded: 3,
  windows: plan.windows, created_at: row.updated_at, updated_at: row.updated_at,
}

it('阶段统计区分消息、窗口、事实和未知值', () => {
  const html = render({ ...page, stages: {
    eligible: null, reserved: 2, accepted: 6, rejected: 1, held: 3, disabled: 5, recallable: 0,
  } })
  for (const text of ['可整理原件 未知', '已预留 2 个窗口', '累计接纳 6 项事实', '当前可召回 0 项',
    '已停用 5 项', '本次未通过 1 个窗口', '暂停或部分写入 3 个窗口']) expect(html).toContain(text)
})

it('历史整理默认折叠，允许查看时可核对和取消暂停任务，继续取决于当前权限', () => {
  const closed = renderToStaticMarkup(<MemoryHistory />)
  expect(closed).not.toContain('刷新历史进度')
  function controls(can_preview: boolean, can_start: boolean) {
    const history = { can_preview, can_start, jobs: [job], conversations: [] }
    const client = new QueryClient()
    client.setQueryData([...queryKeys.memoryFlow, 'history'], { ...page, history })
    return renderToStaticMarkup(<QueryClientProvider client={client}><HistoryControls /></QueryClientProvider>)
  }
  expect(controls(false, false)).not.toContain('预览范围')
  const readOnly = controls(true, false)
  for (const text of ['已暂停', '已处理 2 条', '剩余 40 条', '取消任务', '预览范围', '优先消息',
    '当前不能启动或继续历史任务', '指定范围', '全部剩余消息', '不会启动任务或调用模型',
    '数量只含当前可见范围', '作用于整个已确认任务']) expect(readOnly).toContain(text)
  expect(readOnly).not.toContain('继续整理')
  expect(readOnly).not.toContain(job.key)
  expect(controls(true, true)).toContain('继续整理')
})

it('预览按全部范围核对数量和估价，空值与零分开', () => {
  function summary(data: HistoryPlan, enabled = true) {
    return renderToStaticMarkup(<HistoryOverview plan={data} enabled={enabled} pending={false} move={vi.fn()} start={vi.fn()} />)
  }
  for (const text of ['可整理 42 条', '排除 3 条', '27 个窗口', '合成群一', '序号 4–7', '历史范围分页',
    '提取费用估算 未知', '消耗模型预算', '核对并开始整理']) expect(summary(plan)).toContain(text)
  const free = summary({ ...plan, estimated_cost: 0, output_limit: 512 })
  expect(free).toContain('¥0')
  expect(free).toContain('上限 512 个词元')
  expect(summary(plan, false)).not.toContain('核对并开始整理')
  expect(summary({ ...plan, eligible: 0, bounds: [], total: 0 })).toContain('没有符合条件的历史消息')
})

it('预览翻页只传原引用及偏移，启动独立确认全量，不重复预览', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json(plan))
    .mockResolvedValueOnce(Response.json({ offset: 20, reference: plan.reference, bounds: [] }))
    .mockResolvedValueOnce(Response.json(job))
    .mockResolvedValueOnce(Response.json({ ...job, state: 'cancelled', revision: 9 }))
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  await readHistory(signal)
  expect(fetch.mock.calls[0][0]).toBe('/api/resources/memory/work?limit=1&include_history=true')
  const initial = await previewHistory({ mode: 'priority' }, signal)
  const next = await pageHistory(initial, 2, signal)
  expect(next).toEqual({ ...plan, offset: 20, bounds: [] })
  const receipt = await changeHistory({ action: 'start', plan: next }, signal)
  await changeHistory({ action: 'cancel', job: receipt }, signal)
  expect(fetch.mock.calls.slice(1).map(([url, init]) => [url.split('/backfill/')[1], JSON.parse(init.body)])).toEqual([
    ['preview', { mode: 'priority' }], ['preview', { reference: plan.reference, offset: 20 }],
    ['start', { reference: plan.reference, confirmed_count: 42 }], [job.key + '/cancel', { revision: 8 }],
  ])
})

it('拒绝无条件指定范围和错误日期，过期、网络失败和回执版本冲突不自动重发', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({detail: '范围已变更'}, {status: 409}))
    .mockRejectedValueOnce(new TypeError('offline')).mockResolvedValueOnce(Response.json(job))
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  await expect(previewHistory({ mode: 'selected', person: '  ' }, signal)).rejects.toThrow('至少指定')
  await expect(previewHistory({ mode: 'selected', from_date: '2026-01-01', before_date: '2026-01-01' }, signal)).rejects.toThrow('须晚于')
  await expect(changeHistory({ action: 'start', plan }, signal)).rejects.toThrow('范围已变更')
  await expect(changeHistory({ action: 'start', plan }, signal)).rejects.toThrow('连不上')
  await expect(changeHistory({ action: 'resume', job }, signal)).rejects.toThrow('有效的操作回执')
  expect(fetch).toHaveBeenCalledTimes(3)
})

it('事实详情区分观察、整理和可用状态，只显示有效组的消息定位', () => {
  const client = new QueryClient()
  const source = { instance: 'aureus', role: 'memory', table: 'summary_facts', key: [9] }
  const item: TextMemory = {
    kind: 'summary', entry_id: 9, labels: ['fact_claims'], source, text: '合成事实',
    status: 'active', is_recallable: false, is_enabled: false, is_removed: false,
  }
  const observed = '2026-01-01T00:00:00Z', processed = '2026-01-03T01:00:00Z'
  const evidence = { kind: 'platform_message', reference: '消息编号', source: null, status: null }
  const supports: TextMemory['supports'] = [
    { origin: 'person', observed_at: observed, recorded_at: processed, status: 'active', evidence: [evidence] },
    { origin: 'summary', observed_at: null, recorded_at: processed, status: 'missing',
      evidence: [{ ...evidence, reference: '过期定位' }] },
  ]
  client.setQueryData([...textMemoryKey, 'fact', sourceKey(source)], { ...item, supports, evidence: [evidence] })
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <TextEditor action="detail" item={item} changed={vi.fn()} close={vi.fn()} remove={vi.fn()} />
  </QueryClientProvider>)
  for (const label of ['已停用', '未参与召回', '当前有效 1 / 2', '回复后提取', '会话整理', '来源已失效', '观察时间',
    '整理时间', profileTime(observed), profileTime(processed), '未知', '编辑', '纠错历史', '永久移除']) expect(html).toContain(label)
  expect(html).not.toContain('过期定位')
  expect(html.match(/消息编号/g)).toHaveLength(1)
})

it('复核后的事实显示更正区间、疑似重复与争议，过时字段不沿用', () => {
  const source = { instance: 'aureus', role: 'memory', table: 'summary_facts', key: [9] }
  const item: TextMemory = {
    kind: 'summary', entry_id: 9, labels: ['fact_claims'], source, text: '合成事实',
    status: 'active', is_recallable: true, is_enabled: true, is_removed: false,
  }
  function detail(fields: Partial<TextMemory>) {
    const client = new QueryClient()
    client.setQueryData([...textMemoryKey, 'fact', sourceKey(source)], { ...item, ...fields, is_recallable: false })
    return renderToStaticMarkup(<QueryClientProvider client={client}>
      <TextEditor action="detail" item={item} changed={vi.fn()} close={vi.fn()} remove={vi.fn()} />
    </QueryClientProvider>)
  }
  const start = '2026-01-01T00:00:00Z', end = '2026-01-03T01:00:00Z'
  const history = detail({ status: 'superseded', superseded_by: 10, valid_from: start, valid_to: end })
  for (const text of ['已更正', '更正为', '#10', '生效时间', '结束时间', profileTime(start), profileTime(end)]) {
    expect(history).toContain(text)
  }
  const disputed = detail({ status: 'conflicted', possible_duplicates: [14, 27] })
  for (const text of ['存在争议', '核实前不作为当前事实使用', '未参与召回', '疑似重复', '#14、#27']) {
    expect(disputed).toContain(text)
  }
  expect(disputed).not.toContain('更正为')
})

it('会话事件区分原件时间范围和整理时间，与导入经历和亲历事件保持分开', () => {
  const start = '2026-01-01T00:00:00Z', end = '2026-01-03T01:00:00Z', processed = '2026-02-04T13:00:00Z'
  const item: TextMemory = {
    kind: 'summary_delta', entry_id: 9, labels: ['episodes'], text: '合成事件',
    source: { instance: 'aureus', role: 'memory', table: 'summary_deltas', key: [9] },
    recorded_at: start, valid_from: start, valid_to: end, received_at: processed,
    evidence: [{ kind: 'platform_message', reference: '合成定位' }],
    status: 'active', is_recallable: true, is_enabled: true, is_removed: false,
  }
  expect(memoryLabel({ ...item, kind: 'history' })).toBe('导入经历')
  expect(memoryLabel({ ...item, kind: 'live', lived_episode: true })).toBe('亲历事件')
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <TextEditor action="detail" item={item} changed={vi.fn()} close={vi.fn()} remove={vi.fn()} />
  </QueryClientProvider>)
  for (const text of ['会话事件', '首条消息时间', '末条消息时间', '整理时间', '合成定位',
    '不能证明行动已完成', profileTime(start), profileTime(end), profileTime(processed)]) expect(html).toContain(text)
  expect(html).not.toContain('生效时间')
})
