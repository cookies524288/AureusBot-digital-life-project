import { expect, test, vi } from 'vitest'
import * as react from 'react'
import * as router from '@tanstack/react-router'
import * as query from '@tanstack/react-query'

import { createLocalPluginHosts } from './loader'
import { PluginPortalStore } from './PluginHost'
import { PluginManager } from './PluginManager'
import type { LocalPluginPackage } from './plugin-manifest'
import type { PluginContext, PluginManifest, PluginModule } from './plugin-types'
import { PluginRegistry } from './registries'

const manifest: PluginManifest = {
  id: 'demo',
  name: '合成插件',
  version: '1.0.0',
  apiVersion: '1',
  compatibility: { aureus: '*' },
  ui: { entry: './entry.js', host: 'react', permissions: [] },
}

const context: PluginContext = {
  pluginId: 'demo',
  runtime: {
    react,
    router,
    query,
  },
  api: { get: vi.fn() },
  storage: { get: vi.fn(), set: vi.fn(), remove: vi.fn() },
  i18n: { locale: 'zh-CN' },
  theme: { mode: 'light' },
  registerRoute: vi.fn(),
  registerNavItem: vi.fn(),
  registerPanel: vi.fn(),
  registerSettingsSection: vi.fn(),
  registerCommand: vi.fn(),
}

function plugin(overrides: Partial<LocalPluginPackage> = {}): LocalPluginPackage {
  return {
    manifest,
    source: 'user',
    packageSha256: 'a'.repeat(64),
    trusted: true,
    packageChanged: false,
    enabled: true,
    compatible: true,
    ...overrides,
  }
}

function manager(importModule: (entry: string) => Promise<PluginModule>, onError = vi.fn()) {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const host = createLocalPluginHosts(
    registry,
    portals,
    onError,
    async manifestValue => ({ url: `/${manifestValue.id}/snapshot/entry.js`, isCurrent: () => true }),
    importModule,
  )
  const instance = new PluginManager({
    hosts: host,
    containerFor: () => ({} as HTMLElement),
    contextFor: current => ({ ...context, pluginId: current.manifest.id }),
    onError,
  })
  return { instance, portals, onError }
}

test('只激活用户明确确认、启用、兼容且摘要未变化的包，并在复核状态变化后清理', async () => {
  const cleanup = vi.fn()
  const importModule = vi.fn(async () => ({ activate: () => cleanup, component: () => null }))
  const { instance, portals } = manager(importModule)

  await instance.synchronize([
    plugin(),
    plugin({ manifest: { ...manifest, id: 'untrusted' }, trusted: false }),
    plugin({ manifest: { ...manifest, id: 'disabled' }, enabled: false }),
    plugin({ manifest: { ...manifest, id: 'incompatible' }, compatible: false }),
    plugin({ manifest: { ...manifest, id: 'changed' }, packageChanged: true }),
  ])
  expect(importModule).toHaveBeenCalledOnce()
  expect(portals.getSnapshot()).toHaveLength(1)

  await instance.synchronize([plugin({ packageChanged: true })])
  expect(cleanup).toHaveBeenCalledOnce()
  expect(portals.getSnapshot()).toEqual([])
})

test('单插件加载错误不会阻断后续插件，且报告错误', async () => {
  const onError = vi.fn()
  let loadCount = 0
  const { instance, portals } = manager(async () => {
    loadCount += 1
    if (loadCount === 1) throw new Error('合成导入失败')
    return { activate: () => undefined, component: () => null }
  }, onError)
  const secondManifest = { ...manifest, id: 'second' }

  await expect(instance.synchronize([plugin(), plugin({ manifest: secondManifest })])).resolves.toEqual([
    { id: 'demo', reason: '合成导入失败' },
  ])
  expect(onError).toHaveBeenCalledOnce()
  expect(portals.getSnapshot()).toMatchObject([{ pluginId: 'second' }])
})

test('一个卸载清理失败不会阻断其他已加载插件的释放', async () => {
  const onError = vi.fn()
  const { instance, portals } = manager(async entry => ({
    activate: () => entry.startsWith('/demo/') ? () => { throw new Error('清理失败') } : undefined,
    component: () => null,
  }), onError)
  const secondManifest = { ...manifest, id: 'second' }

  await instance.synchronize([plugin(), plugin({ manifest: secondManifest })])
  instance.deactivateAll()

  expect(onError).toHaveBeenCalledExactlyOnceWith('demo', expect.objectContaining({ message: '清理失败' }))
  expect(portals.getSnapshot()).toEqual([])
})
