import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import type { MarketplacePlugin } from '../../plugins/marketplace-api'
import {
  InstalledPluginDetail,
  MarketplaceDetailView,
  MarketplaceListView,
  PermissionConfirmView,
  UninstallConfirmView,
} from './marketplace'

const digest = 'b'.repeat(64)
const marketplacePlugin: MarketplacePlugin = {
  id: 'demo-card',
  name: '示例市场插件',
  summary: '合成市场条目',
  source: 'official',
  versions: [{
    version: '1.1.0',
    compatibility: { aureus: '>=0.0.1 <0.1.0' },
    permissions: { ui: ['console.read'], backend: ['storage', 'schedule'] },
    packageSha256: digest,
    downloadUrl: 'https://github.com/example/releases/download/v1/demo.zip',
    size: 123,
    compatible: true,
  }],
  latestVersion: '1.1.0',
  latestPackageSha256: digest,
  installed: null,
  updateAvailable: false,
}

const installedPackage: LocalPluginPackage = {
  manifest: {
    id: 'demo-card',
    name: '示例市场插件',
    version: '1.0.0',
    apiVersion: '1',
    compatibility: { aureus: '>=0.0.1 <0.1.0' },
    ui: { entry: './entry.js', host: 'react', permissions: ['console.read'] },
  },
  source: 'user',
  packageSha256: digest,
  compatible: true,
  trusted: true,
  enabled: true,
  packageChanged: false,
}

test('市场列表展示版本、权限预览、详情和安装入口', () => {
  const markup = renderToStaticMarkup(<MarketplaceListView
    plugins={[marketplacePlugin]}
    onDetail={() => {}}
    onInstall={() => {}}
    onUpdate={() => {}}
  />)

  expect(markup).toContain('示例市场插件')
  expect(markup).toContain('v1.1.0')
  expect(markup).toContain('读取控制台运行状态（console.read）')
  expect(markup).toContain('读写插件自己的数据（storage）、安排后台定时任务（schedule）')
  expect(markup).toContain('详情')
  expect(markup).toContain('>安装</button>')
})

test('已安装插件在详情里显示更新入口，详情列出整包摘要', () => {
  const installed = {
    ...marketplacePlugin,
    installed: {
      source: 'user' as const,
      manifestVersion: '1.0.0',
      packageSha256: digest,
      enabled: true,
      trusted: true,
      packageChanged: false,
      compatible: true,
      error: null,
    },
    updateAvailable: true,
  }
  const list = renderToStaticMarkup(<MarketplaceListView
    plugins={[installed]}
    onDetail={() => {}}
    onInstall={() => {}}
    onUpdate={() => {}}
  />)
  const detail = renderToStaticMarkup(<MarketplaceDetailView
    plugin={installed}
    onBack={() => {}}
    onInstall={() => {}}
    onUpdate={() => {}}
  />)

  expect(list).toContain('更新到 v1.1.0')
  expect(detail).toContain('权限预览')
  expect(detail).toContain('后端能力')
  expect(detail).toContain(digest)
  expect(detail).toContain('更新到 v1.1.0')
})

test('安装确认必须勾选权限说明后才能提交', () => {
  const unchecked = renderToStaticMarkup(<PermissionConfirmView
    plugin={marketplacePlugin}
    version={marketplacePlugin.versions[0]}
    mode="install"
    confirmed={false}
    onConfirmedChange={() => {}}
    onConfirm={() => {}}
    onCancel={() => {}}
  />)
  const checked = renderToStaticMarkup(<PermissionConfirmView
    plugin={marketplacePlugin}
    version={marketplacePlugin.versions[0]}
    mode="install"
    confirmed
    onConfirmedChange={() => {}}
    onConfirm={() => {}}
    onCancel={() => {}}
  />)

  expect(unchecked).toContain('更新保留原停用状态')
  expect(unchecked).toContain('我已了解这些权限')
  expect(unchecked).toContain('确认安装')
  expect(unchecked).toContain('disabled=""')
  expect(checked).not.toContain('disabled=""')
})

test('卸载确认说明删除文件和授权数据，并要求再次确认', () => {
  const markup = renderToStaticMarkup(<UninstallConfirmView
    plugin={installedPackage}
    confirmed={false}
    onConfirmedChange={() => {}}
    onConfirm={() => {}}
    onCancel={() => {}}
  />)
  const confirmed = renderToStaticMarkup(<UninstallConfirmView
    plugin={installedPackage}
    confirmed
    onConfirmedChange={() => {}}
    onConfirm={() => {}}
    onCancel={() => {}}
  />)

  expect(markup).toContain('删除插件文件、授权记录和插件数据目录')
  expect(markup).toContain(digest)
  expect(markup).toContain('确认卸载')
  expect(markup).toContain('disabled=""')
  expect(confirmed).not.toContain('disabled=""')
})

test('已安装详情提供卸载入口和当前界面权限', () => {
  const markup = renderToStaticMarkup(<InstalledPluginDetail
    plugin={installedPackage}
    onBack={() => {}}
    onAction={() => {}}
  />)

  expect(markup).toContain('界面权限')
  expect(markup).toContain('console.read')
  expect(markup).toContain('卸载')
  expect(markup).toContain(digest)
})
