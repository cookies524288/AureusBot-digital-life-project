import { useQuery } from '@tanstack/react-query'

import { fetchPluginList, type PluginListResponse } from '../../plugins/plugin-api'
import { useInitialReadWait } from '../../lib/wait'
import '../console-pages.css'
import './plugins.css'

export function PluginListView({ plugins, errors }: PluginListResponse) {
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
      : <ul className="plugin-list" aria-label="本地插件列表">
        {plugins.map(plugin => <li className="console-page-card plugin-card" key={plugin.manifest.id}>
          <header className="plugin-card-heading">
            <div><h2>{plugin.manifest.name}</h2><p>{plugin.manifest.id} · v{plugin.manifest.version}</p></div>
          </header>
          <dl className="plugin-card-status">
            <div><dt>兼容性</dt><dd data-state={plugin.compatible ? 'good' : 'warning'}>{plugin.compatible ? '兼容' : '不兼容'}</dd></div>
            <div><dt>信任状态</dt><dd data-state={plugin.trusted ? 'good' : 'muted'}>{plugin.trusted ? '已确认' : '未确认'}</dd></div>
            <div><dt>启用状态</dt><dd data-state={plugin.enabled ? 'good' : 'muted'}>{plugin.enabled ? '已启用' : '未启用'}</dd></div>
            {plugin.packageChanged && <div><dt>包内容</dt><dd data-state="warning">内容已变化</dd></div>}
          </dl>
        </li>)}
      </ul>}
  </>
}

export default function PluginsPage() {
  const query = useQuery({ queryKey: ['plugins', 'list'], queryFn: ({ signal }) => fetchPluginList(signal) })
  useInitialReadWait(query.isFetching, query.data !== undefined)

  return <section className="console-overview-page plugin-page" aria-labelledby="plugins-title">
    <header className="console-page-header">
      <div><h1 id="plugins-title">插件</h1><p>查看本地插件的清单、兼容性和当前状态。</p></div>
    </header>
    {query.isPending && <p role="status">正在读取插件清单…</p>}
    {query.error && <p className="console-page-error" role="alert">{query.error.message}</p>}
    {query.data && <PluginListView {...query.data} />}
  </section>
}
