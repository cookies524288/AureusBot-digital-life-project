import { expect, test } from 'vitest'

import { PluginRegistry } from './registries'

test('route and navigation registration stays in one plugin namespace', () => {
  const registry = new PluginRegistry()
  const route = { pluginId: 'demo', id: 'route', path: '/extensions/demo/home', component: () => null }
  const nav = { pluginId: 'demo', id: 'navigation', href: route.path, label: '示例' }
  for (const path of ['/monitor/logs', '/memory/inspection']) {
    expect(() => registry.register('demo', 'routes', { ...route, path })).toThrow(`不能覆盖核心路由：${path}`)
  }
  for (const path of ['/', '/auth', '/overview', '/chat', '/plugins', '/extensions/other', '/extensions/demo-other/home']) {
    expect(() => registry.register('demo', 'routes', { ...route, path })).toThrow()
    expect(() => registry.register('demo', 'navigation', { ...nav, href: path })).toThrow()
  }
  registry.register('demo', 'routes', route)
  registry.register('demo', 'navigation', nav)
  expect(() => registry.register('demo', 'routes', { ...route, id: 'another' })).toThrow('重复')
  expect(() => registry.register('demo', 'navigation', { ...nav, id: 'another' })).toThrow('重复')
  registry.removePlugin('demo')
  expect(registry.snapshot().routes).toEqual([])
  expect(registry.snapshot().navigation).toEqual([])
})

test('panel, settings and command registrations reject duplicate or foreign ownership', () => {
  const registry = new PluginRegistry()
  const panel = { pluginId: 'demo', id: 'panel', slot: 'plugins', component: () => null }
  const settings = { pluginId: 'demo', id: 'settings', label: '示例设置', component: () => null }
  const command = { pluginId: 'demo', id: 'command', label: '示例命令', run: () => undefined }

  registry.register('demo', 'panels', panel)
  registry.register('demo', 'settings', settings)
  registry.register('demo', 'commands', command)
  expect(registry.snapshot().panels).toHaveLength(1)
  expect(registry.snapshot().settings).toHaveLength(1)
  expect(registry.snapshot().commands).toHaveLength(1)

  expect(() => registry.register('demo', 'panels', { ...panel, pluginId: 'other' }))
    .toThrow('扩展所属插件不匹配。')
  expect(() => registry.register('demo', 'panels', { ...panel, id: 'panel' }))
    .toThrow('重复的插件扩展 ID')
  expect(() => registry.register('demo', 'settings', { ...settings, id: 'settings' }))
    .toThrow('重复的插件扩展 ID')
  expect(() => registry.register('demo', 'commands', { ...command, id: 'command' }))
    .toThrow('重复的插件扩展 ID')

  registry.removePlugin('demo')
  expect(registry.snapshot().panels).toEqual([])
  expect(registry.snapshot().settings).toEqual([])
  expect(registry.snapshot().commands).toEqual([])
})
