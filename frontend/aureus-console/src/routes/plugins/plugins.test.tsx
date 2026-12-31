import { QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { createConsoleQueryClient } from '../../lib/query'
import { marketplaceKey, type MarketplaceListResponse } from '../../plugins/marketplace-api'
import { pluginListKey } from '../../plugins/plugin-api'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import PluginsPage from './index'
import { PluginListView } from './installed'

const manifest = {
  id: 'demo-card',
  name: '示例插件',
  version: '1.2.0',
  apiVersion: '1',
  compatibility: { aureus: '>=0.4 <0.5' },
  ui: { entry: './dist/index.json', host: 'declarative', permissions: ['console.read'] },
} as const

const plugin: LocalPluginPackage = {
  source: 'user',
  manifest,
  packageSha256: 'a'.repeat(64),
  compatible: true,
  trusted: false,
  enabled: false,
  packageChanged: true,
  uiCompatible: true,
  uiError: null,
  backendPermissions: [],
}

test('插件市场区分初读失败、空结果和刷新失败，撤销后重试失败不能再显示原目录', async () => {
  const client = createConsoleQueryClient()
  // Each server render samples the same mounted page, without starting an optimistic retry.
  client.setQueryDefaults(marketplaceKey, { retryOnMount: false, refetchOnMount: false })
  const render = () => renderToStaticMarkup(<QueryClientProvider client={client}><PluginsPage initialTab="market" /></QueryClientProvider>)
  const fail = async (status: number, message: string) => {
    const error = new ApiError(status, message)
    await expect(client.fetchQuery({ queryKey: marketplaceKey, staleTime: 0, queryFn: async () => { throw error } }))
      .rejects.toBe(error)
    return render()
  }
  const loading = render()
  expect(loading).toContain('正在读取官方插件市场')
  expect(loading).not.toContain('启用 SnowLuma')
  const first = await fail(500, '市场暂时不可用')
  expect(first).not.toContain('SnowLuma 设置')
  expect(first).not.toContain('市场暂时不可用')
  expect(first).toContain('aria-label="重新读取"')
  expect(first).not.toContain('暂时没有可用插件')
  client.setQueryData(marketplaceKey, { plugins: [] })
  expect(render()).toContain('暂时没有可用插件')
  client.setQueryData<MarketplaceListResponse>(marketplaceKey, { plugins: [{
    id: manifest.id, name: '合成市场目录项', summary: '', source: 'official', installed: null, updateAvailable: false,
    latestVersion: manifest.version, latestPackageSha256: plugin.packageSha256, versions: [{
      version: manifest.version, compatible: true, compatibility: manifest.compatibility, packageSha256: plugin.packageSha256,
      permissions: { ui: manifest.ui.permissions, backend: [] }, downloadUrl: 'https://example.org/demo.zip', size: 123,
    }],
  }] })
  const stale = await fail(503, '市场维护')
  expect(stale).toContain('合成市场目录项')
  expect(stale).not.toContain('列表刷新失败')
  expect(stale).toContain('aria-label="重新读取"')
  expect(stale).toContain('市场维护')
  expect(stale).toMatch(/<button[^>]*aria-label="安装"[^>]*disabled/)
  for (const result of [await fail(403, '授权已撤销'), await fail(500, '读取失败')]) {
    expect(result).not.toContain('合成市场目录项')
    expect(result).not.toContain('显示上次结果')
  }
  client.clear()
})

test('已安装清单按实际加载结果分组，状态条与列表同序，启用不等于加载成功', () => {
  const runtime = { ...plugin, enabled: true, trusted: true, packageChanged: false }
  const plugins = (['starting', 'none', 'failed', 'running', 'unknown', 'restarting'] as const).map(backendState => ({
    ...runtime, backendState, manifest: { ...manifest, id: backendState, category: '阅读', summary: '整理书签' },
  }))
  const markup = renderToStaticMarkup(<PluginListView plugins={plugins} />)
  for (const text of ['阅读', '整理书签', '插件 6', '启用 6', '禁用 0', '加载中 2', '启动失败 1',
    '待打开 · 1', '加载成功 · 1', '状态未知 1']) expect(markup).toContain(text)
  const strip = markup.split('ui-status-strip')[1].split('</div>')[0]
  expect([...strip.matchAll(/data-tone="(.*?)"/g)].map(match => match[1]))
    .toEqual(['ok', 'info', 'info', 'danger', 'accent', 'warn'])
  expect(markup.indexOf('>running<')).toBeLessThan(markup.indexOf('>starting<'))
  expect(renderToStaticMarkup(<PluginListView plugins={[plugins[1]]} active={[plugins[1]]} />))
    .toContain('加载成功 · 1')
})

test('市场刷新出错时保留可读条目，锁定更新操作，普通插件可以停用', () => {
  const current = { ...plugin, enabled: true, trusted: true, packageChanged: false }
  const candidate = 'b'.repeat(64)
  const market = [{
    id: manifest.id, name: manifest.name, summary: '官方简介', source: 'official' as const,
    installed: { ...current, manifestVersion: manifest.version, error: null }, updateAvailable: true,
    latestVersion: '1.3.0', latestPackageSha256: candidate, versions: [{
      version: '1.3.0', compatible: true, compatibility: manifest.compatibility, packageSha256: candidate,
      permissions: { ui: [], backend: [] }, downloadUrl: 'https://example.org/demo.zip', size: 123,
    }],
  }]
  const markup = renderToStaticMarkup(<PluginListView plugins={[current]} market={market}
    marketError="市场维护" onAction={() => {}} />)
  expect(markup).toContain('市场维护')
  expect(markup).toContain('官方简介')
  expect(markup).toMatch(/<button[^>]*aria-label="更新到 v1.3.0"[^>]*disabled/)
  expect(markup).toMatch(/<input(?![^>]*disabled)[^>]*aria-label="停用"/)
})

test('只读插件清单呈现分类、信任、启用与变更状态', () => {
  const markup = renderToStaticMarkup(<PluginListView plugins={[plugin]} />)

  expect(markup).toContain('示例插件')
  expect(markup).toContain('aria-label="插件列表"')
  expect(markup).toContain('>demo-card<')
  expect(markup).toContain('>v1.2.0<')
  expect(markup).toContain('通用扩展')
  expect(markup).toContain('未确认')
  expect(markup).toContain('未启用')
  expect(markup).toContain('内容已变化')
  expect(markup).toMatch(/<button[^>]*aria-label="示例插件 设置"[^>]*disabled/)
})

test('插件操作显示确认对应的包摘要并区分启停状态', () => {
  const actions = (item: LocalPluginPackage) => renderToStaticMarkup(
    <PluginListView plugins={[item]} onAction={() => {}} />,
  )
  expect(actions(plugin)).toContain('确认并启用')
  expect(actions(plugin)).toContain(plugin.packageSha256)
  expect(actions(plugin)).toContain('详情')
  expect(actions(plugin)).toContain('卸载')
  expect(actions({ ...plugin, trusted: true, packageChanged: false })).toContain('aria-label="启用"')
  expect(actions({ ...plugin, trusted: true, enabled: true })).toContain('aria-label="停用"')
  expect(actions({ ...plugin, compatible: false })).not.toContain('确认并启用')
  expect(actions({ ...plugin, source: 'builtin', trusted: true, enabled: true })).not.toContain('卸载')
  const userActive = renderToStaticMarkup(
    <PluginListView plugins={[{ ...plugin, trusted: true, enabled: true }]} active={[{ ...plugin, trusted: true, enabled: true }]} onAction={() => {}} />,
  )
  expect(userActive).toContain('aria-label="关闭扩展"')
})

test('单独呈现坏清单并区分空安装列表', () => {
  const client = createConsoleQueryClient()
  client.setQueryData(pluginListKey, { plugins: [], errors: [{ id: 'broken', reason: '清单无效' }] })
  const withError = renderToStaticMarkup(<QueryClientProvider client={client}><PluginsPage /></QueryClientProvider>)
  expect(withError).toContain('SnowLuma 设置')
  client.clear()
  expect(withError).toContain('清单读取问题')
  expect(withError).toContain('role="alert"')
  expect(withError).toContain('broken')
  expect(withError).toContain('清单无效')
  expect(renderToStaticMarkup(<PluginListView plugins={[]} hasErrors />)).toContain('没有可显示的插件。')

  const empty = renderToStaticMarkup(<PluginListView plugins={[]} />)
  expect(empty).toContain('尚未安装本地插件。')
  expect(empty).not.toContain('role="alert"')
})

test.each(['react', 'iframe'] as const)('旧版 %s 只保留管理操作，不执行界面', host => {
  const item = {
    ...plugin, enabled: true, trusted: true, packageChanged: false, uiCompatible: false, uiError: '此插件界面需要适配',
    manifest: { ...manifest, ui: { ...manifest.ui, host, entry: 'index.js' } },
  }
  const render = (trusted: boolean) => renderToStaticMarkup(
    <PluginListView plugins={[{ ...item, trusted }]} onAction={() => {}} />,
  )
  expect(render(false)).toContain('此插件界面需要适配')
  expect(render(false)).toContain('确认并启用')
  expect(render(true)).toContain('此插件界面需要适配')
  expect(render(true)).toContain('停用')
  expect(render(true)).not.toContain('打开扩展')
})

test('只有来源和摘要一致的活动包才显示关闭操作，刷新时禁用写入但允许关闭', () => {
  const enabled = { ...plugin, trusted: true, packageChanged: false, enabled: true }
  const render = (active: LocalPluginPackage) => renderToStaticMarkup(
    <PluginListView plugins={[enabled]} active={[active]} busy onAction={() => {}} />,
  )
  const current = render(enabled)
  expect(current).toMatch(/<input[^>]*aria-label="停用"[^>]*disabled/)
  expect(current).toMatch(/<button(?![^>]*disabled)[^>]*aria-label="关闭扩展"/)
  for (const stale of [{ ...enabled, packageSha256: 'b'.repeat(64) }, { ...enabled, source: 'builtin' as const }]) {
    expect(render(stale)).not.toContain('关闭扩展')
    expect(render(stale)).toMatch(/<button[^>]*aria-label="打开扩展"[^>]*disabled/)
  }
})

test('先显示能做的操作，核对本地包权限，关闭界面不撤销信任', () => {
  const enabled = { ...plugin, trusted: true, packageChanged: false, enabled: true }
  const render = (item: LocalPluginPackage, active = false) => renderToStaticMarkup(
    <PluginListView plugins={[item]} active={active ? [item] : []} onAction={() => {}} />,
  )
  expect(render(enabled)).not.toContain('扩展界面未打开')
  expect(render(enabled)).toContain('aria-label="打开扩展"')
  expect(render(enabled, true)).not.toContain('保留信任和启用状态')
  expect(render(enabled, true)).toContain('aria-label="关闭扩展"')
  expect(render({ ...enabled, enabled: false })).toContain('已停用')
  expect(render({ ...enabled, compatible: false })).toContain('版本不兼容')
  expect(render({ ...enabled, compatible: false })).not.toContain('aria-label="打开扩展"')
  expect(render(plugin)).toContain('原确认失效')
  expect(render(plugin)).not.toContain('aria-label="打开扩展"')
  const local = render({ ...plugin, packageChanged: false, backendPermissions: ['model', 'http:example.org', 'meme-catalog'] })
  expect(local).toContain('尚未信任')
  expect(local).toContain('调用模型，可能产生费用（model）')
  expect(local).toContain('联网访问 example.org（http:example.org）')
  expect(local).toContain('检查并下载公共梗词库（meme-catalog）')
})
