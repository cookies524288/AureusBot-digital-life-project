import { expect, test, vi } from 'vitest'

import { activatePluginSnapshot, confirmPlugin, fetchPluginList, parsePluginListResponse, setPluginEnabled } from './plugin-api'

const manifest = {
  id: 'demo',
  name: '示例',
  version: '1.0.0',
  apiVersion: '1',
  compatibility: { aureus: '*' },
  ui: { entry: './dist/index.json', host: 'declarative', permissions: [] },
} as const

const digest = 'a'.repeat(64)
const wirePackage = {
  manifest,
  source: 'user',
  manifest_version: manifest.version,
  package_sha256: digest,
  compatible: true,
  ui_compatible: true,
  ui_error: null,
  backend_permissions: [],
  trusted: true,
  enabled: true,
  package_changed: false,
}

test.each([manifest, {
  ...manifest,
  compatibility: { aureus: '>=0.0.0 <0.1.0' },
  ui: { ...manifest.ui, permissions: ['console.read'] },
}])('解析后端插件清单状态并逐项隔离无效插件', validManifest => {
  const result = parsePluginListResponse({
    plugins: [
      { ...wirePackage, manifest: validManifest, compatibility_error: null },
      { ...wirePackage, manifest: { ...validManifest, id: 'bad!' } },
    ],
    errors: [{ id: 'broken', reason: '清单无效' }],
  })

  expect(result.plugins).toHaveLength(1)
  expect(result.plugins[0]).toMatchObject({
    manifest: validManifest, source: 'user', packageSha256: digest, compatible: true, trusted: true, enabled: true, packageChanged: false,
  })
  expect(result.errors).toEqual([
    { id: 'broken', reason: '清单无效' },
    { id: 'bad!', reason: '插件 ID 格式无效。' },
  ])
})

test('keeps incompatible packages listed while isolating invalid entries', () => {
  const result = parsePluginListResponse({
    plugins: [
      { ...wirePackage, compatible: false, compatibility_error: 'Aureus 版本不兼容。' },
      {
        ...wirePackage,
        manifest: { ...manifest, ui: { ...manifest.ui, entry: 'assets/../entry.json' } },
      },
    ],
    errors: [],
  })

  expect(result.plugins).toHaveLength(1)
  expect(result.plugins[0].compatible).toBe(false)
  expect(result.errors).toHaveLength(1)
  expect(result.errors[0].id).toBe('demo')
})

test('sends the displayed version and package hash for confirmation', async () => {
  const { plugins: [plugin] } = parsePluginListResponse({ plugins: [wirePackage], errors: [] })
  const fetch = vi.fn<typeof globalThis.fetch>(async () => Response.json({ enabled: true }))
  vi.stubGlobal('fetch', fetch)
  try {
    await confirmPlugin(plugin)
    await setPluginEnabled(plugin, false)
    expect(fetch.mock.calls.map(([path, options]) => [path, options?.method, options?.body])).toEqual([
      ['/api/plugins/demo/confirm', 'POST', JSON.stringify({ manifest_version: '1.0.0', package_sha256: digest })],
      ['/api/plugins/demo/enabled', 'POST', JSON.stringify({ enabled: false })],
    ])
  } finally {
    vi.unstubAllGlobals()
  }
})

test('解析说明与运行状态，不接受伪装成仓库的链接或未知运行状态', () => {
  const metadata = { ...manifest, category: '示例', summary: '测试说明', author: '示例作者', license: 'MIT',
    repository: 'https://github.com/demo/example' }
  const entry = { ...wirePackage, manifest: metadata, readme: '# 示例', readme_error: null, backend_state: 'running' }
  const result = parsePluginListResponse({ plugins: [
    entry, { ...entry, backend_state: 'ready' }, { ...entry, readme: 5 },
    ...['https://github.com/demo/..', 'https://github.com.evil.test/a/b', 'javascript:alert(1)', 'https://github.com/a/b?x']
      .map(repository => ({ ...entry, manifest: { ...metadata, repository } })),
  ], errors: [] })
  expect(result.plugins).toMatchObject([{ manifest: metadata, readme: '# 示例', readmeError: null, backendState: 'running' }])
  expect(result.errors).toHaveLength(6)
})

test('isolates package entries lacking a consistent confirmation identity', () => {
  for (const override of [{ package_sha256: 'invalid' }, { manifest_version: '2.0.0' }]) {
    expect(parsePluginListResponse({ plugins: [{ ...wirePackage, ...override }], errors: [] })).toEqual({
      plugins: [], errors: [{ id: 'demo', reason: '插件确认版本或包摘要无效。' }],
    })
  }
})

test('从合成 API 读取清单并保留逐包错误', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
    plugins: [], errors: [{ id: 'broken', reason: '读取失败' }],
  }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
  await expect(fetchPluginList()).resolves.toEqual({ plugins: [], errors: [{ id: 'broken', reason: '读取失败' }] })
  vi.unstubAllGlobals()
})

test.each([
  ['assets/../entry.json', '插件入口路径无效。'],
  ['assets/./entry.json', '插件入口路径无效。'],
  ['assets./entry.json', '插件入口路径无效。'],
  ['entry.css', '插件入口文件与宿主类型不匹配。'],
])('将无效入口 %s 作为单包清单错误隔离', (entry, reason) => {
  const result = parsePluginListResponse({
    plugins: [{
      ...wirePackage,
      manifest: { ...manifest, ui: { ...manifest.ui, entry } },
    }],
    errors: [],
  })

  expect(result.plugins).toEqual([])
  expect(result.errors).toEqual([{ id: 'demo', reason }])
})

test('malformed or omitted UI state and backend declarations are never displayed as a grant or no capabilities', () => {
  const cases = [{ ui_compatible: undefined }, { ui_error: undefined }, { ui_compatible: false },
    { ui_error: 'problem' }, { ui_compatible: false, ui_error: '' },
    ...[undefined, null, {}, 'storage', [null], [' ']].map(backend_permissions => ({ backend_permissions }))]
  for (const change of cases) {
    const result = parsePluginListResponse({ plugins: [{ ...wirePackage, ...change }], errors: [] })
    expect(result.plugins).toHaveLength(0)
    expect(result.errors).toHaveLength(1)
  }
  const list = parsePluginListResponse({ plugins: [{ ...wirePackage, backend_permissions: ['storage', 'schedule'] }], errors: [] })
  expect(list.plugins[0].backendPermissions).toEqual(['storage', 'schedule'])
})

test.each(['.json', 'entry.js', 'folder//entry.json', '//example.org/file.json', '.\\entry.json',
  'entry.json?file', 'other:entry.json', '/entry.json', 'entry.json#view'])('rejects invalid entry %s', entry => {
  const item = { ...wirePackage, manifest: { ...manifest, ui: { ...manifest.ui, entry } } }
  expect(parsePluginListResponse({ plugins: [item], errors: [] }).plugins).toHaveLength(0)
})

test.each(['react', 'iframe'])('inactive legacy %s remains visible and cannot activate', async host => {
  const item = { ...wirePackage, ui_compatible: false, ui_error: '此插件界面需要适配',
    manifest: { ...manifest, ui: { ...manifest.ui, host, entry: './index.mjs' } } }
  const [plugin] = parsePluginListResponse({ plugins: [item], errors: [] }).plugins
  expect(plugin).toMatchObject({ uiCompatible: false, enabled: true, uiError: '此插件界面需要适配' })
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  try {
    await expect(activatePluginSnapshot(plugin, new AbortController().signal)).rejects.toThrow(/不可用/)
    expect(fetch).not.toHaveBeenCalled()
  } finally {
    vi.unstubAllGlobals()
  }
})
