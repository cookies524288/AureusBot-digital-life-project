import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

import { queryKeys } from '../../lib/query'
import { auditPageSize } from './audit-data'
import { MemoryWork, readWork, resumeWork, WorkList } from './work'

type WorkPage = Awaited<ReturnType<typeof readWork>>
const row: WorkPage['rows'][number] = {
  key: 'a'.repeat(64), revision: 9, state: 'paused', stage: 'pending', scope: 'QQ 群聊 · 合成会话',
  lane: 'new', start: 36, end: 72, attempts: 2, accepted_count: 0, pending_count: 1, reason: 'format',
  field: 'facts', next_check: null, updated_at: '2026-09-01T08:00:00Z', purpose: 'summary', can_resume: true,
}
const page: WorkPage = {
  total: 14, pending_count: 3, paused_count: 1, accepted_count: 8, completed_count: 2,
  oldest_eligible_at: null, last_success_at: null, rows: [row], status: '今日可选预算已用完',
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
})

it('分页携带筛选条件，续跑必须绑定版本并核对回执', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(page))
    .mockResolvedValueOnce(Response.json({ key: row.key, state: 'pending', revision: 10 }))
    .mockResolvedValueOnce(Response.json({ key: row.key, state: 'pending', revision: 9 }))
  vi.stubGlobal('fetch', fetch)
  const { signal } = new AbortController()
  await readWork(1, 'paused', signal)
  expect(fetch.mock.calls[0][0]).toBe(`/api/resources/memory/work?offset=${auditPageSize}&limit=${auditPageSize}&state=paused`)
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
