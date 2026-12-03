import { expect, test, vi } from 'vitest'
import * as react from 'react'
import * as router from '@tanstack/react-router'
import * as query from '@tanstack/react-query'

import { activateLocalPlugin, createLocalPluginHosts, validatePluginManifest } from './loader'
import { PluginPortalStore } from './PluginHost'
import type { LocalPluginPackage } from './plugin-manifest'
import type { PluginContext, PluginManifest } from './plugin-types'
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
  runtime: { react, router, query },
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

test('manifest 校验拒绝未知宿主、未知权限和不支持的 API 版本', () => {
  expect(() => validatePluginManifest({
    ...manifest,
    ui: { ...manifest.ui, host: 'worker' },
  })).toThrow('插件宿主声明无效。')
  expect(() => validatePluginManifest({
    ...manifest,
    ui: { ...manifest.ui, permissions: ['secrets.read'] },
  })).toThrow('插件声明了未知权限。')
  expect(() => validatePluginManifest({ ...manifest, apiVersion: '2' }))
    .toThrow('不支持插件 API 版本：2')
})

test('iframe 宿主在准备快照和导入模块前明确报未支持', async () => {
  const registry = new PluginRegistry()
  const prepareSnapshot = vi.fn(async () => ({
    url: '/snapshot/entry.js',
    isCurrent: () => true,
  }))
  const importModule = vi.fn()
  const onError = vi.fn()
  const hosts = createLocalPluginHosts(
    registry,
    new PluginPortalStore(),
    onError,
    prepareSnapshot,
    importModule,
  )

  await expect(activateLocalPlugin(
    plugin({ manifest: { ...manifest, ui: { ...manifest.ui, host: 'iframe' } } }),
    {} as HTMLElement,
    context,
    hosts,
    onError,
  )).rejects.toThrow('iframe 插件宿主尚未支持。')

  expect(prepareSnapshot).not.toHaveBeenCalled()
  expect(importModule).not.toHaveBeenCalled()
  expect(onError).toHaveBeenCalledOnce()
})
