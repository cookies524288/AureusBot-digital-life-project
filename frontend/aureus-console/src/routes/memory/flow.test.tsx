import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

import { queryKeys } from '../../lib/query'
import { readFlow, type FlowPage } from './audit-data'
import MemoryFlowView from './flow'

const filters = { conversation: '', type: '', start: '', end: '' } as const
const conversation = '合成会话 & 群聊 + 1'
const page: FlowPage = {
  enabled: true, total: 1, next_offset: null, conversations: [conversation], start: null, end: null,
  items: [{ event_type: 'delete_executed', summary: '审核通过\n' + '合成理由'.repeat(20) + '详情结尾',
    recorded_at: null, conversations: [], source: null }],
}

afterEach(() => vi.unstubAllGlobals())

function render(data: FlowPage) {
  const client = new QueryClient()
  client.setQueryData([...queryKeys.memoryFlow, filters, 0], data)
  return renderToStaticMarkup(<QueryClientProvider client={client}><MemoryFlowView /></QueryClientProvider>)
}

it('记忆流只展示关键事件、摘要和独立于当前页的聊天流选项', () => {
  const html = render(page)
  for (const text of ['全部关键事件', '合成会话', '审核通过 合成理由', '…', '时间未记录', '删除操作执行']) {
    expect(html).toContain(text)
  }
  for (const text of ['详情结尾', '画像更新', '画像快照', '会话整理进度', '整理历史消息', '图片工作与历史处理']) {
    expect(html).not.toContain(text)
  }
})

it.each(['', '删除操作执行'])('摘要为「%s」时用类型作为唯一可点击标题', summary => {
  const html = render({ ...page, items: [{ ...page.items[0], summary }] })
  expect(html).toContain('aria-label="删除操作执行"')
  expect(html.match(/>删除操作执行</g)).toHaveLength(2) // One filter option and one row label.
})

it('初次读取、快捷筛选和固定时段翻页都只请求关键事件，不读取整理任务', async () => {
  const signal = new AbortController().signal
  const fetcher = vi.fn().mockImplementation(() => Promise.resolve(Response.json(page)))
  vi.stubGlobal('fetch', fetcher)
  const selected = { ...filters, type: 'delete_executed', conversation } as const
  const start = '2026-12-01T00:00:00Z'
  const end = '2026-12-02T00:00:00Z'
  await readFlow(filters, 0, signal)
  await readFlow(selected, 0, signal, 24)
  await readFlow({ ...selected, start, end }, 1, signal)
  const expected = { offset: '0', limit: '12', key_only: 'true' }
  const scoped = { ...expected, event_type: selected.type, conversation }
  expect(fetcher.mock.calls.map(([url]) => {
    const request = new URL(url, 'https://console.invalid')
    expect(request.pathname).toBe('/api/resources/memory/flow')
    return Object.fromEntries(request.searchParams)
  })).toEqual([expected, { ...scoped, hours: '24' }, { ...scoped, offset: '12', start, end }])
})
