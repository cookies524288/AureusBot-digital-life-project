import { createContext, useContext, useState, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'

import { createReactPluginHost, PluginPortalOutlet, PluginPortalStore } from '../../src/plugins/PluginHost'
import { readonlyExamplePlugin } from '../../src/plugins/example-readonly'
import { createPluginContext, PluginStorageBank } from '../../src/plugins/permissions'
import type { PluginContext, PluginHandle, PluginManifest, PluginModule } from '../../src/plugins/plugin-types'
import { PluginRegistry } from '../../src/plugins/registries'

const healthy: PluginManifest = {
  id: 'readonly-example', name: '只读示例', version: '1.0.0', apiVersion: '1',
  compatibility: { aureus: '*' }, ui: { entry: './index.js', host: 'react', permissions: [] },
}
const faulty: PluginManifest = { ...healthy, id: 'faulty-example', name: '故障示例' }
const renderError = new Error('合成插件渲染失败')
const cleanupError = new Error('合成插件清理失败')
const HostLabel = createContext('没有宿主上下文')
const ExampleCard = readonlyExamplePlugin.component

function HealthyCard({ context }: { readonly context: PluginContext }) {
  return <><p id="host-context">{useContext(HostLabel)}</p><ExampleCard context={context} /></>
}

function FaultyCard() {
  const [failed, setFailed] = useState(false)
  if (failed) throw renderError
  return <button type="button" id="fail-render" onClick={() => setFailed(true)}>触发渲染错误</button>
}

const faultyModule: PluginModule = {
  component: FaultyCard,
  activate(context) {
    context.registerPanel({
      pluginId: context.pluginId, id: 'faulty-card', slot: 'overview.cards', component: FaultyCard,
    })
    return () => { throw cleanupError }
  },
}

const registry = new PluginRegistry()
const portals = new PluginPortalStore()
const storage = new PluginStorageBank()
const reports: { pluginId: string, original: boolean, message: string }[] = []
const host = createReactPluginHost(registry, portals, async plugin =>
  plugin.id === healthy.id ? { ...readonlyExamplePlugin, component: HealthyCard } : faultyModule,
(pluginId, error) => {
  reports.push({ pluginId, original: error === renderError, message: error.message })
  document.getElementById('error-reports')!.textContent = JSON.stringify(reports)
})

let healthyHandle: PluginHandle

function Fixture() {
  const { navigation, panels } = useSyncExternalStore(registry.subscribe, registry.getSnapshot)
  return <HostLabel.Provider value="保留了宿主上下文">
    <h1>合成宿主</h1>
    <button type="button" id="disable-healthy" onClick={() => host.unmount(healthyHandle)}>停用健康插件</button>
    <ul id="contributions">
      {navigation.map(item => <li key={`nav-${item.pluginId}:${item.id}`}>{item.id}</li>)}
      {panels.map(panel => <li key={`panel-${panel.pluginId}:${panel.id}`}>{panel.id}</li>)}
    </ul>
    <output id="error-reports" />
    <PluginPortalOutlet store={portals} />
  </HostLabel.Provider>
}

async function mountPlugins() {
  const options = {
    readApi: async () => { throw new Error('合成夹具不读取真实 API') },
    locale: 'zh-CN',
    theme: 'light',
  } as const
  healthyHandle = await host.mount(healthy, document.getElementById('healthy-slot')!,
    createPluginContext(healthy, registry, storage, options))
  await host.mount(faulty, document.getElementById('faulty-slot')!,
    createPluginContext(faulty, registry, storage, options))
}

createRoot(document.getElementById('host-root')!).render(<Fixture />)
void mountPlugins()
