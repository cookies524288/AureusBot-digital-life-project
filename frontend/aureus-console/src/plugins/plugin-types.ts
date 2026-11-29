export interface PluginManifest {
  readonly id: string
  readonly host: 'react' | 'iframe'
}

export interface PluginContext {
  readonly pluginId: string
}

export interface PluginHandle {
  readonly pluginId: string
}

export interface PluginContribution {
  readonly pluginId: string
  readonly id: string
}
