import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import TextMemoryView from './text'
import { textCatalogKey, type TextMemory } from './text-data'

test.each([true, false])('文字记忆批选框保留移除资格和召回状态，缓存待验证为 %s', pending => {
  const first: TextMemory = {
    kind: 'history', entry_id: 1, labels: ['paragraphs'], text: '合成段落', removal_version: 'one',
    is_enabled: true, is_removed: false, is_recallable: true,
  }
  const items = [first, { ...first, entry_id: 2, is_protected: true }, { ...first, entry_id: 3, removal_version: undefined }]
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: pending ? 0 : Infinity } } })
  client.setQueryData([...textCatalogKey, { search: '', category: '', scope: 'enabled', page: 0 }], {
    enabled: true, items, total: items.length, counts: { paragraphs: items.length }, next_offset: null,
  })
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><TextMemoryView /></QueryClientProvider>)
  const commands = html.match(/<div[^>]*aria-label="文字查询操作"[^>]*>.*?<\/div>/)?.[0] ?? ''
  expect(commands).not.toContain('data-wrap')
  expect([...commands.matchAll(/<button[^>]*aria-label="([^"]+)"/g)].map(match => match[1]))
    .toEqual(['查询文字记忆', '刷新文字记忆', '重置'])
  expect(html).toMatch(/<button[^>]*aria-label="永久移除所选"[^>]*disabled=""[^>]*><span data-button-face=""><svg[^]*?<\/svg><\/span><\/button>/)
  expect(html).toContain('>已选 0 条<')
  const checks = html.match(/<input[^>]*aria-label="选择第 \d+ 条记忆"[^>]*>/g) ?? []
  expect(checks).toHaveLength(items.length)
  checks.forEach((check, index) => {
    expect(check).toContain('type="checkbox"')
    expect(check).toContain('aria-description="选中后可核对并批量永久移除"')
    expect(check).not.toContain('checked=""')
    expect(check.includes('disabled=""')).toBe(pending || index > 0)
  })
  expect(html.match(/role="switch"[^>]*checked=""/g)).toHaveLength(items.length)
})
