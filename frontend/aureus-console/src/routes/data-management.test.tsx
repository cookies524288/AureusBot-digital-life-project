import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { createConsoleQueryClient, queryKeys } from '../lib/query'
import type { EndpointResponse } from '../lib/typed-api'
import DataManagement from './data-management'

function render(history: EndpointResponse<'GET /api/data-management/exports'>) {
  const client = createConsoleQueryClient()
  client.setQueryData(queryKeys.dataManagement, history)
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><DataManagement /></QueryClientProvider>)
  client.clear()
  return html
}

test('导出固定配置和数据，校验前锁定导入内容，保留历史说明', () => {
  const html = render({ items: [], pending: false })
  expect(html).toContain('还没有导出记录')
  expect(html).toContain('下载后重新计时')
  expect(html).toContain('先选择数据包')
  expect(html).not.toContain('amembundle')
  const checks = html.match(/<input type="checkbox"[^>]*>/g) ?? []
  expect(checks).toHaveLength(7)
  expect(checks.filter(check => check.includes('checked='))).toHaveLength(3)
  expect(checks.filter(check => check.includes('disabled='))).toHaveLength(5)
  expect(checks[0]).toContain('配置与数据')
  expect(checks[1]).toContain('插件列表')
  expect(html).toContain('只导出插件 ID')
  expect(html).not.toContain('确认导出数据包')
})

test('待恢复状态仅禁止再次导入，历史文件仍可下载', () => {
  const html = render({ pending: true, items: [{
    id: 'abc123', filename: 'aureus.zip', size: 1024,
    created_at: '2026-12-01T00:00:00Z', expires_at: '2026-12-02T00:00:00Z',
  }] })
  expect(html).toContain('已安排导入，请重启 Aureus')
  expect(html).toContain('href="/api/data-management/exports/abc123" download')
  expect(html).toMatch(/<input[^>]*disabled=""[^>]*type="file"/)
  expect(html).not.toContain('还没有导出记录')
})
