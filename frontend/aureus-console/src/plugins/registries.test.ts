import { expect, test } from 'vitest'

import { PluginRegistry } from './registries'

test('route and navigation registration stays in one plugin namespace', () => {
  const registry = new PluginRegistry()
  const route = { pluginId: 'demo', id: 'route', path: '/extensions/demo/home', component: () => null }
  const nav = { pluginId: 'demo', id: 'navigation', href: route.path, label: '示例' }
  for (const path of ['/auth', '/overview', '/plugins', '/extensions/other', '/extensions/demo-other/home']) {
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
