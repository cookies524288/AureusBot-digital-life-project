import { useLayoutEffect, useMemo, useState, type ReactNode } from 'react'

import { canOpen, isGitHubRepository, type LocalPluginPackage } from '../../plugins/plugin-manifest'
import { usePluginContributions, usePluginRuntime } from '../../plugins/PluginRuntime'
import { PluginActionView, PluginContributionView, PluginRouteContext } from '../../plugins/PluginViews'
import { Badge, Card, CardHeading, Facts, Grid, IconButton, Inline, NavItem, SettingsLayout, Stack, Tabs, Text } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { Markdown } from '../../ui/Markdown'
import { installedAction, PackagePermissions } from './marketplace'
import { MemeCatalogSettings } from './meme-catalog'
import { readmeResources } from './readme-resources'
import { SnowLumaSettings, snowLumaSummary, type SnowLumaControl } from './snowluma'

interface PluginDetailProps {
  plugin: LocalPluginPackage | null
  snow: SnowLumaControl
  initialTab: 'settings' | 'detail'
  onBack: () => void
  actions: ReactNode
}

export function PluginDetail({ plugin, snow, initialTab, onBack, actions }: PluginDetailProps) {
  const [tab, setTab] = useState<string>(initialTab)
  const name = plugin?.manifest.name ?? 'SnowLuma'
  const enabled = plugin ? plugin.enabled : snow.status?.enabled
  return <Stack>
    <Inline gap="sm">
      <IconButton icon="chevronLeft" label="返回已安装" autoFocus onClick={onBack} />
      <CardHeading level={2} title={name} />
      {plugin && <Badge>v{plugin.manifest.version}</Badge>}
      {enabled !== undefined && <Badge tone={enabled ? 'ok' : 'neutral'}>
        {enabled ? '已启用' : plugin && !plugin.trusted ? '未启用' : '已停用'}
      </Badge>}
    </Inline>
    <Tabs aria-label="插件子页" value={tab} onValueChange={setTab} items={[
      { id: 'settings', label: '设置', content: tab === 'settings' &&
        <PluginSettings plugin={plugin} snow={snow} onBack={onBack} actions={actions} /> },
      { id: 'detail', label: '详情', content: tab === 'detail' &&
        <PackageDetails plugin={plugin} actions={actions} /> },
    ]} />
  </Stack>
}

type PackageProps = Pick<PluginDetailProps, 'actions'>

function PackageControls({ plugin, actions, detail }: PackageProps & {
  plugin: LocalPluginPackage; detail?: boolean
}) {
  const notice = installedAction(plugin)
  return <>
    {plugin.uiError && <Text role="alert">{plugin.uiError}</Text>}
    {notice && <Text>{notice}</Text>}
    {(detail || !plugin.trusted) && <PackagePermissions plugin={plugin} />}
    {actions}
  </>
}

interface PluginSection {
  key: string
  title: string
  description?: string
  keywords?: string[]
  body: ReactNode
}

function PluginSettings({ plugin, actions, onBack, snow }: Omit<PluginDetailProps, 'initialTab'>) {
  const [search, setSearch] = useState('')
  const [selected, select] = useState('')
  const runtime = usePluginRuntime()
  const content = usePluginContributions()
  const active = plugin && canOpen(plugin) ? plugin : null
  const id = active?.manifest.id
  useLayoutEffect(() => {
    if (!runtime || !active) return
    void runtime.open(active)
    return () => runtime.stop(active.manifest.id)
  }, [runtime, id, active?.source, active?.packageSha256, active?.manifest.version,
    active?.manifest.ui.entry, JSON.stringify(active?.manifest.ui.permissions)])

  const tabs: PluginSection[] = []
  if (!plugin) tabs.push({
    key: 'qq', title: 'QQ 接入', description: snowLumaSummary,
    keywords: ['启用 SnowLuma', '打开 SnowLuma 控制台'], body: <SnowLumaSettings control={snow} />,
  })
  if (plugin?.source === 'builtin' && plugin.manifest.id === 'meme-wiki') tabs.push({
    key: 'catalog', title: '上游梗词库', description: plugin.manifest.summary,
    keywords: ['启用上游词库查询', '自动联网更新词库', 'QQ 维护员指令', '查询通用梗'], body: <MemeCatalogSettings />,
  })

  const owned = (item: { pluginId: string }) => item.pluginId === id
  const error = content.errors.find(item => item.id === id)
  const opening = id && content.opening.has(id)
  if (active && !error && !opening) {
    for (const [kind, views] of [
      ['settings', content.settings], ['panel', content.panels], ['route', content.routes],
    ] as const) {
      for (const view of views.filter(owned)) {
        const keywords = view.sections.flatMap(section => section.type === 'text' ? [section.text]
          : section.type === 'facts' ? [section.title, ...section.items.map(item => item.label)]
            : section.items.map(item => item.label))
        if ('path' in view) {
          for (const link of content.navigation.filter(owned)) {
            if (link.href === view.path) keywords.push(link.label)
          }
        }
        tabs.push({
          key: kind + ':' + view.id, title: 'label' in view ? view.label : view.title, keywords,
          body: <PluginContributionView contribution={view} onBack={onBack} />,
        })
      }
    }
    const commands = content.commands.filter(owned)
    if (commands.length) tabs.push({
      key: 'commands', title: '插件命令', keywords: commands.map(command => command.label),
      body: <Inline>{commands.map(command => <PluginActionView key={command.id} owner={command}
        label={command.label} action={command.action} onBack={onBack} />)}</Inline>,
    })
  }
  const hasSettings = tabs.length > 0
  if (plugin && (plugin.source === 'user' || !hasSettings || error || plugin.uiError || installedAction(plugin))) {
    tabs.push({
      key: 'general', title: '插件管理', description: plugin.manifest.summary,
      body: <Stack>
        <PackageControls plugin={plugin} actions={actions} />
        {error ? <Text role="alert">{error.reason}</Text> : opening ? <Text role="status">正在加载插件界面…</Text>
          : !hasSettings && !plugin.uiError && !installedAction(plugin) && <Text>此插件没有其他可配置项。</Text>}
      </Stack>,
    })
  }

  const current = tabs.find(item => item.key === selected) ?? tabs[0]
  const query = search.trim().toLowerCase()
  const matches = query ? tabs.filter(item => [item.title, item.description, ...(item.keywords ?? [])]
    .some(value => value?.toLowerCase().includes(query)))
    .map(item => ({ key: item.key, title: item.title, path: [plugin?.manifest.name ?? 'SnowLuma'] })) : []
  return <SettingsLayout embedded tabs={tabs} selected={current.key} selectSection={select} draftCounts={new Map()}
      searchLabel="搜索设置" search={search} setSearch={setSearch} matches={matches}
      locate={match => select(match.key)} busy={false}>
      <PluginRouteContext value={route => select('route:' + route)}>
        {current.body}
      </PluginRouteContext>
    </SettingsLayout>
}

const adapterRepository = 'https://github.com/cookies524288/AureusBot-digital-life-project'
const adapterGuide = '请先单独安装 SnowLuma。开启适配器后，打开本机控制台登录 QQ，再按提示重启 Aureus。关闭时保留安装文件、账号和连接配置。'

function PackageDetails({ plugin, actions }: PackageProps & { plugin: LocalPluginPackage | null }) {
  const resources = useMemo(() => plugin ? readmeResources(plugin) : undefined, [plugin])
  const manifest = plugin?.manifest
  const repository = manifest ? manifest.repository : adapterRepository
  const summary = manifest ? manifest.summary : snowLumaSummary
  return <Grid columns={2}>
    <Stack>
      <Card aria-label="已安装详情"><Stack gap="sm">
        <CardHeading title="插件详情" />
        {summary && <Text>{summary}</Text>}
        <Facts items={[
          { label: '插件 ID', value: manifest?.id },
          { label: '版本', value: manifest?.version },
          { label: '分类', value: manifest ? manifest.category ?? '通用扩展' : '适配器' },
          { label: '来源', value: !plugin ? '本机托管' : plugin.source === 'builtin' ? '内置只读' : '用户安装' },
          { label: '作者', value: manifest?.author },
          { label: '许可证', value: manifest?.license },
        ]} />
        {plugin && <PackageControls plugin={plugin} actions={actions} detail />}
        {isGitHubRepository(repository) && <Inline>
          <NavItem href={repository} target="_blank" rel="noopener noreferrer">
            <Icon name="link" />打开 GitHub 仓库
          </NavItem>
        </Inline>}
      </Stack></Card>
      <Card><CardHeading title="市场反馈" /></Card>
    </Stack>
    <Card><Stack gap="sm">
      <CardHeading title="README" />
      {plugin?.readmeError ? <Text role="alert">{plugin.readmeError}</Text>
        : plugin?.readme ? <Markdown key={[plugin.source, plugin.manifest.id, plugin.packageSha256].join(':')}
          resources={resources}>{plugin.readme}</Markdown>
          : <Text preserve>{plugin ? '插件未提供 README。' : adapterGuide}</Text>}
    </Stack></Card>
  </Grid>
}
