import type { LocalPluginPackage, PluginHosts } from './loader'
import { activateLocalPlugin } from './loader'
import type { PluginContext, PluginHandle } from './plugin-types'
import { fetchPluginList, type PluginListError } from './plugin-api'

export interface PluginManagerOptions {
  readonly hosts: PluginHosts
  readonly containerFor: (pluginId: string) => HTMLElement
  readonly contextFor: (plugin: LocalPluginPackage) => PluginContext
  readonly onError: (pluginId: string, error: Error) => void
}

export class PluginManager {
  private readonly handles = new Map<string, PluginHandle>()

  constructor(private readonly options: PluginManagerOptions) {}

  async load(fetchList: () => ReturnType<typeof fetchPluginList> = fetchPluginList): Promise<readonly PluginListError[]> {
    const response = await fetchList()
    return [...response.errors, ...await this.synchronize(response.plugins)]
  }

  async synchronize(plugins: readonly LocalPluginPackage[]): Promise<readonly PluginListError[]> {
    const errors: PluginListError[] = []
    for (const [pluginId, handle] of this.handles) {
      const plugin = plugins.find(candidate => candidate.manifest.id === pluginId)
      if (!plugin || !isActivatable(plugin)) {
        this.handles.delete(pluginId)
        try {
          this.options.hosts.react.unmount(handle)
        } catch (error) {
          const normalized = toError(error)
          this.options.onError(pluginId, normalized)
          errors.push({ id: pluginId, reason: normalized.message })
        }
      }
    }
    for (const plugin of plugins) {
      const error = await this.activate(plugin)
      if (error) errors.push(error)
    }
    return errors
  }

  async activate(plugin: LocalPluginPackage): Promise<PluginListError | undefined> {
    const pluginId = plugin.manifest.id
    if (!isActivatable(plugin) || this.handles.has(pluginId)) return
    let reported = false
    try {
      const handle = await activateLocalPlugin(
        plugin,
        this.options.containerFor(pluginId),
        this.options.contextFor(plugin),
        this.options.hosts,
        error => {
          reported = true
          this.options.onError(pluginId, error)
        },
      )
      this.handles.set(pluginId, handle)
    } catch (error) {
      const normalized = toError(error)
      if (!reported) this.options.onError(pluginId, normalized)
      return { id: pluginId, reason: normalized.message }
    }
  }

  deactivate(pluginId: string): void {
    const handle = this.handles.get(pluginId)
    if (!handle) return
    this.handles.delete(pluginId)
    this.options.hosts.react.unmount(handle)
  }

  deactivateAll(): void {
    for (const pluginId of [...this.handles.keys()]) {
      try {
        this.deactivate(pluginId)
      } catch (error) {
        this.options.onError(pluginId, toError(error))
      }
    }
  }
}

function isActivatable(plugin: LocalPluginPackage): boolean {
  return plugin.trusted && plugin.enabled && plugin.compatible && !plugin.packageChanged
}

function toError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error))
}
