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
    ui: { entry: './entry.json', host: 'declarative', permissions: ['console.read'] },
  },
  source: 'user',
  packageSha256: digest,
  compatible: true,
  trusted: true,
  enabled: true,
  packageChanged: false,
  uiCompatible: true,
  uiError: null,
  backendPermissions: [],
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
  expect(markup).toContain('读写插件自己的数据（storage）\n安排后台定时任务（schedule）')
  expect(markup).toContain('详情')
  expect(markup).toContain('aria-label="安装"')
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
  uiCompatible: true,
  uiError: null,
  backendPermissions: [],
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

test('市场只标一次官方来源，空权限只在卡片省略，详情和安装确认均保留', () => {
  const version = { ...marketplacePlugin.versions[0], permissions: { ui: [], backend: [] } }
  const plugin = { ...marketplacePlugin, id: 'empty', versions: [version] }
  const actions = { onInstall: () => {}, onUpdate: () => {} }
  const list = renderToStaticMarkup(<MarketplaceListView {...actions}
    plugins={[marketplacePlugin, plugin]} onDetail={() => {}} />)
  expect(list.match(/官方索引/g)).toHaveLength(1)
  expect(list).toContain('安排后台定时任务（schedule）')
  expect(list).not.toMatch(/无额外界面权限|无后端能力/)
  const detail = renderToStaticMarkup(<MarketplaceDetailView {...actions} plugin={plugin} onBack={() => {}} />)
  const confirm = renderToStaticMarkup(<PermissionConfirmView plugin={plugin} version={version} mode="install"
    confirmed={false} onConfirmedChange={() => {}} onConfirm={() => {}} onCancel={() => {}} />)
  for (const view of [detail, confirm]) {
    expect(view).toContain('官方索引')
    expect(view).toContain('无额外界面权限')
    expect(view).toContain('无后端能力')
  }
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

  expect(unchecked).toContain('安装后默认启用')
  expect(unchecked).toContain(digest)
  expect(unchecked).toContain('官方索引')
  expect(unchecked).toContain('安排后台定时任务（schedule）')
  expect(unchecked).toContain('我已了解这些权限')
  expect(unchecked).toMatch(/<button[^>]*data-decision="cancel"[^>]*><span data-button-face="">取消<\/span><\/button><button[^>]*aria-label="确认安装"[^>]*disabled=""[^>]*><span data-button-face="">确认<\/span><\/button>/)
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
  expect(markup).toMatch(/<button[^>]*aria-label="确认卸载"[^>]*><span data-button-face="">确认<\/span><\/button>/)
  expect(markup).toContain('disabled=""')
  expect(confirmed).not.toContain('disabled=""')
})

test('已安装详情提供卸载入口和当前界面权限', () => {
  const markup = renderToStaticMarkup(<InstalledPluginDetail
    plugin={installedPackage}
    onBack={() => {}}
    onAction={() => {}}
  />)

  expect(markup).toContain('扩展界面未打开')
  expect(markup).toContain('后台任务仍可运行')
  const active = renderToStaticMarkup(<InstalledPluginDetail plugin={installedPackage} active
    onBack={() => {}} onAction={() => {}} />)
  expect(active).toContain('保留信任和启用状态')
  expect(active).toContain('aria-label="关闭扩展"')
  expect(markup).toContain('界面权限')
  expect(markup).toContain('console.read')
  expect(markup).toContain('卸载')
  expect(markup).toContain(digest)
})

test('内置插件详情无可用操作时不占用空行', () => {
  const markup = renderToStaticMarkup(<InstalledPluginDetail
    plugin={{ ...installedPackage, source: 'builtin', uiCompatible: false, uiError: '界面不兼容' }}
    onBack={() => {}} onAction={() => {}} />)
  expect(markup).toContain('界面不兼容')
  expect(markup).not.toMatch(/<div[^>]*role="group"[^>]*><\/div>/)
})

test('列出有序后端声明，只有空权限列表才代表无后端能力', () => {
  const render = (backendPermissions: string[]) => renderToStaticMarkup(<InstalledPluginDetail
    plugin={{ ...installedPackage, backendPermissions }}
    onBack={() => {}} onAction={() => {}} />)
  expect(render([])).toContain('无后端能力')
  const granted = render(['model', 'other'])
  expect(granted).not.toContain('无后端能力')
  expect(granted).toContain('调用模型，可能产生费用（model）')
  expect(granted).toContain('未识别权限（other）')
})

test('更新失败时保留所选版本的权限和摘要；更新或卸载期间锁定操作', () => {
  const revision = { ...marketplacePlugin.versions[0], version: '2.0', permissions: { ui: [], backend: ['http:example.org'] } }
  const render = (busy: boolean) => renderToStaticMarkup(<PermissionConfirmView plugin={marketplacePlugin}
    version={revision} mode="update" confirmed busy={busy} error={busy ? undefined : '更新失败'}
    onConfirmedChange={() => {}} onConfirm={() => {}} onCancel={() => {}} />)
  const failed = render(false)
  expect(failed).toContain('更新保留原停用状态')
  expect(failed).toContain('v2.0')
  expect(failed).toContain('http:example.org')
  expect(failed).toContain(digest)
  expect(failed).not.toContain('console.read')
  expect(failed).not.toMatch(/ui-region-feedback|更新失败/)
  expect(failed).toContain('checked=""')
  const uninstall = renderToStaticMarkup(<UninstallConfirmView plugin={installedPackage} busy confirmed
    onConfirmedChange={() => {}} onConfirm={() => {}} onCancel={() => {}} />)
  for (const locked of [render(true), uninstall]) {
    expect(locked).toContain('closedby="none"')
    expect(locked.match(/disabled=""/g)).toHaveLength(3)
  }
})

test('没有兼容版本时保留摘要且不能安装', () => {
  const markup = renderToStaticMarkup(<MarketplaceDetailView
    plugin={{ ...marketplacePlugin, latestVersion: null, versions: marketplacePlugin.versions.map(v => ({ ...v, compatible: false })) }}
    onBack={() => {}} onInstall={() => {}} onUpdate={() => {}} />)
  expect(markup).toContain('当前没有可安装的兼容版本')
  expect(markup).toContain(digest)
  expect(markup).not.toMatch(/<button[^>]*aria-label="安装/)
  expect(markup).not.toContain('无后端能力')
})
