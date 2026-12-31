import { useMemo, useState, type ReactNode } from 'react'

import { canOpen, isGitHubRepository, type LocalPluginPackage } from '../../plugins/plugin-manifest'
import { usePluginContributions } from '../../plugins/PluginRuntime'
import { PluginContributionView } from '../../plugins/PluginViews'
import { Badge, Card, CardHeading, Facts, Grid, IconButton, Inline, NavItem, Section, Stack, Tabs, Text } from '../../ui'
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
  active?: boolean
  actions: ReactNode
}

export function PluginDetail({ plugin, snow, initialTab, onBack, active, actions }: PluginDetailProps) {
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
      { id: 'settings', label: '设置', content: tab === 'settings' && (plugin
        ? <PackageSettings plugin={plugin} active={active} actions={actions} />
        : <SnowLumaSettings control={snow} />) },
      { id: 'detail', label: '详情', content: tab === 'detail' &&
        <PackageDetails plugin={plugin} active={active} actions={actions} /> },
    ]} />
  </Stack>
}

type PackageProps = Pick<PluginDetailProps, 'actions' | 'active'>

function PackageControls({ plugin, active, actions, detail }: PackageProps & {
  plugin: LocalPluginPackage; detail?: boolean
}) {
  return <>
    {plugin.uiError && <Text role="alert">{plugin.uiError}</Text>}
    {(!plugin.uiError || !plugin.trusted || !plugin.enabled) && <Text>{installedAction(plugin, active)}</Text>}
    {(detail || !plugin.trusted) && <PackagePermissions plugin={plugin} />}
    {actions}
  </>
}

function PackageSettings({ plugin, active, actions }: PackageProps & { plugin: LocalPluginPackage }) {
  const { settings } = usePluginContributions()
  const { id } = plugin.manifest
  return <Stack gap="section">
    <Section aria-label="插件设置">
      <Stack gap="sm">
        <CardHeading title="插件设置" status={<Badge>{plugin.source === 'builtin' ? '内置只读' : '用户安装'}</Badge>} />
        <PackageControls plugin={plugin} active={active} actions={actions} />
      </Stack>
    </Section>
    {plugin.source === 'builtin' && id === 'meme-wiki' && <MemeCatalogSettings />}
    {active && canOpen(plugin) && settings.filter(section => section.pluginId === id).map(section =>
      <Section key={section.id} aria-label={section.label}>
        <CardHeading title={section.label} />
        <PluginContributionView contribution={section} />
      </Section>)}
  </Stack>
}

const adapterRepository = 'https://github.com/cookies524288/AureusBot-digital-life-project'
const adapterGuide = '请先单独安装 SnowLuma。开启适配器后，打开本机控制台登录 QQ，再按提示重启 Aureus。关闭时保留安装文件、账号和连接配置。'

function PackageDetails({ plugin, active, actions }: PackageProps & { plugin: LocalPluginPackage | null }) {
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
        {plugin && <PackageControls plugin={plugin} active={active} actions={actions} detail />}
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
