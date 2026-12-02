import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { LocalPluginPackage } from '../../plugins/loader'
import { PluginListView } from './index'

const manifest = {
  id: 'demo-card',
  name: '示例插件',
  version: '1.2.0',
  apiVersion: '1',
  compatibility: { aureus: '>=0.4 <0.5' },
  ui: { entry: './dist/index.js', host: 'react', permissions: ['console.read'] },
} as const

const plugin: LocalPluginPackage = {
  manifest,
  compatible: true,
  trusted: false,
  enabled: false,
  packageChanged: true,
}

test('只读插件清单呈现兼容、信任、启用与变更状态', () => {
  const markup = renderToStaticMarkup(<PluginListView plugins={[plugin]} errors={[]} />)

  expect(markup).toContain('示例插件')
  expect(markup).toContain('demo-card · v1.2.0')
  expect(markup).toContain('兼容')
  expect(markup).toContain('未确认')
  expect(markup).toContain('未启用')
  expect(markup).toContain('内容已变化')
  expect(markup).not.toContain('<button')
})

test('单独呈现坏清单并区分空安装列表', () => {
  const withError = renderToStaticMarkup(<PluginListView plugins={[]} errors={[{ id: 'broken', reason: '清单无效' }]} />)
  expect(withError).toContain('清单读取问题')
  expect(withError).toContain('broken')
  expect(withError).toContain('清单无效')
  expect(withError).toContain('没有可显示的插件。')

  const empty = renderToStaticMarkup(<PluginListView plugins={[]} errors={[]} />)
  expect(empty).toContain('尚未安装本地插件。')
})
