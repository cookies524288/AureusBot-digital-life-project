import { MemeCatalogSettings } from './meme-catalog'
import { useId, useState } from 'react'

import { Badge, Button, IconButton, Dialog, Input } from '../../ui'
import { isRecord, type LocalPluginPackage } from '../../plugins/plugin-manifest'
import type {
  InstalledMarketplacePlugin,
  MarketplacePlugin,
  MarketplaceVersion,
} from '../../plugins/marketplace-api'

export type PluginAction = {
  plugin: LocalPluginPackage
  action: 'confirm' | 'enable' | 'disable' | 'open' | 'close' | 'detail' | 'uninstall'
}

const permissionNames: Record<string, string> = {
  'console.read': '读取控制台运行状态',
  storage: '读写插件自己的数据',
  schedule: '安排后台定时任务',
  model: '调用模型，可能产生费用',
  'meme-catalog': '检查并下载公共梗词库',
}

function permissionsText(permissions: readonly string[]) {
  return permissions.map(scope => {
    const label = scope.startsWith('http:') ? '联网访问 ' + scope.slice(5) : permissionNames[scope]
    return (label || '未识别权限') + '（' + scope + '）'
  }).join('、')
}

export function PluginPermissions({ plugin }: { plugin: LocalPluginPackage }) {
  const { ui, backend } = plugin.manifest
  const scopes = isRecord(backend) && Array.isArray(backend.permissions) ? backend.permissions : []
  return <dl className="marketplace-permissions">
    <div><dt>界面权限</dt><dd>{permissionsText(ui.permissions) || '无额外界面权限'}</dd></div>
    <div><dt>后端能力</dt><dd>{permissionsText(scopes) || '无后端能力'}</dd></div>
  </dl>
}

export function canOpen(plugin: LocalPluginPackage) {
  return plugin.enabled && plugin.trusted && !plugin.packageChanged && plugin.compatible && plugin.manifest.ui.host === 'react'
}

export function installedAction(plugin: LocalPluginPackage, active = false) {
  if (!plugin.compatible) return '版本不兼容，无法运行。请查找与当前 Aureus 兼容的版本。'
  if (plugin.packageChanged) return '包内容已变化，原确认失效。请重新核对来源、整包摘要和权限。'
  if (!plugin.trusted) return '已安装，尚未信任。核对来源和权限后才能启用，启用后后台任务可能开始运行。'
  if (!plugin.enabled) return '已停用，保留对此版本的信任。启用后后台任务可能开始运行。'
  if (plugin.manifest.ui.host !== 'react') return '已启用，当前控制台不支持打开此类界面。'
  return active ? '扩展已打开。关闭只退出界面，保留信任和启用状态。' : '已启用，扩展界面未打开。后台任务仍可运行。'
}

interface MarketplaceListProps {
  readonly plugins: readonly MarketplacePlugin[]
  readonly onDetail: (plugin: MarketplacePlugin) => void
  readonly onInstall: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly onUpdate: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly onRefresh?: () => void
  readonly busy?: boolean
}

export function MarketplaceListView({
  plugins,
  onDetail,
  onInstall,
  onUpdate,
  onRefresh,
  busy,
}: MarketplaceListProps) {
  if (plugins.length === 0) {
    return <div className="console-page-empty" role="status">
      <p>官方市场暂时没有可用插件。</p>
      {onRefresh && <IconButton icon="refresh" label="刷新市场" disabled={busy} onClick={onRefresh} />}
    </div>
  }
  return <ul className="marketplace-list" aria-label="插件市场">
    {plugins.map(plugin => {
      const latest = latestVersion(plugin)
      const installed = plugin.installed
      return <li className="ui-card marketplace-card" key={plugin.id}>
        <header className="marketplace-card-heading">
          <div><h2>{plugin.name}</h2><p>{plugin.id} · 官方索引</p></div>
          <Badge className="marketplace-badge">{installed ? installedLabel(installed) : '未安装'}</Badge>
        </header>
        {plugin.summary && <p className="marketplace-summary">{plugin.summary}</p>}
        <dl className="marketplace-card-status">
          <div><dt>最新版本</dt><dd>{latest ? `v${latest.version}` : '无兼容版本'}</dd></div>
          <div><dt>兼容性</dt><dd data-state={latest ? 'good' : 'warning'}>{latest ? '兼容当前 Aureus' : '不兼容'}</dd></div>
          <div><dt>权限</dt><dd>{permissionSummary(latest)}</dd></div>
        </dl>
        <div className="marketplace-card-actions">
          <Button type="button" onClick={() => onDetail(plugin)}>详情</Button>
          {latest && !installed && <Button type="button" disabled={busy} onClick={() => onInstall(plugin, latest)}>安装</Button>}
          {latest && installed && plugin.updateAvailable && <Button type="button" disabled={busy} onClick={() => onUpdate(plugin, latest)}>更新到 v{latest.version}</Button>}
        </div>
      </li>
    })}
  </ul>
}

interface MarketplaceDetailProps {
  readonly plugin: MarketplacePlugin
  readonly onBack: () => void
  readonly onInstall: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly onUpdate: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly busy?: boolean
}

export function MarketplaceDetailView({
  plugin,
  onBack,
  onInstall,
  onUpdate,
  busy,
}: MarketplaceDetailProps) {
  const latest = latestVersion(plugin)
  return <section className="ui-card marketplace-detail" aria-labelledby="marketplace-detail-title">
    <div className="marketplace-detail-toolbar"><Button type="button" onClick={onBack}>返回市场</Button></div>
    <header className="console-page-header">
      <div>
        <h2 id="marketplace-detail-title">{plugin.name}</h2>
        <p>{plugin.id} · 官方索引</p>
      </div>
    </header>
    {plugin.summary && <p>{plugin.summary}</p>}
    {plugin.installed && <InstalledMarketplaceStatus installed={plugin.installed} />}
    <section aria-labelledby="marketplace-permissions-title">
      <h2 id="marketplace-permissions-title">权限预览</h2>
      <PermissionList version={latest} />
    </section>
    <section aria-labelledby="marketplace-versions-title">
      <h2 id="marketplace-versions-title">版本</h2>
      <ul className="marketplace-versions">
        {plugin.versions.map(version => <li key={version.version}>
          <strong>v{version.version}</strong>
          <span>{version.compatible ? '兼容' : '不兼容当前 Aureus'}</span>
          <span>兼容范围 {version.compatibility.aureus}</span>
          <code>{version.packageSha256}</code>
        </li>)}
      </ul>
    </section>
    <div className="marketplace-card-actions">
      {latest && !plugin.installed && <Button type="button" disabled={busy} onClick={() => onInstall(plugin, latest)}>安装 v{latest.version}</Button>}
      {latest && plugin.installed && plugin.updateAvailable && <Button type="button" disabled={busy} onClick={() => onUpdate(plugin, latest)}>更新到 v{latest.version}</Button>}
      {!latest && <p className="console-page-empty">当前 Aureus 版本没有可安装的兼容版本。</p>}
    </div>
  </section>
}

interface PermissionConfirmProps {
  readonly plugin: MarketplacePlugin
  readonly version: MarketplaceVersion
  readonly mode: 'install' | 'update'
  readonly busy?: boolean
  readonly onConfirm: () => void
  readonly onCancel: () => void
}

export function PermissionConfirm({ plugin, version, mode, busy, onConfirm, onCancel }: PermissionConfirmProps) {
  const [confirmed, setConfirmed] = useState(false)
  return <PermissionConfirmView
    plugin={plugin}
    version={version}
    mode={mode}
    confirmed={confirmed}
    busy={busy}
    onConfirmedChange={setConfirmed}
    onConfirm={onConfirm}
    onCancel={onCancel}
  />
}

interface PermissionConfirmViewProps extends Omit<PermissionConfirmProps, 'onConfirm' | 'onCancel'> {
  readonly confirmed: boolean
  readonly onConfirmedChange: (confirmed: boolean) => void
  readonly onConfirm: () => void
  readonly onCancel: () => void
}

export function PermissionConfirmView({
  plugin,
  version,
  mode,
  confirmed,
  busy,
  onConfirmedChange,
  onConfirm,
  onCancel,
}: PermissionConfirmViewProps) {
  const checkboxId = useId()
  return <Dialog open className="ui-confirm-dialog marketplace-confirm-dialog" title={mode === 'install' ? '安装插件' : '更新插件'} dismissible={!busy} onOpenChange={onCancel}
    actions={<>
      <Button disabled={busy} onClick={onCancel}>取消</Button>
      <Button variant="primary" disabled={busy || !confirmed} onClick={onConfirm}>确认{mode === 'install' ? '安装' : '更新'}</Button>
    </>}>
      <p><strong>{plugin.name}</strong> · v{version.version}</p>
      <p>兼容范围 {version.compatibility.aureus}</p>
      <PermissionList version={version} />
      <p className="marketplace-digest">整包摘要 <code>{version.packageSha256}</code></p>
      <label className="marketplace-confirm-check" htmlFor={checkboxId}>
        <Input id={checkboxId} type="checkbox" checked={confirmed} disabled={busy} onChange={event => onConfirmedChange(event.target.checked)} />
        我已了解这些权限，并确认{mode === 'install' ? '安装' : '更新'}这个版本。
      </label>
      <p className="marketplace-confirm-note">确认后信任此版本及整包摘要。新安装默认启用，更新保留原停用状态。启用后后台任务可能立即运行，扩展界面仍需手动打开。</p>
  </Dialog>
}

interface UninstallConfirmViewProps {
  readonly plugin: LocalPluginPackage
  readonly confirmed: boolean
  readonly busy?: boolean
  readonly onConfirmedChange: (confirmed: boolean) => void
  readonly onConfirm: () => void
  readonly onCancel: () => void
}

export function UninstallConfirmView({
  plugin,
  confirmed,
  busy,
  onConfirmedChange,
  onConfirm,
  onCancel,
}: UninstallConfirmViewProps) {
  const checkboxId = useId()
  return <Dialog open className="ui-confirm-dialog marketplace-confirm-dialog" title="卸载插件" dismissible={!busy} onOpenChange={onCancel}
    actions={<>
      <Button disabled={busy} onClick={onCancel}>取消</Button>
      <Button variant="danger" disabled={busy || !confirmed} onClick={onConfirm}>确认卸载</Button>
    </>}>
      <p><strong>{plugin.manifest.name}</strong> · {plugin.manifest.id} · v{plugin.manifest.version}</p>
      <p>卸载会删除插件文件、授权记录和插件数据目录。此操作不可撤销，之后需要重新安装并确认权限。</p>
      <p className="marketplace-digest">当前整包摘要 <code>{plugin.packageSha256}</code></p>
      <label className="marketplace-confirm-check" htmlFor={checkboxId}>
        <Input id={checkboxId} type="checkbox" checked={confirmed} disabled={busy} onChange={event => onConfirmedChange(event.target.checked)} />
        我已了解，确认卸载这个插件。
      </label>
  </Dialog>
}

interface InstalledPluginDetailProps {
  readonly plugin: LocalPluginPackage
  readonly onBack: () => void
  readonly onAction: (action: PluginAction) => void
  readonly busy?: boolean
  readonly active?: boolean
}

export function InstalledPluginDetail({
  plugin,
  onBack,
  onAction,
  busy,
  active,
}: InstalledPluginDetailProps) {
  return <section className="ui-card marketplace-detail" aria-labelledby="installed-detail-title">
    <div className="marketplace-detail-toolbar"><Button type="button" onClick={onBack}>返回已安装</Button></div>
    <header className="console-page-header">
      <div><h2 id="installed-detail-title">{plugin.manifest.name}</h2><p>{plugin.manifest.id} · v{plugin.manifest.version}</p></div>
    </header>
    <p>{installedAction(plugin, active)}</p>
    <dl className="marketplace-card-status">
      <div><dt>来源</dt><dd>{plugin.source === 'builtin' ? '内置只读' : '用户安装'}</dd></div>
      <div><dt>兼容性</dt><dd data-state={plugin.compatible ? 'good' : 'warning'}>{plugin.compatible ? '兼容' : '不兼容'}</dd></div>
      {plugin.source === 'user' && <>
        <div><dt>信任状态</dt><dd>{plugin.trusted ? '已确认' : '未确认'}</dd></div>
        <div><dt>启用状态</dt><dd>{plugin.enabled ? '已启用' : '未启用'}</dd></div>
      </>}
    </dl>
    {plugin.source === 'builtin' && plugin.manifest.id === 'meme-wiki' && <MemeCatalogSettings />}
    <p className="marketplace-digest">整包摘要 <code>{plugin.packageSha256}</code></p>
    <section aria-labelledby="installed-permissions-title">
      <h2 id="installed-permissions-title">这个版本申请的权限</h2>
      <PluginPermissions plugin={plugin} />
    </section>
    <div className="marketplace-card-actions">
      {plugin.source === 'user' && plugin.compatible && !plugin.trusted && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'confirm' })}>确认并启用</Button>}
      {plugin.source === 'user' && plugin.compatible && plugin.trusted && !plugin.enabled && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'enable' })}>启用</Button>}
      {plugin.source === 'user' && (plugin.enabled || plugin.packageChanged || (plugin.trusted && !plugin.compatible)) && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'disable' })}>停用</Button>}
      {active
        ? <Button type="button" onClick={() => onAction({ plugin, action: 'close' })}>关闭扩展</Button>
        : canOpen(plugin) && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'open' })}>打开扩展</Button>}
      {plugin.source === 'user' && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'uninstall' })}>卸载</Button>}
    </div>
  </section>
}

function InstalledMarketplaceStatus({ installed }: { readonly installed: InstalledMarketplacePlugin }) {
  return <section aria-labelledby="marketplace-installed-title">
    <h2 id="marketplace-installed-title">已安装</h2>
    <dl className="marketplace-card-status">
      <div><dt>版本</dt><dd>{installed.manifestVersion}</dd></div>
      <div><dt>来源</dt><dd>{installed.source === 'builtin' ? '内置只读' : '用户安装'}</dd></div>
      <div><dt>状态</dt><dd>{installedLabel(installed)}</dd></div>
    </dl>
    {installed.error && <p className="console-page-error" role="alert">{installed.error}</p>}
  </section>
}

function PermissionList({ version }: { readonly version: MarketplaceVersion | null }) {
  if (!version) return <p>当前没有可安装的兼容版本。</p>
  return <dl className="marketplace-permissions">
    <div><dt>界面权限</dt><dd>{version.permissions.ui.length ? permissionsText(version.permissions.ui) : '无额外界面权限'}</dd></div>
    <div><dt>后端能力</dt><dd>{version.permissions.backend.length ? permissionsText(version.permissions.backend) : '无后端能力'}</dd></div>
  </dl>
}

function latestVersion(plugin: MarketplacePlugin): MarketplaceVersion | null {
  if (!plugin.latestVersion) return null
  return plugin.versions.find(version => version.version === plugin.latestVersion) ?? null
}

function permissionSummary(version: MarketplaceVersion | null): string {
  if (!version) return '无'
  const parts = [
    version.permissions.ui.length ? `界面 ${permissionsText(version.permissions.ui)}` : '',
    version.permissions.backend.length ? `后端 ${permissionsText(version.permissions.backend)}` : '',
  ].filter(Boolean)
  return parts.length ? parts.join('；') : '无额外权限'
}

function installedLabel(installed: InstalledMarketplacePlugin): string {
  if (installed.error) return '安装状态异常'
  if (!installed.compatible) return '版本不兼容'
  if (installed.packageChanged) return '需重新确认'
  if (!installed.trusted) return '尚未信任'
  if (installed.source === 'builtin') return '内置'
  return installed.enabled ? '已启用' : '已停用'
}
