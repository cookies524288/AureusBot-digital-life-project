import { Component, createElement, useSyncExternalStore, type ErrorInfo, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import type { PluginContext, PluginHandle, PluginManifest, PluginModule } from './plugin-types'
import { PluginRegistry } from './registries'

export interface PluginHost {
  mount(plugin: PluginManifest, container: HTMLElement, context: PluginContext): Promise<PluginHandle>
  unmount(handle: PluginHandle): void
}

export interface ReactPluginHost extends PluginHost {
  readonly kind: 'react'
}

export interface IframePluginHost extends PluginHost {
  readonly kind: 'iframe'
}

interface PluginPortalEntry {
  readonly pluginId: string
  readonly container: HTMLElement
  readonly node: ReactNode
  readonly onError: (error: Error) => void
}

export class PluginPortalStore {
  private readonly entries = new Map<string, PluginPortalEntry>()
  private listeners = new Set<() => void>()
  private snapshot: readonly PluginPortalEntry[] = []

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  readonly getSnapshot = () => this.snapshot

  set(entry: PluginPortalEntry) {
    if (this.entries.has(entry.pluginId)) throw new Error(`插件已挂载：${entry.pluginId}`)
    this.entries.set(entry.pluginId, entry)
    this.publish()
  }

  remove(pluginId: string) {
    if (this.entries.delete(pluginId)) this.publish()
  }

  private publish() {
    this.snapshot = Object.freeze([...this.entries.values()])
    for (const listener of this.listeners) listener()
  }
}

export class PluginBoundary extends Component<{
  readonly pluginId: string
  readonly onError: (error: Error) => void
  readonly children: ReactNode
}, { readonly failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(error: Error, _info: ErrorInfo) {
    this.props.onError(error)
  }

  render() {
    return this.state.failed
      ? createElement('div', { role: 'alert', 'data-plugin-error': this.props.pluginId }, '插件暂时无法显示。')
      : this.props.children
  }
}

export function PluginPortalOutlet({ store = pluginPortalStore }: { readonly store?: PluginPortalStore } = {}) {
  const entries = useSyncExternalStore(store.subscribe, store.getSnapshot)
  return createElement('div', { hidden: true, 'data-plugin-portal-outlet': '' }, entries.map(entry => createPortal(
    createElement(PluginBoundary, { pluginId: entry.pluginId, onError: entry.onError, children: entry.node }),
    entry.container,
    entry.pluginId,
  )))
}

export const pluginPortalStore = new PluginPortalStore()

export function createReactPluginHost(
  registry: PluginRegistry,
  portals: PluginPortalStore,
  loadModule: (plugin: PluginManifest) => Promise<PluginModule>,
  onPluginError: (pluginId: string, error: Error) => void,
): ReactPluginHost {
  const handles = new Map<string, PluginHandle>()
  const mounting = new Set<string>()
  return {
    kind: 'react',
    async mount(plugin, container, context) {
      if (plugin.ui.host !== 'react') throw new Error(`不支持插件宿主：${plugin.ui.host}`)
      if (plugin.id !== context.pluginId) throw new Error('插件上下文 ID 不匹配。')
      if (handles.has(plugin.id) || mounting.has(plugin.id)) throw new Error(`插件已挂载：${plugin.id}`)
      mounting.add(plugin.id)
      let cleanup: void | (() => void) = undefined
      try {
        const module = await loadModule(plugin)
        cleanup = module.activate(context)
        const handle: PluginHandle = {
          pluginId: plugin.id,
          dispose() {
            if (handles.get(plugin.id) !== handle) return
            handles.delete(plugin.id)
            portals.remove(plugin.id)
            registry.removePlugin(plugin.id)
            cleanup?.()
          },
        }
        handles.set(plugin.id, handle)
        portals.set({
          pluginId: plugin.id,
          container,
          node: createElement(module.component, { context }),
          onError: error => {
            let cleanupError: Error | undefined
            try {
              handle.dispose()
            } catch (failure) {
              cleanupError = toError(failure)
            }
            onPluginError(plugin.id, error)
            if (cleanupError) onPluginError(plugin.id, cleanupError)
          },
        })
        return handle
      } catch (error) {
        handles.delete(plugin.id)
        portals.remove(plugin.id)
        registry.removePlugin(plugin.id)
        try {
          cleanup?.()
        } catch (cleanupError) {
          onPluginError(plugin.id, toError(error))
          onPluginError(plugin.id, toError(cleanupError))
        }
        throw error
      } finally {
        mounting.delete(plugin.id)
      }
    },
    unmount(handle) {
      handle.dispose()
    },
  }
}

function toError(error: unknown): Error {
  return error instanceof Error ? error : new Error(String(error))
}

export function createIframePluginHost(): IframePluginHost {
  return {
    kind: 'iframe',
    async mount() {
      throw new Error('iframe 插件宿主尚未支持。')
    },
    unmount() {},
  }
}
