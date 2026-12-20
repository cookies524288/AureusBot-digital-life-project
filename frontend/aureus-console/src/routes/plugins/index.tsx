import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { Button, IconButton, Inline, Tabs } from '../../ui'
import { confirmPlugin, fetchPluginList, pluginListKey, setPluginEnabled, type PluginListResponse } from '../../plugins/plugin-api'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import {
  fetchMarketplace,
  installMarketplacePlugin,
  marketplaceKey,
  uninstallMarketplacePlugin,
  type MarketplacePlugin,
  type MarketplaceVersion,
} from '../../plugins/marketplace-api'
import { useInitialReadWait } from '../../lib/wait'
import { pushToast } from '../../notices/toast'
import { PageHeader } from '../../ui/PageHeader'
import { asError, PluginContributionView, PluginRoot, useActivePlugins, usePluginContributions, usePluginErrors, usePluginRuntime } from '../../plugins/PluginRuntime'
import {
  canOpen, installedAction, PluginPermissions,
  InstalledPluginDetail,
  MarketplaceDetailView,
  MarketplaceListView,
  PermissionConfirm,
  UninstallConfirmView,
  type PluginAction,
} from './marketplace'
import '../console-pages.css'
import './plugins.css'

interface PluginListProps extends PluginListResponse {
  readonly onAction?: (action: PluginAction) => void
  readonly onRefresh?: () => void
  readonly busy?: boolean
  readonly active?: readonly LocalPluginPackage[]
}

export function PluginListView({ plugins, errors, onAction, onRefresh, busy, active = [] }: PluginListProps) {
  return <>
    {errors.length > 0 && <section className="console-page-error plugin-list-errors" aria-labelledby="plugin-errors-title">
      <h2 id="plugin-errors-title">清单读取问题</h2>
      <ul>
        {errors.map((error, index) => <li key={`${error.id}-${index}`}>
          <strong>{error.id}</strong><span>{error.reason}</span>
        </li>)}
      </ul>
    </section>}
    {plugins.length === 0
      ? <div className="console-page-empty" role="status">
        <p>{errors.length ? '没有可显示的插件。' : '尚未安装本地插件。'}</p>
        {onRefresh && <IconButton icon="refresh" label="刷新列表" disabled={busy} onClick={onRefresh} />}
      </div>
      : <ul className="plugin-list" aria-label="插件列表">
        {plugins.map(plugin => <li className="ui-card plugin-card" key={plugin.manifest.id}>
          <header className="plugin-card-heading">
            <div><h2>{plugin.manifest.name}</h2><p>{plugin.manifest.id} · v{plugin.manifest.version}</p></div>
          </header>
          <p>{installedAction(plugin, active.some(item => item.manifest.id === plugin.manifest.id))}</p>
          <dl className="plugin-card-status">
            <div><dt>来源</dt><dd>{plugin.source === 'builtin' ? '内置只读' : '用户安装'}</dd></div>
            <div><dt>兼容性</dt><dd data-state={plugin.compatible ? 'good' : 'warning'}>{plugin.compatible ? '兼容' : '不兼容'}</dd></div>
            {plugin.source === 'user' && <>
              <div><dt>信任状态</dt><dd data-state={plugin.trusted ? 'good' : 'muted'}>{plugin.trusted ? '已确认' : '未确认'}</dd></div>
              <div><dt>启用状态</dt><dd data-state={plugin.enabled ? 'good' : 'muted'}>{plugin.enabled ? '已启用' : '未启用'}</dd></div>
            </>}
            {plugin.packageChanged && <div><dt>包内容</dt><dd data-state="warning">内容已变化</dd></div>}
          </dl>
          {onAction && <>
            {plugin.compatible && !plugin.trusted && <>
              <PluginPermissions plugin={plugin} />
              <p className="plugin-digest">整包摘要 <code>{plugin.packageSha256}</code></p>
            </>}
            <Inline className="plugin-card-actions">
              <Button type="button" onClick={() => onAction({ plugin, action: 'detail' })}>详情</Button>
              {plugin.source === 'user' && <>
                {plugin.compatible && !plugin.trusted && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'confirm' })}>确认并启用</Button>}
                {plugin.compatible && plugin.trusted && !plugin.enabled && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'enable' })}>启用</Button>}
                {(plugin.enabled || plugin.packageChanged || (plugin.trusted && !plugin.compatible)) && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'disable' })}>停用</Button>}
                <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'uninstall' })}>卸载</Button>
              </>}
              {active.some(item => item.manifest.id === plugin.manifest.id)
                ? <Button type="button" onClick={() => onAction({ plugin, action: 'close' })}>关闭扩展</Button>
                : canOpen(plugin) && <Button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'open' })}>打开扩展</Button>}
            </Inline>
          </>}
        </li>)}
      </ul>}
  </>
}

export default function PluginsPage() {
  const queryClient = useQueryClient()
  const runtime = usePluginRuntime()
  const active = useActivePlugins()
  const contributions = usePluginContributions()
  const runtimeErrors = usePluginErrors()
  const [runningCommand, setRunningCommand] = useState<string | null>(null)
  const [tab, setTab] = useState<'market' | 'installed'>('market')
  const [selectedMarketId, setSelectedMarketId] = useState<string | null>(null)
  const [selectedInstalledId, setSelectedInstalledId] = useState<string | null>(null)
  const [pendingInstall, setPendingInstall] = useState<{
    plugin: MarketplacePlugin
    version: MarketplaceVersion
    mode: 'install' | 'update'
  } | null>(null)
  const [pendingUninstall, setPendingUninstall] = useState<LocalPluginPackage | null>(null)
  const [uninstallConfirmed, setUninstallConfirmed] = useState(false)
  const query = useQuery({ queryKey: pluginListKey, queryFn: ({ signal }) => fetchPluginList(signal) })
  const marketQuery = useQuery({ queryKey: marketplaceKey, queryFn: ({ signal }) => fetchMarketplace(signal) })
  const mutation = useMutation({
    mutationFn: ({ plugin, action }: PluginAction) => action === 'confirm'
      ? confirmPlugin(plugin)
      : setPluginEnabled(plugin, action === 'enable'),
    onSuccess: (_result, { plugin, action }) => {
      if (action === 'disable') runtime?.stop(plugin.manifest.id)
      const labels = { confirm: '已确认并启用', enable: '已启用', disable: '已停用' } as const
      if (action === 'confirm' || action === 'enable' || action === 'disable') {
        pushToast(`${labels[action]}插件「${plugin.manifest.name}」。`, 'ok')
      }
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: pluginListKey })
      void queryClient.invalidateQueries({ queryKey: marketplaceKey })
    },
  })
  const installMutation = useMutation({
    mutationFn: ({ plugin, version }: { plugin: MarketplacePlugin; version: MarketplaceVersion }) =>
      installMarketplacePlugin(plugin, version),
    onSuccess: (_result, { plugin }) => {
      const mode = pendingInstall?.mode === 'update' ? '更新' : '安装'
      runtime?.stop(plugin.id)
      setPendingInstall(null)
      pushToast(`已${mode}插件「${plugin.name}」。可到「已安装」查看启用状态并打开扩展。`, 'ok')
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: pluginListKey })
      void queryClient.invalidateQueries({ queryKey: marketplaceKey })
    },
  })
  const uninstallMutation = useMutation({
    mutationFn: ({ plugin }: { plugin: LocalPluginPackage }) =>
      uninstallMarketplacePlugin(plugin.manifest.id, plugin.packageSha256),
    onSuccess: (_result, { plugin }) => {
      runtime?.stop(plugin.manifest.id)
      setPendingUninstall(null)
      pushToast(`已卸载插件「${plugin.manifest.name}」。`, 'ok')
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: pluginListKey })
      void queryClient.invalidateQueries({ queryKey: marketplaceKey })
    },
  })
  useEffect(() => {
    if (query.data) runtime?.reconcile(query.data.plugins)
  }, [query.data, runtime])
  useInitialReadWait(query.isFetching || marketQuery.isFetching, query.data !== undefined && marketQuery.data !== undefined)

  const selectedMarket = marketQuery.data?.plugins.find(plugin => plugin.id === selectedMarketId) ?? null
  const selectedInstalled = query.data?.plugins.find(plugin => plugin.manifest.id === selectedInstalledId) ?? null

  function handlePluginAction(action: PluginAction) {
    if (action.action === 'open') void runtime?.open(action.plugin)
    else if (action.action === 'close') runtime?.stop(action.plugin.manifest.id)
    else if (action.action === 'detail') {
      setSelectedInstalledId(action.plugin.manifest.id)
      setTab('installed')
    } else if (action.action === 'uninstall') {
      setUninstallConfirmed(false)
      setPendingUninstall(action.plugin)
    } else mutation.mutate(action)
  }

  return <section className="console-overview-page plugin-page" aria-labelledby="plugins-title">
    <PageHeader headingId="plugins-title" title="插件" subtitle="安装把文件放到本机，信任针对核对过的版本和内容。启用允许插件运行，打开和关闭扩展只控制界面。" />
    {marketQuery.error && <p className="console-page-error" role="alert">{marketQuery.error.message}</p>}
    {installMutation.error && <p className="console-page-error" role="alert">{installMutation.error.message}</p>}
    {uninstallMutation.error && <p className="console-page-error" role="alert">{uninstallMutation.error.message}</p>}
    <Tabs className="plugin-tabs" aria-label="插件页签" value={tab} onValueChange={next => {
      setTab(next === 'installed' ? 'installed' : 'market')
      setPendingInstall(null)
      setPendingUninstall(null)
    }} items={[
      { id: 'market', label: '市场', content: tab === 'market' && <>
        {marketQuery.isPending && <p role="status">正在读取官方插件市场…</p>}
        {marketQuery.data && (selectedMarket
          ? <MarketplaceDetailView
            plugin={selectedMarket}
            onBack={() => setSelectedMarketId(null)}
            onInstall={(plugin, version) => setPendingInstall({ plugin, version, mode: 'install' })}
            onUpdate={(plugin, version) => setPendingInstall({ plugin, version, mode: 'update' })}
            busy={installMutation.isPending}
          />
          : <MarketplaceListView
            plugins={marketQuery.data.plugins}
            onDetail={plugin => setSelectedMarketId(plugin.id)}
            onInstall={(plugin, version) => setPendingInstall({ plugin, version, mode: 'install' })}
            onUpdate={(plugin, version) => setPendingInstall({ plugin, version, mode: 'update' })}
            onRefresh={() => void marketQuery.refetch()}
            busy={installMutation.isPending}
          />)}
      </> },
      { id: 'installed', label: '已安装', content: tab === 'installed' && <>
        {query.isPending && <p role="status">正在读取插件清单…</p>}
        {query.error && <p className="console-page-error" role="alert">{query.error.message}</p>}
        {mutation.error && <p className="console-page-error" role="alert">{mutation.error.message}</p>}
        {query.data && (selectedInstalled
          ? <InstalledPluginDetail
            plugin={selectedInstalled}
            onBack={() => setSelectedInstalledId(null)}
            onAction={handlePluginAction}
            busy={mutation.isPending || uninstallMutation.isPending}
            active={active.some(item => item.manifest.id === selectedInstalled.manifest.id)}
          />
          : <PluginListView {...query.data} active={active} onAction={handlePluginAction} onRefresh={() => void query.refetch()}
            busy={mutation.isPending || query.isFetching || uninstallMutation.isPending} />)}
      </> },
    ]} />
    {runtimeErrors.map(error => <p key={error.id} className="console-page-error" role="alert">{error.id} · {error.reason}</p>)}
    {pendingInstall && <PermissionConfirm
      key={`${pendingInstall.plugin.id}:${pendingInstall.version.version}:${pendingInstall.mode}`}
      plugin={pendingInstall.plugin}
      version={pendingInstall.version}
      mode={pendingInstall.mode}
      busy={installMutation.isPending}
      onConfirm={() => installMutation.mutate({ plugin: pendingInstall.plugin, version: pendingInstall.version })}
      onCancel={() => setPendingInstall(null)}
    />}
    {pendingUninstall && <UninstallConfirmView
      plugin={pendingUninstall}
      confirmed={uninstallConfirmed}
      busy={uninstallMutation.isPending}
      onConfirmedChange={setUninstallConfirmed}
      onConfirm={() => uninstallMutation.mutate({ plugin: pendingUninstall })}
      onCancel={() => setPendingUninstall(null)}
    />}
    {active.map(plugin => <section key={`${plugin.manifest.id}:${plugin.packageSha256}`} className="ui-card" aria-label={`${plugin.manifest.name} 扩展`}>
      <PluginRoot plugin={plugin} />
      {contributions.panels.filter(panel => panel.pluginId === plugin.manifest.id && panel.slot === 'plugins').map(panel =>
        <PluginContributionView key={panel.id} pluginId={panel.pluginId} component={panel.component} />,
      )}
    </section>)}
    {contributions.commands.length > 0 && <section className="ui-card" aria-label="插件命令">
      <h2>插件命令</h2>
      {contributions.commands.map(command => <Button key={`${command.pluginId}:${command.id}`} type="button" disabled={runningCommand !== null} onClick={async () => {
        setRunningCommand(command.id)
        try { await command.run() } catch (error) { runtime?.fail(command.pluginId, asError(error)) }
        finally { setRunningCommand(null) }
      }}>{command.label}</Button>)}
    </section>}
  </section>
}
