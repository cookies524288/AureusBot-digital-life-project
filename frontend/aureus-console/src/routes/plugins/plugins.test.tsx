import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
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
  source: 'user',
  manifest,
  packageSha256: 'a'.repeat(64),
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

test('插件操作显示确认对应的包摘要并区分启停状态', () => {
  const actions = (item: LocalPluginPackage) => renderToStaticMarkup(
    <PluginListView plugins={[item]} errors={[]} onAction={() => {}} />,
  )
  expect(actions(plugin)).toContain('确认并启用')
  expect(actions(plugin)).toContain(plugin.packageSha256)
  expect(actions(plugin)).toContain('详情')
  expect(actions(plugin)).toContain('卸载')
  expect(actions({ ...plugin, trusted: true, packageChanged: false })).toContain('>启用</button>')
  expect(actions({ ...plugin, trusted: true, enabled: true })).toContain('>停用</button>')
  expect(actions({ ...plugin, compatible: false })).not.toContain('确认并启用')
  expect(actions({ ...plugin, source: 'builtin', trusted: true, enabled: true })).not.toContain('卸载')
  const userActive = renderToStaticMarkup(
    <PluginListView plugins={[{ ...plugin, trusted: true, enabled: true }]} active={[{ ...plugin, trusted: true, enabled: true }]} errors={[]} onAction={() => {}} />,
  )
  expect(userActive).toContain('>关闭扩展</button>')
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

test('先显示能做的操作，核对本地包权限，关闭界面不撤销信任', () => {
  const enabled = { ...plugin, trusted: true, packageChanged: false, enabled: true }
  const render = (item: LocalPluginPackage, active = false) => renderToStaticMarkup(
    <PluginListView plugins={[item]} errors={[]} active={active ? [item] : []} onAction={() => {}} />,
  )
  expect(render(enabled)).toContain('扩展界面未打开')
  expect(render(enabled)).toContain('>打开扩展</button>')
  expect(render(enabled, true)).toContain('保留信任和启用状态')
  expect(render({ ...enabled, enabled: false })).toContain('已停用')
  expect(render({ ...enabled, compatible: false })).toContain('版本不兼容')
  expect(render({ ...enabled, compatible: false })).not.toContain('>打开扩展</button>')
  expect(render(plugin)).toContain('原确认失效')
  expect(render(plugin)).not.toContain('>打开扩展</button>')
  const local = render({ ...plugin, packageChanged: false, manifest: { ...manifest,
    backend: { permissions: ['model', 'http:example.org', 'meme-catalog'] } } })
  expect(local).toContain('尚未信任')
  expect(local).toContain('调用模型，可能产生费用（model）')
  expect(local).toContain('联网访问 example.org（http:example.org）')
  expect(local).toContain('检查并下载公共梗词库（meme-catalog）')
})
