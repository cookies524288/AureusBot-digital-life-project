import { expect, test, vi } from 'vitest'

import { createPluginContext, PluginStorageBank } from './permissions'
import type { PluginManifest } from './plugin-types'
import { PluginRegistry } from './registries'

const manifest: PluginManifest = {
  id: 'demo', name: '合成插件', version: '1.0.0', apiVersion: '1', compatibility: { aureus: '*' },
  ui: { entry: 'entry.js', host: 'react', permissions: [] },
}

test('宿主只转发已声明许可的状态读取，关闭后不再转发', async () => {
  const registry = new PluginRegistry()
  const storage = new PluginStorageBank()
  const status = { ready: true }
  const readApi = vi.fn(async () => status)
  let active = true
  const options = { readApi, locale: 'zh-CN', theme: 'light' as const, isActive: () => active }
  const unprivileged = createPluginContext(manifest, registry, storage, options)
  const privileged = createPluginContext({
    ...manifest, ui: { ...manifest.ui, permissions: ['console.read'] },
  }, registry, storage, options)

  await expect(unprivileged.api.get('/api/status')).rejects.toThrow('插件未获准权限')
  await expect(privileged.api.get('/api/timeline')).rejects.toThrow('插件只读接口未获准')
  expect(readApi).not.toHaveBeenCalled()
  await expect(privileged.api.get('/api/status')).resolves.toBe(status)
  expect(readApi).toHaveBeenCalledExactlyOnceWith('/api/status')

  active = false
  await expect(privileged.api.get('/api/status')).rejects.toThrow('插件已关闭')
  expect(readApi).toHaveBeenCalledOnce()
})

test('同一宿主的插件存储按 ID 隔离，不跨宿主共享', () => {
  const registry = new PluginRegistry()
  const storage = new PluginStorageBank()
  const options = { readApi: vi.fn(), locale: 'zh-CN', theme: 'light' as const }
  const first = createPluginContext(manifest, registry, storage, options).storage
  const second = createPluginContext({ ...manifest, id: 'other' }, registry, storage, options).storage

  first.set('label', 'demo value')
  expect(second.get('label')).toBeNull()
  second.set('label', 'other value')

  const reopened = createPluginContext(manifest, registry, storage, options).storage
  const freshHost = createPluginContext(manifest, new PluginRegistry(), new PluginStorageBank(), options).storage
  expect(reopened.get('label')).toBe('demo value')
  expect(freshHost.get('label')).toBeNull()
  reopened.remove('label')
  expect(first.get('label')).toBeNull()
  expect(second.get('label')).toBe('other value')
})

test('插件上下文只暴露状态读取，私有或未授权路径不会触达读取器', async () => {
  const registry = new PluginRegistry()
  const readApi = vi.fn(async () => ({ ready: true }))
  const context = createPluginContext({
    ...manifest,
    ui: { ...manifest.ui, permissions: ['console.read'] },
  }, registry, new PluginStorageBank(), {
    readApi,
    locale: 'zh-CN',
    theme: 'light',
  })

  expect(Object.keys(context.api)).toEqual(['get'])
  for (const path of [
    '/api/identity',
    '/api/keys',
    '/api/config',
    '/api/inbox/messages',
    '/api/timeline',
  ]) {
    await expect(context.api.get(path)).rejects.toThrow('插件只读接口未获准')
  }
  expect(readApi).not.toHaveBeenCalled()
})
