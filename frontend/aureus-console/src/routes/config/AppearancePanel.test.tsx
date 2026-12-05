import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { createConsoleQueryClient } from '../../lib/query'
import { AppearancePanel } from './AppearancePanel'

test('外观区提供实时预览、安装入口、合法包操作与损坏原因', () => {
  const client = createConsoleQueryClient()
  client.setQueryData(['theme-packs'], {
    active_id: 'ceramic',
    packs: [{ id: 'builtin-warm-paper', name: '默认暖纸' }, { id: 'ceramic', name: '陶瓷', version: '1.0' }],
    invalid_packs: [{ id: 'invalid', directory: 'invalid', errors: ['缺少资源文件。'] }],
  })
  const markup = renderToStaticMarkup(<QueryClientProvider client={client}><AppearancePanel /></QueryClientProvider>)
  expect(markup).toContain('控制台材质包')
  expect(markup).toContain('恢复默认材质')
  expect(markup).toContain('删除材质包 陶瓷')
  expect(markup).not.toContain('删除材质包 默认暖纸')
  expect(markup).toContain('缺少资源文件。')
  expect(markup).toContain('accept=".zip,application/zip"')
  expect(markup).toContain('/api/theme-packs/template.zip')
  expect(markup).toContain('部件与动效预览')
})
