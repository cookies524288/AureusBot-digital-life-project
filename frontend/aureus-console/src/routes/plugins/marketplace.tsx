import { useState } from 'react'

import { Badge, DecisionButton, IconButton, Card, CardHeading, Checkbox, Dialog, EmptyState, Facts,
  Inline, ListRow, RecordList, Stack, Switch, Text } from '../../ui'
import { CollectionNotice } from '../../ui/Collection'
import { OptionRow } from '../../ui/Editing'
import { canOpen, type LocalPluginPackage } from '../../plugins/plugin-manifest'
import type {
  InstalledMarketplacePlugin, MarketplacePlugin, MarketplaceVersion,
} from '../../plugins/marketplace-api'

export type PluginAction = {
  plugin: LocalPluginPackage
  action: 'confirm' | 'enable' | 'disable' | 'open' | 'close' | 'uninstall'
}

const permissionNames: Record<string, string> = {
  'console.read': '读取控制台运行状态',
  storage: '读写插件自己的数据',
  schedule: '安排后台定时任务',
  model: '调用模型，可能产生费用',
  'meme-catalog': '检查并下载公共梗词库',
}

function permissionLines(scopes: readonly string[], empty: string) {
  if (!scopes.length) return empty
  return scopes.map(scope => {
    const label = scope.startsWith('http:') ? '联网访问 ' + scope.slice(5)
      : Object.hasOwn(permissionNames, scope) ? permissionNames[scope] : '未识别权限'
    return label + '（' + scope + '）'
  }).join('\n')
}

export function PermissionList({ ui, backend, compact }: { ui: readonly string[]; backend: readonly string[]; compact?: boolean }) {
  return <Facts items={[
    { label: '界面权限', value: permissionLines(ui, compact ? '' : '无额外界面权限') },
    { label: '后端能力', value: permissionLines(backend, compact ? '' : '无后端能力') },
  ]} />
}

export function installedAction(plugin: LocalPluginPackage, active = false) {
  if (plugin.packageChanged) return '包内容已变化，原确认失效。请重新核对来源、整包摘要和权限。'
  if (!plugin.compatible) return '需要与当前 Aureus 兼容的版本。'
  const backend = plugin.backendState !== 'none'
  if (!plugin.trusted) return '尚未信任。请核对来源、整包摘要和权限。' + (backend ? '启用后后台任务可能立即运行。' : '')
  if (!plugin.enabled) return backend ? '已停用。再次启用后，后台任务可能立即运行。' : '已停用。'
  if (!backend && !active) return '扩展界面未打开。'
  return active ? '关闭扩展仅退出界面，保留信任和启用状态。' : '扩展界面未打开，后台任务仍可运行。'
}

interface MarketplaceEntryProps {
  readonly onInstall: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly onUpdate: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  readonly busy?: boolean
}

interface MarketplaceListProps extends MarketplaceEntryProps {
  readonly plugins: readonly MarketplacePlugin[]
  readonly onDetail: (plugin: MarketplacePlugin) => void
}

export function MarketplaceListView({ plugins, onDetail, onInstall, onUpdate, busy }: MarketplaceListProps) {
  if (!plugins.length) return <EmptyState role="status" title="官方市场暂时没有可用插件。" />
  return <Stack gap="sm">
    <Inline><Badge>官方索引</Badge></Inline>
    <RecordList label="插件市场" layout="entries">
      {plugins.map(plugin => <ListRow key={plugin.id} layout="entry">
        <MarketplaceEntry plugin={plugin} onDetail={onDetail} busy={busy} onInstall={onInstall} onUpdate={onUpdate} />
      </ListRow>)}
    </RecordList>
  </Stack>
}

interface MarketplaceDetailProps extends MarketplaceEntryProps {
  readonly plugin: MarketplacePlugin
  readonly onBack: () => void
}

export function MarketplaceDetailView({ plugin, onBack, onInstall, onUpdate, busy }: MarketplaceDetailProps) {
  return <Stack>
    <Inline><IconButton icon="chevronLeft" label="返回市场" onClick={onBack} /></Inline>
    <Card aria-label="市场详情"><Stack>
      <MarketplaceEntry plugin={plugin} busy={busy} onInstall={onInstall} onUpdate={onUpdate} />
      <CardHeading title="版本" />
      <RecordList label="版本列表" layout="entries">
        {plugin.versions.map(version => <ListRow key={version.version} layout="entry">
          <CardHeading level={4} title={'v' + version.version}
            status={<Badge tone={version.compatible ? 'ok' : 'warn'}>{version.compatible ? '兼容' : '不兼容当前 Aureus'}</Badge>} />
          <ReleaseFacts version={version} />
        </ListRow>)}
      </RecordList>
    </Stack></Card>
  </Stack>
}

function ReleaseFacts({ version }: { version: MarketplaceVersion }) {
  return <Facts items={[
    { label: '兼容范围', value: version.compatibility.aureus },
    { label: '整包摘要', value: version.packageSha256 },
  ]} />
}

function MarketplaceEntry({ plugin, onDetail, onInstall, onUpdate, busy }: MarketplaceEntryProps & {
  plugin: MarketplacePlugin; onDetail?: (plugin: MarketplacePlugin) => void
}) {
  const latest = latestRelease(plugin)
  const installed = plugin.installed
  return <>
    <CardHeading level={2} title={plugin.name} status={<Badge>{installed ? installedLabel(installed) : '未安装'}</Badge>} />
    <Inline gap="xs">
      <Text>{plugin.id}</Text>{!onDetail && <Badge>官方索引</Badge>}
      {latest && <Badge tone="ok">兼容版本 v{latest.version}</Badge>}
    </Inline>
    {plugin.summary && <Text>{plugin.summary}</Text>}
    {!onDetail && installed && <Stack gap="xs">
      <CardHeading title="已安装" />
      <Facts items={[
        { label: '版本', value: installed.manifestVersion },
        { label: '来源', value: installed.source === 'builtin' ? '内置只读' : '用户安装' },
        { label: '整包摘要', value: installed.packageSha256 },
      ]} />
      {installed.error && <Text role="alert">{installed.error}</Text>}
    </Stack>}
    {latest ? onDetail ? <PermissionList ui={latest.permissions.ui} backend={latest.permissions.backend} compact /> : <Stack gap="xs">
      <CardHeading title={'权限预览 v' + latest.version} />
      <PermissionList ui={latest.permissions.ui} backend={latest.permissions.backend} />
    </Stack> : <Text>当前没有可安装的兼容版本。</Text>}
    {(onDetail || (latest && (!installed || plugin.updateAvailable))) && <Inline role="group" justify="end" gap="sm">
      {onDetail && <IconButton icon="info" label="详情" onClick={() => onDetail(plugin)} />}
      {latest && !installed && <IconButton icon="package" label={onDetail ? '安装' : '安装 v' + latest.version}
        disabled={busy} aria-haspopup="dialog" variant="primary"
        onClick={() => onInstall(plugin, latest)} />}
      {latest && installed && plugin.updateAvailable && <IconButton icon="update" label={`更新到 v${latest.version}`}
        disabled={busy} aria-haspopup="dialog" variant="primary"
        onClick={() => onUpdate(plugin, latest)} />}
    </Inline>}
  </>
}

interface ConfirmationProps {
  readonly busy?: boolean
  readonly error?: string
  readonly onConfirm: () => void
  readonly onCancel: () => void
}

interface PermissionConfirmProps extends ConfirmationProps {
  readonly plugin: MarketplacePlugin
  readonly version: MarketplaceVersion
  readonly mode: 'install' | 'update'
}

export function PermissionConfirm({ plugin, version, mode, busy, error, onConfirm, onCancel }: PermissionConfirmProps) {
  const [confirmed, setConfirmed] = useState(false)
  return <PermissionConfirmView plugin={plugin} version={version} mode={mode} confirmed={confirmed}
    busy={busy} error={error} onConfirmedChange={setConfirmed} onConfirm={onConfirm} onCancel={onCancel} />
}

interface Acknowledgement {
  readonly confirmed: boolean
  readonly onConfirmedChange: (confirmed: boolean) => void
}

export function PermissionConfirmView({
  plugin, version, mode, confirmed, busy, error, onConfirmedChange, onConfirm, onCancel,
}: PermissionConfirmProps & Acknowledgement) {
  const action = mode === 'install' ? '安装' : '更新'
  return <Dialog open title={action + '插件'} bodyLabel="安装来源与权限" dismissible={!busy} onOpenChange={onCancel}
    actions={<>
      <DecisionButton choice="cancel" disabled={busy} onClick={onCancel} />
      <DecisionButton choice="confirm" label={`确认${action}`} variant="primary" disabled={busy || !confirmed} onClick={onConfirm} />
    </>}>
    <Stack gap="sm">
      <CardHeading title={plugin.name} status={<Badge>v{version.version}</Badge>} />
      <Inline gap="xs"><Text>{plugin.id}</Text><Badge>官方索引</Badge></Inline>
      <ReleaseFacts version={version} />
      <PermissionList ui={version.permissions.ui} backend={version.permissions.backend} />
      <Text>{mode === 'install' ? '安装后默认启用。' : '更新保留原停用状态。'}启用后后台任务可能立即运行，界面需手动打开。</Text>
      <Checkbox label="我已了解这些权限，信任此版本和整包摘要。" checked={confirmed}
        disabled={busy} onCheckedChange={onConfirmedChange} />
      <CollectionNotice operation={action + '插件'}
        phase={error ? 'error' : busy ? 'pending' : 'idle'} message={error} />
    </Stack>
  </Dialog>
}

export function UninstallConfirmView({
  plugin, confirmed, busy, error, onConfirmedChange, onConfirm, onCancel,
}: ConfirmationProps & Acknowledgement & { plugin: LocalPluginPackage }) {
  return <Dialog open title="卸载插件" bodyLabel="卸载范围" dismissible={!busy} onOpenChange={onCancel}
    actions={<>
      <DecisionButton choice="cancel" disabled={busy} onClick={onCancel} />
      <DecisionButton choice="confirm" label="确认卸载" variant="danger" disabled={busy || !confirmed} onClick={onConfirm} />
    </>}>
    <Stack gap="sm">
      <CardHeading title={plugin.manifest.name} status={<Badge>v{plugin.manifest.version}</Badge>} />
      <Facts items={[
        { label: '插件 ID', value: plugin.manifest.id },
        { label: '当前整包摘要', value: plugin.packageSha256 },
      ]} />
      <Text>卸载会删除插件文件、授权记录和插件数据目录。重新安装需再次确认权限。</Text>
      <Checkbox label="我已了解，卸载不可撤销。" checked={confirmed} disabled={busy} onCheckedChange={onConfirmedChange} />
      <CollectionNotice operation="卸载插件"
        phase={error ? 'error' : busy ? 'pending' : 'idle'} message={error} />
    </Stack>
  </Dialog>
}

function latestRelease(plugin: MarketplacePlugin) {
  return plugin.versions.find(version => version.version === plugin.latestVersion
    && version.packageSha256 === plugin.latestPackageSha256 && version.compatible)
}

export function availableUpdate(plugin: LocalPluginPackage, market?: MarketplacePlugin) {
  const local = market?.installed
  if (!market?.updateAvailable || market.id !== plugin.manifest.id || !local || local.error
    || plugin.source !== 'user' || local.source !== plugin.source
    || local.packageSha256 !== plugin.packageSha256 || local.manifestVersion !== plugin.manifest.version) return
  const version = latestRelease(market)
  if (version) return { market, version }
}

export function PackagePermissions({ plugin }: { plugin: LocalPluginPackage }) {
  return <>
    <Facts items={[
      { label: '兼容范围', value: plugin.manifest.compatibility.aureus },
      { label: '整包摘要', value: plugin.packageSha256 },
    ]} />
    <PermissionList ui={plugin.manifest.ui.permissions} backend={plugin.backendPermissions} />
  </>
}

interface PackageActionsProps {
  plugin: LocalPluginPackage
  busy?: boolean
  active?: boolean
  onAction: (action: PluginAction) => void
  onUpdate?: MarketplaceEntryProps['onUpdate']
  update?: ReturnType<typeof availableUpdate>
  detail?: boolean
  onDetail?: () => void
}

export function PackageActions({ plugin, busy, active, onAction, update, onUpdate, detail, onDetail }: PackageActionsProps) {
  const user = plugin.source === 'user'
  const openable = canOpen(plugin)
  if (detail && !user && !active && !openable) return null
  const toggle = user && (plugin.enabled || (plugin.compatible && plugin.trusted))
  const label = plugin.enabled ? '停用' : '启用'
  const control = <Switch checked={plugin.enabled} title={label} aria-label={label}
    disabled={busy} onChange={() => onAction({ plugin, action: plugin.enabled ? 'disable' : 'enable' })} />
  return <>
    {detail && toggle && <OptionRow label="启用插件">{control}</OptionRow>}
    <Inline role="group" justify="end" gap="sm" aria-label={plugin.manifest.name + ' 操作'}>
      {onDetail && <IconButton icon="info" label="详情" onClick={onDetail} />}
      {user && plugin.compatible && !plugin.trusted &&
        <DecisionButton choice="confirm" label="确认并启用" disabled={busy} onClick={() => onAction({ plugin, action: 'confirm' })} />}
      {active
        ? <IconButton icon="close" label="关闭扩展" onClick={() => onAction({ plugin, action: 'close' })} />
        : openable && <IconButton icon="arrowRight" label="打开扩展" variant="primary" disabled={busy}
          onClick={() => onAction({ plugin, action: 'open' })} />}
      {!detail && toggle && control}
      {!toggle && user && (plugin.packageChanged || plugin.trusted) &&
          <IconButton icon="pause" label="停用" disabled={busy} onClick={() => onAction({ plugin, action: 'disable' })} />}
      {update && <IconButton icon="update" label={'更新到 v' + update.version.version}
        aria-haspopup="dialog" variant="primary" disabled={busy || !onUpdate}
        onClick={() => onUpdate?.(update.market, update.version)} />}
      {user && <IconButton icon="trash" label="卸载" aria-haspopup="dialog" variant="danger" disabled={busy}
        onClick={() => onAction({ plugin, action: 'uninstall' })} />}
    </Inline>
  </>
}

function installedLabel(installed: InstalledMarketplacePlugin): string {
  if (installed.error) return '安装状态异常'
  if (!installed.compatible) return '版本不兼容'
  if (installed.packageChanged) return '需重新确认'
  if (!installed.trusted) return '尚未信任'
  if (installed.source === 'builtin') return '内置'
  return installed.enabled ? '已启用' : '已停用'
}
