import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { MemeCatalogSettings } from './meme-catalog'

test('词库首次安装、已下载版本及更新错误使用服务端状态', () => {
  const client = new QueryClient()
  const key = ['memes', 'catalog']
  const render = () => renderToStaticMarkup(<QueryClientProvider client={client}><MemeCatalogSettings /></QueryClientProvider>)
  const first = { enabled: false, auto_update: false, source: '上游测试源', count: 0, version: null, updated_at: null, error: null }
  client.setQueryData(key, first)
  const lookup = ['config', 'runtime']
  client.setQueryData(lookup, { config: { heartbeat: { chat_meme_lookup_enabled: true } } })
  const disabled = render()
  expect(disabled).toContain('需开启通用查询和上游词库')
  expect(disabled).toContain('href="/config?focus=heartbeat.chat_meme_lookup_enabled"')
  expect(disabled).toContain('保留已下载词条')
  expect(disabled).toContain('尚未下载')
  expect(disabled).toContain('下载词库')
  expect(disabled).toMatch(/<button[^>]+disabled/)
  client.setQueryData(key, { ...first, enabled: true, count: 1234, version: '旧版本', error: '上游超时' })
  const installed = render()
  expect(installed).toContain('/梗 词语')
  expect(installed).toContain('运行中已开')
  expect(installed).not.toMatch(/开关条件已满足|需开启通用查询和上游词库|尚未确认/)
  expect(installed).toContain('手动下载或更新也会联网')
  client.setQueryData(lookup, { config: { heartbeat: { chat_meme_lookup_enabled: true } },
    pending_runtime: { 'heartbeat.chat_meme_lookup_enabled': false } })
  expect(render()).toContain('运行中已关')
  expect(render()).toContain('需开启通用查询和上游词库')
  expect(installed).toContain('旧版本')
  expect(installed).toContain('上游测试源')
  expect(installed).toContain('立即更新')
  expect(installed).not.toMatch(/上游超时|ui-collection-feedback/)
  expect(installed).toContain('仅限获准的私聊或当前正在看的群聊')
  client.clear()
})

test('撤销授权后不再展示旧词库，保留局部重试和查询设置入口', async () => {
  const client = new QueryClient()
  const queryKey = ['memes', 'catalog']
  client.setQueryData(queryKey, { enabled: true, auto_update: true, count: 2, source: '旧词库来源' })
  const error = new ApiError(403, '词库访问已撤销')
  await expect(client.fetchQuery({ queryKey, retry: false, queryFn: async () => { throw error } })).rejects.toBe(error)
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><MemeCatalogSettings /></QueryClientProvider>)
  expect(html).not.toContain('词库访问已撤销')
  expect(html).toContain('aria-label="重试词库"')
  expect(html).toContain('href="/config?focus=heartbeat.chat_meme_lookup_enabled"')
  expect(html).not.toContain('旧词库来源')
  expect(html).not.toContain('meme-catalog-enabled')
  expect(html).not.toContain('立即更新')
  client.clear()
})

test('词库接口不可用时以中文提示并保留原始错误详情', async () => {
  const client = new QueryClient()
  const queryKey = ['memes', 'catalog']
  client.setQueryDefaults(queryKey, { retryOnMount: false })
  const error = new ApiError(404, 'Not Found')
  await expect(client.fetchQuery({ queryKey, retry: false, queryFn: async () => { throw error } })).rejects.toBe(error)
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><MemeCatalogSettings /></QueryClientProvider>)
  expect(html).not.toContain('词库状态不可用')
  expect(html).toContain('aria-label="词库状态详情"')
  expect(html).toMatch(/popover="auto"[^>]*>Not Found</)
  expect(html).toContain('aria-label="重试词库"')
  client.clear()
})
