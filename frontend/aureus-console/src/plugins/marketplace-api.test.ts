import { expect, test, vi } from 'vitest'

import {
  installMarketplacePlugin,
  parseMarketplaceResponse,
  uninstallMarketplacePlugin,
  type MarketplacePlugin,
} from './marketplace-api'

const digest = 'a'.repeat(64)
const wirePlugin = {
  id: 'demo-card',
  name: '示例市场插件',
  summary: '合成市场条目',
  source: 'official',
  versions: [{
    version: '1.0.0',
    compatibility: { aureus: '>=0.0.1 <0.1.0' },
    permissions: { ui: ['console.read'], backend: ['storage', 'schedule'] },
    package_sha256: digest,
    download_url: 'https://github.com/example/releases/download/v1/demo.zip',
    size: 123,
    compatible: true,
  }],
  latest_version: '1.0.0',
  latest_package_sha256: digest,
  installed: null,
  update_available: false,
}

test('解析市场条目、版本权限和安装状态', () => {
  const parsed = parseMarketplaceResponse({ plugins: [wirePlugin] })

  expect(parsed.plugins).toHaveLength(1)
  expect(parsed.plugins[0]).toMatchObject({
    id: 'demo-card',
    name: '示例市场插件',
    latestVersion: '1.0.0',
    latestPackageSha256: digest,
    updateAvailable: false,
  })
  expect(parsed.plugins[0].versions[0]).toMatchObject({
    version: '1.0.0',
    permissions: { ui: ['console.read'], backend: ['storage', 'schedule'] },
    compatible: true,
  })
})

test('拒绝摘要或权限结构无效的市场条目', () => {
  expect(() => parseMarketplaceResponse({
    plugins: [{
      ...wirePlugin,
      versions: [{ ...wirePlugin.versions[0], package_sha256: 'invalid' }],
    }],
  })).toThrow('插件市场版本格式无效。')
  expect(() => parseMarketplaceResponse({
    plugins: [{
      ...wirePlugin,
      versions: [{ ...wirePlugin.versions[0], permissions: { ui: 'console.read', backend: [] } }],
    }],
  })).toThrow('插件市场版本格式无效。')
})

test('安装和卸载请求原样携带版本与整包摘要', async () => {
  const plugin = parseMarketplaceResponse({ plugins: [wirePlugin] }).plugins[0] as MarketplacePlugin
  const version = plugin.versions[0]
  const fetch = vi.fn<typeof globalThis.fetch>(async () => Response.json({}))
  vi.stubGlobal('fetch', fetch)
  try {
    await installMarketplacePlugin(plugin, version)
    await uninstallMarketplacePlugin(plugin.id, digest)
    expect(fetch.mock.calls.map(([path, options]) => [path, options?.method, options?.body])).toEqual([
      ['/api/marketplace/demo-card/install', 'POST', JSON.stringify({ version: '1.0.0', package_sha256: digest })],
      ['/api/marketplace/demo-card/uninstall', 'POST', JSON.stringify({ package_sha256: digest })],
    ])
  } finally {
    vi.unstubAllGlobals()
  }
})
