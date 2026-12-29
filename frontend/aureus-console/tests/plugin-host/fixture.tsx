import { QueryClientProvider } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'

import { refreshAuth } from '../../src/lib/auth'
import { queryClient } from '../../src/lib/query'
import type { LocalPluginPackage } from '../../src/plugins/plugin-manifest'
import {
  PluginRuntimeProvider, useActivePlugins, usePluginContributions, usePluginErrors, usePluginRuntime,
} from '../../src/plugins/PluginRuntime'
import { PluginContributionView } from '../../src/plugins/PluginViews'

const ids = ['healthy', 'faulty', 'delayed', 'mixed']
const packages: LocalPluginPackage[] = ids.map((id, index) => ({
  manifest: { id, name: id, version: '1.0.0', apiVersion: '1', compatibility: { aureus: '*' },
    ui: { host: 'declarative', entry: 'entry.json', permissions: [] } },
  source: 'user', packageSha256: String(index + 1).repeat(64), compatible: true, backendPermissions: [],
  enabled: true, trusted: true, packageChanged: false, uiCompatible: true, uiError: null,
}))
const pending: Array<() => void> = []
const requests: string[] = []
Object.assign(window, { pending, requests })

window.fetch = async input => {
  const path = new URL(input instanceof Request ? input.url : String(input), location.href).pathname
  requests.push(path)
  if (path === '/api/status') return Response.json({ must_change_password: false })
  if (path === '/api/plugins') {
    return Response.json({ plugins: packages.map(item => ({
      manifest: item.manifest, source: item.source, manifest_version: item.manifest.version,
      package_sha256: item.packageSha256, enabled: true, trusted: true, compatible: true,
      ui_compatible: true, ui_error: null, backend_permissions: [], package_changed: false,
    })), errors: [] })
  }
  const item = packages.find(({ manifest }) => path === '/api/plugins/' + manifest.id + '/activate')
  if (!item) throw Error('非预期请求 ' + path)
  const { id } = item.manifest
  const sequence = pending.length
  if (id === 'delayed') await new Promise<void>(resolve => pending.push(resolve))
  const panels = [{ id: 'card', title: '观察记录', slot: 'plugins',
    sections: [{ type: 'text', text: id + '-' + sequence }] }]
  return Response.json({
    package_sha256: item.packageSha256,
    description: { schemaVersion: 1, panels, ...(id === 'faulty'
      ? { commands: [{ id: 'invalid', label: '不应注册', action: { kind: 'unknown' } }] } : {}) },
    ...(id === 'mixed' ? { entry_url: '/plugins/mixed/' + item.packageSha256 + '/entry.js' } : {}),
  })
}

function Host() {
  const runtime = usePluginRuntime()!
  const active = useActivePlugins()
  const { panels, commands } = usePluginContributions()
  const errors = usePluginErrors()
  return <>
    <h1>合成宿主</h1>
    {packages.map(item => {
      const id = item.manifest.id
      return <section key={id}>
        {active.some(plugin => plugin.manifest.id === id)
          ? <button onClick={() => runtime.stop(id)}>关闭 {id}</button>
          : <button onClick={() => void runtime.open(item)}>打开 {id}</button>}
        <button onClick={() => runtime.reconcile(packages.map(plugin =>
          plugin === item ? { ...plugin, enabled: false } : plugin))}>停用 {id}</button>
      </section>
    })}
    <ol id="contributions">
      {panels.map(panel => <li key={panel.pluginId} data-owner={panel.pluginId}>
        <PluginContributionView contribution={panel} />
      </li>)}
      {commands.map(command => <li key={command.pluginId}>{command.label}</li>)}
    </ol>
    {errors.map(error => <p role="alert" key={error.id}>{error.id} {error.reason}</p>)}
  </>
}

void refreshAuth().then(() => {
  createRoot(document.getElementById('host-root')!).render(
    <QueryClientProvider client={queryClient}>
      <PluginRuntimeProvider><Host /></PluginRuntimeProvider>
    </QueryClientProvider>,
  )
})
