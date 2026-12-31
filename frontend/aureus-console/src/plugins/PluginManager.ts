import { ApiError } from '../lib/api'
import { getAuth, subscribeAuth } from '../lib/auth'
import type {
  Description, PluginCommand, PluginPanel, PluginRegistrations, PluginRoute, PluginSettingsSection,
} from './description'
import { activatePluginSnapshot, readIncrementalUpdates, type PluginListError } from './plugin-api'
import { canOpen, type LocalPluginPackage } from './plugin-manifest'

export type PluginOwner = PluginPanel | PluginRoute | PluginSettingsSection | PluginCommand
export type Projection = 'pending' | 'failed' | 'unavailable' | boolean

const statusDenied = '无权读取控制台运行状态，已停止加载插件界面。'

interface Opening {
  plugin: LocalPluginPackage
  session: ReturnType<typeof getAuth>
  controller: AbortController
  description?: Description
  projection?: Projection
  failure?: string
}

interface Snapshot extends PluginRegistrations {
  active: readonly LocalPluginPackage[]
  opening: ReadonlySet<string>
  errors: readonly PluginListError[]
  projections: ReadonlyMap<string, Projection>
}

export const emptySnapshot: Snapshot = {
  active: [], opening: new Set(), errors: [], projections: new Map(),
  routes: [], navigation: [], panels: [], settings: [], commands: [],
}

function samePackage(left: LocalPluginPackage, right: LocalPluginPackage) {
  const { ui } = left.manifest
  const current = right.manifest.ui
  return left.source === right.source && left.packageSha256 === right.packageSha256
    && left.manifest.version === right.manifest.version && ui.entry === current.entry
    && ui.permissions.length === current.permissions.length
    && ui.permissions.every((permission, index) => permission === current.permissions[index])
}

/** Each explicit open owns its controller and its complete registration set. */
export class PluginManager {
  private readonly openings = new Map<string, Opening>()
  private readonly listeners = new Set<() => void>()
  private snapshot = emptySnapshot
  private statusRevision = 0

  getSnapshot = () => this.snapshot

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  observeSession = () => {
    let session = getAuth()
    const unsubscribe = subscribeAuth(() => {
      if (getAuth() === session) return
      session = getAuth()
      this.close()
    })
    return () => {
      unsubscribe()
      this.close()
    }
  }

  private publish() {
    const openings = Array.from(this.openings.values())
    const descriptions = openings.flatMap(item => item.description ? [item.description] : [])
    const projections = new Map<string, Projection>()
    for (const { plugin, projection } of openings) {
      if (projection !== undefined) projections.set(plugin.manifest.id, projection)
    }
    this.snapshot = {
      active: openings.filter(item => !item.failure).map(item => item.plugin),
      opening: new Set(openings.filter(item => !item.failure && !item.description).map(item => item.plugin.manifest.id)),
      errors: openings.flatMap(({ plugin, failure }) => failure ? [{ id: plugin.manifest.id, reason: failure }] : []),
      projections,
      routes: descriptions.flatMap(item => item.routes),
      navigation: descriptions.flatMap(item => item.navigation),
      panels: descriptions.flatMap(item => item.panels),
      settings: descriptions.flatMap(item => item.settings),
      commands: descriptions.flatMap(item => item.commands),
    }
    this.listeners.forEach(listener => listener())
  }

  private current(item: Opening) {
    return !item.controller.signal.aborted && getAuth() === item.session && this.openings.get(item.plugin.manifest.id) === item
  }

  private fail(item: Opening, reason: string) {
    item.controller.abort()
    item.description = undefined
    item.projection = undefined
    item.failure = reason
  }

  async open(plugin: LocalPluginPackage) {
    const session = getAuth()
    const { id } = plugin.manifest
    const existing = this.openings.get(id)
    if (session.mode !== 'ready' || (existing && !existing.failure) || !canOpen(plugin)) return
    const revision = this.statusRevision
    const item: Opening = { plugin, session, controller: new AbortController() }
    this.openings.set(id, item)
    this.publish()
    try {
      const description = await activatePluginSnapshot(plugin, item.controller.signal)
      if (!this.current(item)) return
      if (description.readsStatus && revision !== this.statusRevision) {
        this.fail(item, statusDenied)
      } else {
        item.description = description
        if (description.readsStatus) return this.read(item)
      }
    } catch (error) {
      if (!this.current(item)) return
      this.fail(item, error instanceof Error && error.message ? error.message : '插件界面加载失败。')
    }
    this.publish()
  }

  async refresh(owner: PluginOwner) {
    const item = this.openings.get(owner.pluginId)
    const description = item?.description
    if (!item || !description?.readsStatus || item.projection === 'pending') return
    // Retained callbacks from an earlier open must not refresh a new instance of the same package.
    if (![...description.panels, ...description.routes, ...description.settings, ...description.commands].includes(owner)) return
    await this.read(item)
  }

  private async read(item: Opening) {
    if (!this.current(item)) return
    item.projection = 'pending'
    this.publish()
    try {
      const value = await readIncrementalUpdates(item.controller.signal)
      if (!this.current(item)) return
      item.projection = value ?? 'unavailable'
    } catch (error) {
      if (!this.current(item)) return
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        // Status belongs to the session, even when requested from just one of several open views.
        this.statusRevision++
        for (const opening of this.openings.values()) {
          if (opening.description?.readsStatus) this.fail(opening, statusDenied)
        }
      } else {
        item.projection = 'failed'
      }
    }
    this.publish()
  }

  stop(id: string) {
    const item = this.openings.get(id)
    if (!item) return
    this.openings.delete(id)
    item.controller.abort()
    this.publish()
  }

  reconcile(list: readonly LocalPluginPackage[]) {
    for (const [id, item] of this.openings) {
      const matches = list.filter(other => other.manifest.id === id)
      if (matches.length !== 1 || !canOpen(matches[0]) || !samePackage(item.plugin, matches[0])) this.stop(id)
    }
  }

  close() {
    for (const item of this.openings.values()) item.controller.abort()
    this.openings.clear()
    this.publish()
  }
}
