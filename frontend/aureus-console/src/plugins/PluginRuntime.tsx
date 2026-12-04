import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'

import { apiData } from '../lib/api'
import { currentTheme, subscribeTheme } from '../lib/theme'
import { PluginBoundary, PluginPortalOutlet, PluginPortalStore } from './PluginHost'
import { PluginManager } from './PluginManager'
import { createLocalPluginHosts } from './loader'
import { createPluginContext, PluginStorageBank } from './permissions'
import { activatePluginSnapshot, pluginListKey, setPluginEnabled, type PluginListError } from './plugin-api'
import type { LocalPluginPackage } from './plugin-manifest'
import type { PluginComponent, PluginContext } from './plugin-types'
import { PluginRegistry, pluginRegistries } from './registries'

function createRuntime(refreshList: () => Promise<void>) {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const storage = new PluginStorageBank()
  const contexts = new Map<string, PluginContext>()
  const packages = new Map<string, LocalPluginPackage>()
  const containers = new Map<string, HTMLElement>()
  const opening = new Set<string>()
  const stopping = new Set<string>()
  let errors: readonly PluginListError[] = []
  let active: readonly LocalPluginPackage[] = []
  let closed = false
  const listeners = new Set<() => void>()
  const notify = () => {
    active = [...packages.values()]
    listeners.forEach(listener => listener())
  }

  function stop(pluginId: string) {
    packages.delete(pluginId)
    contexts.delete(pluginId)
    containers.delete(pluginId)
    registry.removePlugin(pluginId)
    try {
      manager.deactivate(pluginId)
    } catch (error) {
      errors = [...errors.filter(item => item.id !== pluginId), { id: pluginId, reason: asError(error).message }]
    }
    notify()
  }

  function fail(pluginId: string, error: Error) {
    const plugin = packages.get(pluginId)
    if (!plugin) return
    errors = [...errors.filter(item => item.id !== pluginId), { id: pluginId, reason: error.message }]
    stop(pluginId)
    if (plugin.source === 'builtin') return
    stopping.add(pluginId)
    void setPluginEnabled(plugin, false, plugin.packageSha256).catch(failure => {
      errors = [...errors.filter(item => item.id !== pluginId), {
        id: pluginId,
        reason: `${error.message}；无法记录停用：${asError(failure).message}`,
      }]
      notify()
    }).finally(() => {
      stopping.delete(pluginId)
      void refreshList()
    })
  }

  const manager = new PluginManager({
    hosts: createLocalPluginHosts(registry, portals, fail, async manifest => {
      const plugin = packages.get(manifest.id)
      if (!plugin) throw new Error('插件已关闭。')
      const url = await activatePluginSnapshot(plugin)
      const isCurrent = () => packages.get(manifest.id) === plugin
      if (!isCurrent()) throw new Error('插件已关闭。')
      return { url, isCurrent }
    }),
    containerFor: id => containers.get(id)!,
    contextFor: plugin => contexts.get(plugin.manifest.id)!,
    onError: fail,
  })

  return {
    registry, portals, contexts, containers,
    subscribe(listener: () => void) { listeners.add(listener); return () => listeners.delete(listener) },
    getErrors: () => errors,
    getActive: () => active,
    fail,
    async open(plugin: LocalPluginPackage) {
      const id = plugin.manifest.id
      if (closed || packages.has(id) || opening.has(id) || stopping.has(id) || !plugin.enabled || !plugin.trusted
        || !plugin.compatible || plugin.packageChanged || plugin.manifest.ui.host !== 'react') return
      errors = errors.filter(item => item.id !== id)
      const container = document.createElement('div')
      const mode = currentTheme()
      container.classList.toggle('dark', mode === 'dark')
      container.dataset.theme = mode
      packages.set(id, plugin)
      containers.set(id, container)
      contexts.set(id, createPluginContext(plugin.manifest, registry, storage, {
        readApi: apiData,
        locale: document.documentElement.lang,
        theme: mode,
        isActive: () => packages.get(id) === plugin,
      }))
      opening.add(id)
      notify()
      try {
        await manager.activate(plugin)
        if (!packages.has(id)) manager.deactivate(id)
      } catch (error) {
        fail(id, asError(error))
      } finally {
        opening.delete(id)
      }
    },
    stop,
    reconcile(list: readonly LocalPluginPackage[]) {
      for (const [id, plugin] of packages) {
        if (!list.some(item => item.manifest.id === id && item.enabled && item.trusted
          && item.source === plugin.source && item.compatible && !item.packageChanged
          && item.packageSha256 === plugin.packageSha256)) stop(id)
      }
    },
    close() {
      closed = true
      for (const id of [...packages.keys()]) stop(id)
    },
  }
}

const Context = createContext<ReturnType<typeof createRuntime> | null>(null)
const noSubscribe = () => () => {}
const noRegistrations = () => pluginRegistries
const emptyErrors: readonly PluginListError[] = []
const noErrors = () => emptyErrors
const emptyActive: readonly LocalPluginPackage[] = []
const noActive = () => emptyActive

export function PluginRuntimeProvider({ children }: { readonly children: ReactNode }) {
  const queryClient = useQueryClient()
  const [runtime] = useState(() => createRuntime(() => queryClient.invalidateQueries({ queryKey: pluginListKey })))
  useEffect(() => {
    const syncContainers = () => {
      const mode = currentTheme()
      for (const container of runtime.containers.values()) {
        container.classList.toggle('dark', mode === 'dark')
        container.dataset.theme = mode
      }
    }
    syncContainers()
    const unsubscribe = subscribeTheme(syncContainers)
    return () => {
      unsubscribe()
      runtime.close()
    }
  }, [runtime])
  return <Context.Provider value={runtime}>
    {children}
    <PluginPortalOutlet store={runtime.portals} />
  </Context.Provider>
}

export function usePluginRuntime() { return useContext(Context) }

export function usePluginContributions() {
  const runtime = usePluginRuntime()
  return useSyncExternalStore(runtime?.registry.subscribe ?? noSubscribe, runtime?.registry.getSnapshot ?? noRegistrations, noRegistrations)
}

export function usePluginErrors() {
  const runtime = usePluginRuntime()
  return useSyncExternalStore(runtime?.subscribe ?? noSubscribe, runtime?.getErrors ?? noErrors, noErrors)
}

export function useActivePlugins() {
  const runtime = usePluginRuntime()
  return useSyncExternalStore(runtime?.subscribe ?? noSubscribe, runtime?.getActive ?? noActive, noActive)
}

export function PluginRoot({ plugin }: { readonly plugin: LocalPluginPackage }) {
  const runtime = usePluginRuntime()
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const container = runtime?.containers.get(plugin.manifest.id)
    if (container && host.current) {
      host.current.append(container)
      return () => container.remove()
    }
  }, [runtime, plugin])
  return <div ref={host} />
}

export function PluginContributionView({ pluginId, component: Component }: {
  readonly pluginId: string
  readonly component: PluginComponent
}) {
  const runtime = usePluginRuntime()
  const theme = useSyncExternalStore(subscribeTheme, currentTheme)
  const context = runtime?.contexts.get(pluginId)
  const activeContext = context && context.theme.mode !== theme ? { ...context, theme: { mode: theme } } : context
  return runtime && activeContext ? <PluginBoundary pluginId={pluginId} onError={error => runtime.fail(pluginId, error)}>
    <Component context={activeContext} />
  </PluginBoundary> : null
}

export function asError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error))
}
