import type {
  PluginCommand,
  PluginNavigationItem,
  PluginPanel,
  PluginRegistrations,
  PluginRoute,
  PluginSettingsSection,
} from './plugin-types'

export type RegistrationKind = keyof PluginRegistrations

const coreRoutes = new Set([
  '/', '/auth', '/overview', '/timeline', '/chat', '/people', '/memory', '/memory/profiles',
  '/inbox', '/config', '/persona', '/keys', '/prompts', '/models', '/organs', '/learning', '/plugins',
])

const extensionPath = /^\/extensions\/[a-z0-9][a-z0-9-]{0,63}(?:\/[a-z0-9][a-z0-9-]{0,63})*$/

function isExtensionPath(pluginId: string, path: string): boolean {
  const prefix = `/extensions/${pluginId}`
  return extensionPath.test(path) && (path === prefix || path.startsWith(`${prefix}/`))
}

export class PluginRegistry {
  private readonly values: Record<RegistrationKind, Map<string, PluginRegistrations[RegistrationKind][number]>> = {
    routes: new Map(), navigation: new Map(), panels: new Map(), settings: new Map(), commands: new Map(),
  }
  private listeners = new Set<() => void>()
  private registrations = this.createSnapshot()

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  readonly getSnapshot = () => this.registrations

  register(pluginId: string, kind: 'routes', contribution: PluginRoute): void
  register(pluginId: string, kind: 'navigation', contribution: PluginNavigationItem): void
  register(pluginId: string, kind: 'panels', contribution: PluginPanel): void
  register(pluginId: string, kind: 'settings', contribution: PluginSettingsSection): void
  register(pluginId: string, kind: 'commands', contribution: PluginCommand): void
  register(pluginId: string, kind: RegistrationKind, contribution: PluginRegistrations[RegistrationKind][number]): void {
    validateId(pluginId, '插件 ID')
    validateId(contribution.id, '扩展 ID')
    if (contribution.pluginId !== pluginId) throw new Error('扩展所属插件不匹配。')
    if (kind === 'routes') {
      const route = contribution as PluginRoute
      if (coreRoutes.has(route.path)) throw new Error(`不能覆盖核心路由：${route.path}`)
      if (!isExtensionPath(pluginId, route.path)) {
        throw new Error('插件路由必须位于自身的 /extensions/<插件 ID>/ 命名空间。')
      }
      if (this.snapshot().routes.some(item => item.path === route.path)) throw new Error(`重复的插件路由：${route.path}`)
    }
    if (kind === 'navigation') {
      const item = contribution as PluginNavigationItem
      if (!isExtensionPath(pluginId, item.href)) {
        throw new Error('插件导航只能指向自身的扩展路径。')
      }
      if (this.snapshot().navigation.some(existing => existing.href === item.href)) throw new Error(`重复的插件导航：${item.href}`)
    }
    const key = `${pluginId}:${contribution.id}`
    if (this.values[kind].has(key)) throw new Error(`重复的插件扩展 ID：${key}`)
    this.values[kind].set(key, Object.freeze({ ...contribution }))
    this.publish()
  }

  removePlugin(pluginId: string): void {
    let changed = false
    for (const registry of Object.values(this.values)) {
      for (const [key, contribution] of registry) {
        if (contribution.pluginId === pluginId) changed = registry.delete(key) || changed
      }
    }
    if (changed) this.publish()
  }

  snapshot(): PluginRegistrations {
    return this.registrations
  }

  private createSnapshot(): PluginRegistrations {
    return Object.freeze({
      routes: Object.freeze([...this.values.routes.values()]) as readonly PluginRoute[],
      navigation: Object.freeze([...this.values.navigation.values()]) as readonly PluginNavigationItem[],
      panels: Object.freeze([...this.values.panels.values()]) as readonly PluginPanel[],
      settings: Object.freeze([...this.values.settings.values()]) as readonly PluginSettingsSection[],
      commands: Object.freeze([...this.values.commands.values()]) as readonly PluginCommand[],
    })
  }

  private publish() {
    this.registrations = this.createSnapshot()
    for (const listener of this.listeners) listener()
  }
}

export const pluginRegistries: PluginRegistrations = new PluginRegistry().snapshot()

function validateId(value: string, label: string): void {
  if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(value)) throw new Error(`${label}格式无效。`)
}
