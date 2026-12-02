import { expect, test, vi } from 'vitest'

import { fetchPluginList, parsePluginListResponse } from './plugin-api'

const manifest = {
  id: 'demo',
  name: '示例',
  version: '1.0.0',
  apiVersion: '1',
  compatibility: { aureus: '*' },
  ui: { entry: './dist/index.js', host: 'react', permissions: [] },
} as const

test('解析后端插件清单状态并逐项隔离无效插件', () => {
  const result = parsePluginListResponse({
    plugins: [
      { manifest, compatible: true, compatibility_error: null, trusted: true, enabled: true, package_changed: false },
      { manifest: { ...manifest, id: 'bad!' }, compatible: true, trusted: true, enabled: true, package_changed: false },
    ],
    errors: [{ id: 'broken', reason: '清单无效' }],
  })

  expect(result.plugins).toHaveLength(1)
  expect(result.plugins[0]).toMatchObject({
    manifest, compatible: true, trusted: true, enabled: true, packageChanged: false,
  })
  expect(result.errors).toEqual([
    { id: 'broken', reason: '清单无效' },
    { id: 'bad!', reason: '插件 ID 格式无效。' },
  ])
})

test('从合成 API 读取清单并保留逐包错误', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
    plugins: [], errors: [{ id: 'broken', reason: '读取失败' }],
  }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
  await expect(fetchPluginList()).resolves.toEqual({ plugins: [], errors: [{ id: 'broken', reason: '读取失败' }] })
  vi.unstubAllGlobals()
})

test('将穿越入口作为单包清单错误隔离', () => {
  const result = parsePluginListResponse({
    plugins: [{
      manifest: {
        id: 'demo',
        name: '示例',
        version: '1.0.0',
        apiVersion: '1',
        compatibility: { aureus: '*' },
        ui: { entry: 'assets/../entry.js', host: 'react', permissions: [] },
      },
      compatible: true,
      trusted: false,
      enabled: false,
      package_changed: false,
    }],
    errors: [],
  })

  expect(result.plugins).toHaveLength(0)
  expect(result.errors).toHaveLength(1)
  expect(result.errors[0].id).toBe('demo')
})
