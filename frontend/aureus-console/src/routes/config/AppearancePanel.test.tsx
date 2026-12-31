import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, test, vi } from 'vitest'

import { initializeDensity } from '../../lib/density'
import { createConsoleQueryClient } from '../../lib/query'
import { Select } from '../../ui/Select'
import { AppearancePanel } from './AppearancePanel'

vi.mock('../../ui/Select', async importOriginal => {
  const module = await importOriginal<typeof import('../../ui/Select')>()
  return { ...module, Select: vi.fn(module.Select) }
})

afterEach(() => {
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

test('外观区提供安装入口、合法包操作与损坏原因，预览与材质管理分开', () => {
  const client = createConsoleQueryClient()
  client.setQueryData(['theme-packs'], {
    active_id: 'ceramic',
    packs: [{ id: 'builtin-warm-paper', name: '默认暖纸' },
      { id: 'ceramic', name: '陶瓷', version: '1.0', description: '瓷白底色。适合浅色模式。' }],
    invalid_packs: [{ id: 'invalid', directory: 'invalid', errors: ['缺少资源文件。'] }],
  })
  const markup = renderToStaticMarkup(<QueryClientProvider client={client}><AppearancePanel /></QueryClientProvider>)
  expect(markup).toContain('控制台材质包')
  const help = markup.split('id="appearance-help"')[1].split('</details>')[0]
  expect(help.split('<details')[0].match(/。/g)).toHaveLength(1)
  expect(help).toMatch(/<details(?![^>]* open)[^>]*>.*材质包说明.*瓷白底色。适合浅色模式。/)
  expect(markup).toContain('恢复默认材质')
  expect(markup).toContain('删除材质包 陶瓷')
  expect(markup).not.toContain('删除材质包 默认暖纸')
  expect(markup).toContain('缺少资源文件。')
  expect(markup).toContain('accept=".zip,application/zip"')
  expect(markup).toContain('/api/theme-packs/template.zip')
  expect(markup).not.toContain('部件与动效预览')
})

test('外观区排版密度控件保存所选值并在重新初始化后显示该值', () => {
  const dataset: Record<string, string> = {}
  const storage = new Map<string, string>()
  vi.stubGlobal('document', { documentElement: { dataset, getAttribute: () => null } })
  vi.stubGlobal('window', {
    localStorage: { getItem: (key: string) => storage.get(key) ?? null, setItem: storage.set.bind(storage) },
    addEventListener: vi.fn(),
  })
  initializeDensity()
  const client = createConsoleQueryClient()
  const panel = <QueryClientProvider client={client}><AppearancePanel /></QueryClientProvider>
  const markup = renderToStaticMarkup(panel)
  expect(markup).toContain('>排版密度</label>')
  expect(markup).toContain('<option value="comfortable" selected="">舒适</option>')

  const control = vi.mocked(Select).mock.calls[0][0]
  expect(control.value).toBe('comfortable')
  control.onChange!({ currentTarget: { value: 'spacious' } } as Parameters<NonNullable<typeof control.onChange>>[0])
  expect(dataset.density).toBe('spacious')
  expect(storage.get('aureus-density')).toBe('spacious')
  delete dataset.density
  initializeDensity()
  expect(renderToStaticMarkup(panel)).toContain('<option value="spacious" selected="">宽松</option>')
})
