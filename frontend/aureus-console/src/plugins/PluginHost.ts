import type { PluginContext, PluginHandle, PluginManifest } from './plugin-types'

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
