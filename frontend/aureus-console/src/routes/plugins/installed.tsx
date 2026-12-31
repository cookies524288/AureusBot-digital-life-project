import { useLayoutEffect, useRef, useState } from 'react'

import type { MarketplacePlugin, MarketplaceVersion } from '../../plugins/marketplace-api'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import { usePluginContributions } from '../../plugins/PluginRuntime'
import {
  Badge, Button, Card, CardHeading, Dialog, EmptyState, Field, FilterBar, IconButton, Inline,
  Select, Stack, StatusStrip, Switch, Text,
} from '../../ui'
import { PreviewCard, PreviewList } from '../../ui/PreviewCard'
import { availableUpdate, installedAction, PackageActions, PackagePermissions, type PluginAction } from './marketplace'
import { PluginDetail } from './plugin-detail'
import { SnowLumaFeedback, snowLumaSummary, SnowLumaSwitch, type SnowLumaControl } from './snowluma'

const states = {
  loaded: { label: '加载成功', tone: 'ok' },
  loading: { label: '加载中', tone: 'info' },
  failed: { label: '启动失败', tone: 'danger' },
  idle: { label: '待打开', tone: 'accent' },
  disabled: { label: '未启用', tone: 'neutral' },
  unknown: { label: '状态未知', tone: 'warn' },
} as const
type State = keyof typeof states

function packageState(plugin: LocalPluginPackage, active: boolean, opening: boolean, failed: boolean): State {
  if (!plugin.enabled) return 'disabled'
  if (failed || plugin.backendState === 'failed') return 'failed'
  if (opening || plugin.backendState === 'starting' || plugin.backendState === 'restarting') return 'loading'
  if (plugin.backendState === 'running') return 'loaded'
  if (plugin.backendState !== 'none') return 'unknown'
  if (!plugin.uiCompatible) return 'failed'
  return active ? 'loaded' : 'idle'
}

function adapterState({ status, readError, loading, busy }: SnowLumaControl): State {
  if (loading || busy) return 'loading'
  if (!status || readError) return 'unknown'
  if (!status.enabled) return 'disabled'
  return status.running ? 'loaded' : 'failed'
}

interface Entry {
  plugin: LocalPluginPackage | null
  name: string
  category: string
  summary: string
  state: State
  active: boolean
  enabled?: boolean
  update?: ReturnType<typeof availableUpdate>
}

const emptyFilters = { search: '', updates: false, category: '', state: '' }
type Filters = typeof emptyFilters

function PluginFilters({ filters, onChange, categories, updatesUnavailable }: {
  filters: Filters; onChange: (filters: Filters) => void; categories: Set<string>; updatesUnavailable?: boolean
}) {
  const [open, setOpen] = useState(false)
  const { category, state, search, updates } = filters
  return <>
    <FilterBar label="搜索插件" placeholder="搜索插件名称、分类或简介" value={search}
      onValueChange={search => onChange({ ...filters, search })}
      filters={<Inline gap="sm">
        <Text>有更新</Text>
        <Switch aria-label="有更新" checked={updates} disabled={!updates && updatesUnavailable}
          onChange={() => onChange({ ...filters, updates: !updates })} />
        <IconButton label="更多筛选" icon="more" variant={category || state ? 'primary' : 'default'}
          aria-haspopup="dialog" onClick={() => setOpen(true)} />
      </Inline>} />
    {open && <Dialog open title="更多筛选" onOpenChange={setOpen}
      actions={<>
        <Button onClick={() => { onChange(emptyFilters); setOpen(false) }}>清除筛选</Button>
        <Button variant="primary" onClick={() => setOpen(false)}>完成</Button>
      </>}>
      <Stack>
        <Field label="分类">
          <Select value={category} onChange={event => onChange({ ...filters, category: event.target.value })}
            options={[{ value: '', label: '全部分类' }, ...Array.from(categories, value => ({ value, label: value }))]} />
        </Field>
        <Field label="状态">
          <Select value={state} onChange={event => onChange({ ...filters, state: event.target.value })}
            options={[{ value: '', label: '全部状态' },
              ...Object.entries(states).map(([value, { label }]) => ({ value, label }))]} />
        </Field>
      </Stack>
    </Dialog>}
  </>
}

function PluginSummary({ entries }: { entries: Entry[] }) {
  const enabled = entries.filter(item => item.enabled).length
  const disabled = entries.filter(item => item.enabled === false).length
  return <Card variant="summary" aria-label="插件状态概览">
    <StatusStrip items={entries.map(({ name, state }) => ({
      label: name + ' · ' + states[state].label, tone: states[state].tone,
    }))} />
    <Inline gap="sm">
      <Text>插件 {entries.length}</Text>
      <Badge tone="ok">启用 {enabled}</Badge>
      <Badge>禁用 {disabled}</Badge>
      <Badge tone="info">加载中 {entries.filter(item => item.state === 'loading').length}</Badge>
      <Badge tone="danger">启动失败 {entries.filter(item => item.state === 'failed').length}</Badge>
      {entries.some(item => item.state === 'unknown') &&
        <Badge tone="warn">状态未知 {entries.filter(item => item.state === 'unknown').length}</Badge>}
    </Inline>
  </Card>
}

function PackageWarning({ plugin }: { plugin: LocalPluginPackage }) {
  return <Stack gap="xs">
    {plugin.uiError && <Text role="alert">{plugin.uiError}</Text>}
    {(!plugin.trusted || !plugin.compatible || plugin.packageChanged) && <Text>{installedAction(plugin)}</Text>}
    {plugin.source === 'user' && plugin.compatible && !plugin.trusted && <PackagePermissions plugin={plugin} />}
  </Stack>
}

interface InstalledProps {
  plugins: readonly LocalPluginPackage[]
  market?: readonly MarketplacePlugin[]
  snow?: SnowLumaControl
  busy?: boolean
  onAction?: (action: PluginAction) => void
  onUpdate?: (plugin: MarketplacePlugin, version: MarketplaceVersion) => void
  active?: readonly LocalPluginPackage[]
  hasErrors?: boolean
  marketError?: string
}

type Selection = { id: string | null; tab: 'detail' | 'settings' | 'list' }

export function PluginListView({ plugins, snow, market, busy, active, onAction, onUpdate, hasErrors, marketError }: InstalledProps) {
  const runtime = usePluginContributions()
  const [filters, setFilters] = useState(emptyFilters)
  const [selected, select] = useState<Selection | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const official = new Map(market?.map(item => [item.id, item]))
  const entries: Entry[] = plugins.map(plugin => {
    const { id, name, category, summary } = plugin.manifest
    const opened = (active ?? runtime.active).some(item => item.manifest.id === id && item.source === plugin.source
      && item.packageSha256 === plugin.packageSha256)
    const state = packageState(plugin, opened, runtime.opening.has(id), runtime.errors.some(error => error.id === id))
    return {
      plugin, name, category: category ?? '通用扩展', summary: summary || official.get(id)?.summary || '暂无简介',
      enabled: plugin.enabled, active: opened, state, update: availableUpdate(plugin, official.get(id)),
    }
  })
  if (snow) entries.push({
    plugin: null, name: 'SnowLuma', category: '适配器', summary: snowLumaSummary,
    enabled: snow.status?.enabled, state: adapterState(snow), active: false,
  })
  function actions({ plugin, active, update }: Entry, detail = false) {
    if (!plugin) return snow && <Inline role="group" justify="end" gap="sm" aria-label="SnowLuma 操作">
      <IconButton icon="info" label="详情" onClick={() => select({ id: null, tab: 'detail' })} />
      <SnowLumaSwitch control={snow} />
    </Inline>
    return onAction && <PackageActions plugin={plugin} busy={busy} active={active} update={update} detail={detail}
      onAction={onAction} onDetail={detail ? undefined : () => select({ id: plugin.manifest.id, tab: 'detail' })}
      onUpdate={onUpdate} />
  }
  const current = selected && entries.find(item => (item.plugin?.manifest.id ?? null) === selected.id)
  useLayoutEffect(() => {
    if (selected && !current) select(null)
    else if (selected?.tab === 'list') trigger.current?.focus()
  }, [selected, Boolean(current)])
  if (current && selected.tab !== 'list' && snow) return <PluginDetail plugin={current.plugin} snow={snow}
    active={current.active} initialTab={selected.tab} actions={current.plugin && actions(current, true)}
    onBack={() => select({ id: selected.id, tab: 'list' })} />
  if (!entries.length) return <EmptyState role="status" title={hasErrors ? '没有可显示的插件。' : '尚未安装本地插件。'} />

  const search = filters.search.trim().toLowerCase()
  const visible = entries.filter(({ name, category, state, summary, plugin, update }) =>
    (!filters.updates || update) && (!filters.category || filters.category === category)
    && (!filters.state || filters.state === state)
    && [name, category, summary, plugin?.manifest.id].some(value => value?.toLowerCase().includes(search)))
  const groups = (Object.keys(states) as State[]).map(state => ({
    ...states[state], state, items: visible.filter(entry => entry.state === state),
  })).filter(group => group.items.length)
  const ordered = groups.flatMap(group => group.items)
  const categories = new Set(entries.map(item => item.category))
  if (filters.category) categories.add(filters.category)
  return <Stack>
    <PluginFilters filters={filters} onChange={setFilters} categories={categories} updatesUnavailable={!market} />
    {marketError && <Text role="alert">无法检查插件更新。{marketError}</Text>}
    {ordered.length > 0 ? <PluginSummary entries={ordered} />
      : <EmptyState role="status" title={filters.updates && !market ? '暂时无法检查更新。' : '没有符合筛选条件的插件。'} />}
    {groups.map(({ state, items, label, tone }) => {
      return <Stack key={state} gap="sm">
        <CardHeading title={<Badge tone={tone}>{label} · {items.length}</Badge>} level={2} />
        <PreviewList label="插件列表">
          {items.map(item => {
            const { plugin, name, category, summary, update } = item
            const manifest = plugin?.manifest
            return <PreviewCard key={manifest?.id ?? 'host:snowluma'} title={name} label={name + ' 设置'}
              layout="row" icon={plugin ? 'plugin' : 'link'} body={summary}
              badges={<><Badge>{category}</Badge><Badge tone={tone}>{label}</Badge>
                {update && <Badge tone="accent">有更新</Badge>}</>}
              details={plugin ? <>
                <Badge>v{plugin.manifest.version}</Badge>{plugin.manifest.id}
                <Badge>{plugin.source === 'builtin' ? '内置只读' : plugin.trusted ? '已确认' : '未确认'}</Badge>
                {!plugin.compatible && <Badge tone="warn">版本不兼容</Badge>}
                {plugin.trusted && !plugin.enabled && <Badge>已停用</Badge>}
                {plugin.enabled && state !== 'loaded' && <Badge>已启用</Badge>}
              </> : 'QQ 接入'}
              triggerRef={selected?.id === (manifest?.id ?? null) ? trigger : undefined}
              disabled={!onAction} onOpen={() => select({ id: manifest?.id ?? null, tab: 'settings' })}
              actions={actions(item)}
              footer={plugin ? (!plugin.trusted || !plugin.compatible || plugin.uiError || plugin.packageChanged)
                && <PackageWarning plugin={plugin} /> : snow && <SnowLumaFeedback control={snow} />} />
          })}
        </PreviewList>
      </Stack>
    })}
  </Stack>
}
