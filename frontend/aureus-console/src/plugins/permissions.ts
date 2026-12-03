import * as react from 'react'
import * as router from '@tanstack/react-router'
import * as query from '@tanstack/react-query'

import type { PluginContext, PluginManifest, PluginPermission } from './plugin-types'
import type { PluginRegistry } from './registries'

export interface PluginContextOptions {
  readonly readApi: (path: string) => Promise<unknown>
  readonly locale: string
  readonly theme: 'light' | 'dark'
  readonly isActive?: () => boolean
}

export class PluginStorageBank {
  private readonly namespaces = new Map<string, Map<string, string>>()

  forPlugin(pluginId: string) {
    let values = this.namespaces.get(pluginId)
    if (!values) {
      values = new Map()
      this.namespaces.set(pluginId, values)
    }
    return {
      get: (key: string) => values?.get(key) ?? null,
      set: (key: string, value: string) => { values?.set(key, value) },
      remove: (key: string) => { values?.delete(key) },
    }
  }
}

export function createPluginContext(
  manifest: PluginManifest,
  registry: PluginRegistry,
  storageBank: PluginStorageBank,
  options: PluginContextOptions,
): PluginContext {
  const permissions = new Set(manifest.ui.permissions)
  const requirePermission = (permission: PluginPermission) => {
    if (!permissions.has(permission)) throw new Error(`插件未获准权限：${permission}`)
  }
  const ifActive = (action: () => void) => {
    if (options.isActive?.() ?? true) action()
  }

  return {
    pluginId: manifest.id,
    runtime: { react, router, query },
    api: {
      async get(path) {
        if (options.isActive?.() === false) throw new Error('插件已关闭。')
        requirePermission('console.read')
        if (path !== '/api/status') throw new Error('插件只读接口未获准。')
        return options.readApi(path)
      },
    },
    storage: storageBank.forPlugin(manifest.id),
    i18n: { locale: options.locale },
    theme: { mode: options.theme },
    registerRoute: route => ifActive(() => registry.register(manifest.id, 'routes', route)),
    registerNavItem: item => ifActive(() => registry.register(manifest.id, 'navigation', item)),
    registerPanel: panel => ifActive(() => registry.register(manifest.id, 'panels', panel)),
    registerSettingsSection: section => ifActive(() => registry.register(manifest.id, 'settings', section)),
    registerCommand: command => ifActive(() => registry.register(manifest.id, 'commands', command)),
  }
}

export function validatePluginPermissions(permissions: readonly string[]): permissions is readonly PluginPermission[] {
  return permissions.every(permission => permission === 'console.read')
}
