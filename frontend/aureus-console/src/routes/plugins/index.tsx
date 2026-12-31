import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import {
  LoadingDots, Card, CardHeading, Destination, Facts, Inline,
  ReceiptAction, ResourcePage, Section, Stack, Tabs,
} from '../../ui'
import { CollectionFeedback } from '../../ui/Collection'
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
import { getAuth } from '../../lib/auth'
import { ApiError } from '../../lib/api'
import { PluginActionView, PluginContributionView } from '../../plugins/PluginViews'
import { usePluginContributions, usePluginErrors, usePluginRuntime } from '../../plugins/PluginRuntime'
import { useSnowLuma } from './snowluma'
import { PluginListView } from './installed'
import {
  MarketplaceDetailView,
  MarketplaceListView,
  PermissionConfirm,
  UninstallConfirmView,
  type PluginAction,
} from './marketplace'

function PluginIssues({ title, errors }: { title: string; errors: PluginListResponse['errors'] }) {
  if (!errors.length) return null
  return <Card variant="issue" severity="error">
    <Stack role="alert" gap="sm">
      <CardHeading title={title} level={2} />
      <Facts items={errors.map(({ id, reason }) => ({ label: id, value: reason }))} />
    </Stack>
  </Card>
}

type PluginTab = 'market' | 'installed'
type PluginReceipt = { tab: PluginTab; phase: 'success' | 'error'; text: string }
type InstallRequest = { plugin: MarketplacePlugin; version: MarketplaceVersion; mode: 'install' | 'update' }
type PackageChange = { plugin: LocalPluginPackage; action: 'confirm' | 'enable' | 'disable' }

function denied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

function PluginExtensions() {
  const { panels, commands, navigation } = usePluginContributions()
  const errors = usePluginErrors()

  return <>
    {navigation.length > 0 && <Section aria-label="扩展导航">
      <CardHeading title="扩展导航" level={2} />
      <Inline>{navigation.map(item =>
        <Destination key={item.href} to={item.href}>{item.label}</Destination>)}</Inline>
    </Section>}
    {panels.map(panel => <Section key={`${panel.pluginId}:${panel.id}`} aria-label={panel.title}>
      <CardHeading title={panel.title} level={2} />
      <PluginContributionView contribution={panel} />
    </Section>)}
    {commands.length > 0 && <Section aria-label="插件命令">
      <CardHeading title="插件命令" level={2} />
      <Inline>
        {commands.map(command => <PluginActionView key={`${command.pluginId}:${command.id}`}
          owner={command} label={command.label} action={command.action} />)}
      </Inline>
    </Section>}
    <PluginIssues title="扩展运行问题" errors={errors} />
  </>
}

export default function PluginsPage({ initialTab = 'installed' }: { initialTab?: PluginTab }) {
  const session = getAuth()
  const queryClient = useQueryClient()
  const runtime = usePluginRuntime()
  const [tab, setTab] = useState<PluginTab>(initialTab)
  const [selectedMarketId, setSelectedMarketId] = useState<string | null>(null)
  const [pendingInstall, setPendingInstall] = useState<InstallRequest | null>(null)
  const [pendingUninstall, setPendingUninstall] = useState<LocalPluginPackage | null>(null)
  const [uninstallConfirmed, setUninstallConfirmed] = useState(false)
  const [receipt, setReceipt] = useState<PluginReceipt | null>(null)
  const query = useQuery({ queryKey: pluginListKey, queryFn: ({ signal }) => fetchPluginList(signal) })
  const marketQuery = useQuery({ queryKey: marketplaceKey, queryFn: ({ signal }) => fetchMarketplace(signal) })

  function refreshPackages() {
    if (getAuth() !== session) return
    void queryClient.invalidateQueries({ queryKey: pluginListKey })
    void queryClient.invalidateQueries({ queryKey: marketplaceKey })
  }

  const mutation = useMutation({
    mutationFn: ({ plugin, action }: PackageChange) => action === 'confirm'
      ? confirmPlugin(plugin)
      : setPluginEnabled(plugin, action === 'enable'),
    onSuccess: (_result, { plugin, action }) => {
      if (getAuth() !== session) return
      if (action === 'disable') runtime?.stop(plugin.manifest.id)
      const labels = { confirm: '已确认并启用', enable: '已启用', disable: '已停用' }
      setReceipt({ tab: 'installed', phase: 'success', text: `${labels[action]}插件「${plugin.manifest.name}」` })
    },
    onError: error => {
      if (getAuth() === session) setReceipt({ tab: 'installed', phase: 'error', text: error.message })
    },
    onSettled: refreshPackages,
  })
  const installMutation = useMutation({
    mutationFn: ({ plugin, version }: InstallRequest) => installMarketplacePlugin(plugin, version),
    onSuccess: (_result, { plugin, mode }) => {
      if (getAuth() !== session) return
      runtime?.stop(plugin.id)
      setPendingInstall(null)
      setReceipt({ tab, phase: 'success', text: `已${mode === 'update' ? '更新' : '安装'}插件「${plugin.name}」` })
    },
    onSettled: refreshPackages,
  })
  const uninstallMutation = useMutation({
    mutationFn: (plugin: LocalPluginPackage) => uninstallMarketplacePlugin(plugin.manifest.id, plugin.packageSha256),
    onSuccess: (_result, plugin) => {
      if (getAuth() !== session) return
      runtime?.stop(plugin.manifest.id)
      setPendingUninstall(null)
      setReceipt({ tab: 'installed', phase: 'success', text: `已卸载插件「${plugin.manifest.name}」` })
    },
    onSettled: refreshPackages,
  })

  const listDenied = denied(query.error)
  const marketDenied = denied(marketQuery.error)
  const snow = useSnowLuma(tab === 'installed' && !listDenied)
  const installed = listDenied ? undefined : query.data
  const market = marketDenied ? undefined : marketQuery.data
  useEffect(() => {
    if (listDenied) {
      setPendingUninstall(null)
      setPendingInstall(null)
      setReceipt(value => value?.tab === 'installed' ? null : value)
    }
  }, [listDenied])
  useEffect(() => {
    if (marketDenied) {
      setPendingInstall(null)
      setSelectedMarketId(null)
      setReceipt(value => value?.tab === 'market' ? null : value)
    }
  }, [marketDenied])

  const current = tab === 'market' ? marketQuery : query
  const available = tab === 'market' ? market : installed
  const selectedMarket = market?.plugins.find(plugin => plugin.id === selectedMarketId)
  const writing = mutation.isPending || installMutation.isPending || uninstallMutation.isPending
  const busy = writing || current.isFetching || current.isError || listDenied

  function handlePluginAction({ plugin, action }: PluginAction) {
    if (action === 'open') void runtime?.open(plugin)
    else if (action === 'close') runtime?.stop(plugin.manifest.id)
    else if (action === 'uninstall') {
      setUninstallConfirmed(false)
      setPendingUninstall(plugin)
    } else {
      setReceipt(null)
      mutation.mutate({ plugin, action })
    }
  }

  function onInstall(plugin: MarketplacePlugin, version: MarketplaceVersion) {
    setPendingInstall({ plugin, version, mode: 'install' })
  }
  function onUpdate(plugin: MarketplacePlugin, version: MarketplaceVersion) {
    setPendingInstall({ plugin, version, mode: 'update' })
  }
  function refreshList() {
    void current.refetch()
    if (tab === 'installed') {
      void marketQuery.refetch()
      void snow.refresh()
    }
  }

  const result = receipt?.tab === tab && available ? receipt : undefined
  const changing = tab === 'installed' && installed && mutation.isPending
  const label = tab === 'market' ? '官方插件市场' : '插件清单'
  const loading = current.isPending && <LoadingDots label={'正在读取' + label + '…'} />
  const refresh = current.error ? '重新读取' : tab === 'market' ? '刷新市场' : '刷新列表'
  const stale = current.error && available

  return <ResourcePage headingId="plugins-title" title="插件"
    actions={<ReceiptAction operation={refresh} label={refresh} compact icon="refresh" onClick={refreshList}
      phase={current.isFetching || writing || (tab === 'installed' && marketQuery.isFetching) ? 'pending' : 'idle'} />}
    headerFeedback={<CollectionFeedback change={{
      operation: '插件操作', announcement: result?.phase === 'error' ? 'alert' : 'status',
      phase: changing ? 'pending' : result?.phase ?? 'idle',
      message: changing ? '正在更改插件状态…' : result?.text,
    }} read={{
      operation: label, announcement: current.error ? 'alert' : 'status',
      phase: current.isPending ? 'pending' : stale ? 'stale' : current.error ? 'error' : 'idle',
      message: stale ? '列表刷新失败，显示上次结果' : current.error?.message,
      detail: stale ? current.error?.message : undefined,
    }} />}
    list={<>
      <Tabs aria-label="插件页签" value={tab} onValueChange={next => setTab(next === 'installed' ? 'installed' : 'market')}
        items={[
          { id: 'installed', label: '已安装', content: tab === 'installed' && (installed ? <Stack>
            <PluginListView plugins={installed.plugins} hasErrors={installed.errors.length > 0}
              snow={snow} market={market?.plugins} marketError={marketQuery.error?.message}
              onUpdate={marketQuery.isFetching || marketQuery.isError ? undefined : onUpdate}
              onAction={handlePluginAction} busy={busy} />
            <PluginIssues title="清单读取问题" errors={installed.errors} />
          </Stack> : loading) },
          { id: 'market', label: '市场', content: tab === 'market' && (market ? selectedMarket
            ? <MarketplaceDetailView plugin={selectedMarket} busy={busy} onInstall={onInstall} onUpdate={onUpdate}
              onBack={() => setSelectedMarketId(null)} />
            : <MarketplaceListView plugins={market.plugins} busy={busy} onInstall={onInstall} onUpdate={onUpdate}
              onDetail={plugin => setSelectedMarketId(plugin.id)} /> : loading) },
        ]} />
      {!listDenied && <PluginExtensions />}
    </>}
    dialogs={<>
      {pendingInstall && !marketDenied && !listDenied && <PermissionConfirm
        key={`${pendingInstall.plugin.id}:${pendingInstall.version.packageSha256}:${pendingInstall.mode}`}
        plugin={pendingInstall.plugin} version={pendingInstall.version} mode={pendingInstall.mode}
        busy={installMutation.isPending} error={installMutation.error?.message}
        onConfirm={() => {
          setReceipt(null)
          installMutation.mutate(pendingInstall)
        }}
        onCancel={() => {
          setPendingInstall(null)
          installMutation.reset()
        }} />}
      {pendingUninstall && !listDenied && <UninstallConfirmView
        plugin={pendingUninstall} confirmed={uninstallConfirmed} onConfirmedChange={setUninstallConfirmed}
        busy={uninstallMutation.isPending} error={uninstallMutation.error?.message}
        onConfirm={() => {
          setReceipt(null)
          uninstallMutation.mutate(pendingUninstall)
        }}
        onCancel={() => {
          setPendingUninstall(null)
          uninstallMutation.reset()
        }} />}
    </>} />
}
