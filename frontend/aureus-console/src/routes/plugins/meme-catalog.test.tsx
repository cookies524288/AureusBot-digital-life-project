import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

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
  expect(installed).toContain('开关条件已满足')
  expect(installed).toContain('手动下载或更新也会联网')
  client.setQueryData(lookup, { config: { heartbeat: { chat_meme_lookup_enabled: true } },
    pending_runtime: { 'heartbeat.chat_meme_lookup_enabled': false } })
  expect(render()).toContain('运行中已关')
  expect(render()).toContain('需开启通用查询和上游词库')
  expect(installed).toContain('旧版本')
  expect(installed).toContain('上游测试源')
  expect(installed).toContain('立即更新')
  expect(installed).toContain('role="alert">上游超时')
  client.clear()
})
