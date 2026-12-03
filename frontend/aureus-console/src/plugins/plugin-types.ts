import type { ComponentType, ReactNode } from 'react'

export type { PluginManifest, PluginPermission } from './plugin-manifest'

export interface PluginContext {
  readonly pluginId: string
  readonly runtime: {
    readonly react: typeof import('react')
    readonly router: typeof import('@tanstack/react-router')
    readonly query: typeof import('@tanstack/react-query')
  }
  readonly api: {
    readonly get: (path: string) => Promise<unknown>
  }
  readonly storage: {
    readonly get: (key: string) => string | null
    readonly set: (key: string, value: string) => void
    readonly remove: (key: string) => void
  }
  readonly i18n: { readonly locale: string }
  readonly theme: { readonly mode: 'light' | 'dark' }
  readonly registerRoute: (route: PluginRoute) => void
  readonly registerNavItem: (item: PluginNavigationItem) => void
  readonly registerPanel: (panel: PluginPanel) => void
  readonly registerSettingsSection: (section: PluginSettingsSection) => void
  readonly registerCommand: (command: PluginCommand) => void
}

export interface PluginHandle {
  readonly pluginId: string
  readonly dispose: () => void
}

export interface PluginContribution {
  readonly pluginId: string
  readonly id: string
}

export interface PluginRoute extends PluginContribution {
  readonly path: string
  readonly component: PluginComponent
}

export interface PluginNavigationItem extends PluginContribution {
  readonly label: string
  readonly href: string
}

export interface PluginPanel extends PluginContribution {
  readonly slot: string
  readonly component: PluginComponent
}

export interface PluginSettingsSection extends PluginContribution {
  readonly label: string
  readonly component: PluginComponent
}

export interface PluginCommand extends PluginContribution {
  readonly label: string
  readonly run: () => void | Promise<void>
}

export interface PluginModule {
  readonly activate: (context: PluginContext) => void | (() => void)
  readonly component: ComponentType<{ readonly context: PluginContext }>
}

export type PluginComponent = ComponentType<{ readonly context: PluginContext }>

export interface PluginRegistrations {
  readonly routes: readonly PluginRoute[]
  readonly navigation: readonly PluginNavigationItem[]
  readonly panels: readonly PluginPanel[]
  readonly settings: readonly PluginSettingsSection[]
  readonly commands: readonly PluginCommand[]
}

export type PluginRender = (node: ReactNode) => { unmount: () => void }
