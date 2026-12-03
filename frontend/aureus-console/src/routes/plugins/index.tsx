import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

import { confirmPlugin, fetchPluginList, pluginListKey, setPluginEnabled, type PluginListResponse } from '../../plugins/plugin-api'
import type { LocalPluginPackage } from '../../plugins/plugin-manifest'
import { useInitialReadWait } from '../../lib/wait'
import { asError, PluginContributionView, PluginRoot, useActivePlugins, usePluginContributions, usePluginErrors, usePluginRuntime } from '../../plugins/PluginRuntime'
import '../console-pages.css'
import './plugins.css'

type PluginAction = { plugin: LocalPluginPackage; action: 'confirm' | 'enable' | 'disable' | 'open' | 'close' }

interface PluginListProps extends PluginListResponse {
  readonly onAction?: (action: PluginAction) => void
  readonly busy?: boolean
  readonly active?: readonly LocalPluginPackage[]
}

export function PluginListView({ plugins, errors, onAction, busy, active = [] }: PluginListProps) {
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
      ? <p className="console-page-empty" role="status">{errors.length ? '没有可显示的插件。' : '尚未安装本地插件。'}</p>
      : <ul className="plugin-list" aria-label="插件列表">
        {plugins.map(plugin => <li className="console-page-card plugin-card" key={plugin.manifest.id}>
          <header className="plugin-card-heading">
            <div><h2>{plugin.manifest.name}</h2><p>{plugin.manifest.id} · v{plugin.manifest.version}</p></div>
          </header>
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
            {plugin.compatible && !plugin.trusted && <p className="plugin-digest">包摘要 <code>{plugin.packageSha256}</code></p>}
            <div className="plugin-card-actions">
              {plugin.source === 'user' && <>
                {plugin.compatible && !plugin.trusted && <button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'confirm' })}>确认并启用</button>}
                {plugin.compatible && plugin.trusted && !plugin.enabled && <button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'enable' })}>启用</button>}
                {(plugin.enabled || plugin.packageChanged || (plugin.trusted && !plugin.compatible)) && <button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'disable' })}>停用</button>}
              </>}
              {plugin.source === 'builtin' && active.some(item => item.manifest.id === plugin.manifest.id)
                ? <button type="button" onClick={() => onAction({ plugin, action: 'close' })}>关闭扩展</button>
                : plugin.enabled && plugin.manifest.ui.host === 'react' && <button type="button" disabled={busy} onClick={() => onAction({ plugin, action: 'open' })}>打开扩展</button>}
            </div>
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
  const query = useQuery({ queryKey: pluginListKey, queryFn: ({ signal }) => fetchPluginList(signal) })
  const mutation = useMutation({
    mutationFn: ({ plugin, action }: PluginAction) => action === 'confirm'
      ? confirmPlugin(plugin)
      : setPluginEnabled(plugin, action === 'enable'),
    onSuccess: (_result, { plugin, action }) => {
      if (action === 'disable') runtime?.stop(plugin.manifest.id)
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: pluginListKey }),
  })
  useEffect(() => {
    if (query.data) runtime?.reconcile(query.data.plugins)
  }, [query.data, runtime])
  useInitialReadWait(query.isFetching, query.data !== undefined)

  return <section className="console-overview-page plugin-page" aria-labelledby="plugins-title">
    <header className="console-page-header">
      <div><h1 id="plugins-title">插件</h1><p>查看本地插件的清单、兼容性和当前状态。</p></div>
    </header>
    {query.isPending && <p role="status">正在读取插件清单…</p>}
    {query.error && <p className="console-page-error" role="alert">{query.error.message}</p>}
    {mutation.error && <p className="console-page-error" role="alert">{mutation.error.message}</p>}
    {runtimeErrors.map(error => <p key={error.id} className="console-page-error" role="alert">{error.id} · {error.reason}</p>)}
    {query.data && <PluginListView {...query.data} active={active} onAction={action => {
      if (action.action === 'open') void runtime?.open(action.plugin)
      else if (action.action === 'close') runtime?.stop(action.plugin.manifest.id)
      else mutation.mutate(action)
    }} busy={mutation.isPending || query.isFetching} />}
    {active.map(plugin => <section key={`${plugin.manifest.id}:${plugin.packageSha256}`} className="console-page-card" aria-label={`${plugin.manifest.name} 扩展`}>
      <PluginRoot plugin={plugin} />
      {contributions.panels.filter(panel => panel.pluginId === plugin.manifest.id && panel.slot === 'plugins').map(panel =>
        <PluginContributionView key={panel.id} pluginId={panel.pluginId} component={panel.component} />,
      )}
    </section>)}
    {contributions.commands.length > 0 && <section className="console-page-card" aria-label="插件命令">
      <h2>插件命令</h2>
      {contributions.commands.map(command => <button key={`${command.pluginId}:${command.id}`} type="button" disabled={runningCommand !== null} onClick={async () => {
        setRunningCommand(command.id)
        try { await command.run() } catch (error) { runtime?.fail(command.pluginId, asError(error)) }
        finally { setRunningCommand(null) }
      }}>{command.label}</button>)}
    </section>}
  </section>
}
