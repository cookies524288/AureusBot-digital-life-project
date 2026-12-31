import { isRecord } from './plugin-manifest'

type Row = Record<string, unknown>
type Identity = { readonly pluginId: string; readonly id: string }
type Fact = { label: string } & ({ value: string } | { binding: 'incremental_updates' })

export type HostAction = { kind: 'open_plugins' } | { kind: 'open_route'; route: string } | { kind: 'refresh_status' }
type ActionItem = { label: string; action: HostAction }
type Section = { type: 'text'; text: string }
  | { type: 'facts'; title: string; items: Fact[] }
  | { type: 'actions'; items: ActionItem[] }

type View = Identity & { sections: Section[] }
export type PluginRoute = View & { title: string; template: 'resource' | 'settings' | 'status'; path: string }
export type PluginPanel = View & { title: string; slot: 'plugins' }
export type PluginSettingsSection = View & { label: string }
export type PluginCommand = Identity & ActionItem
export type PluginNavigationItem = Identity & { label: string; href: string }

export interface PluginRegistrations {
  readonly routes: readonly PluginRoute[]
  readonly navigation: readonly PluginNavigationItem[]
  readonly panels: readonly PluginPanel[]
  readonly settings: readonly PluginSettingsSection[]
  readonly commands: readonly PluginCommand[]
}

export type Description = PluginRegistrations & { readonly readsStatus: boolean }
const pluginPath = /^\/extensions\/[a-z0-9][a-z0-9-]{0,63}(?:\/[a-z0-9][a-z0-9-]{0,63})*$/
const collectionLimit = 32
const itemLimit = 64
const labelLimit = 80
const valueLimit = 2000
const names = ['routes', 'navigation', 'panels', 'settings', 'commands'] as const

/** Only the verified owner and a closed set of normalized fields cross this boundary. */
export function parseDescription(input: unknown, pluginId: string, permissions: readonly string[]): Description {
  const root = '/extensions/' + pluginId
  const paths = new Set<string>()
  const links = new Set<string>()
  const references = new Map<string, string>()
  let refresh: string | undefined
  let readsStatus = false

  function invalid(field: string): never {
    throw new Error('插件 ' + pluginId + ' 的 description' + field + ' 无效。')
  }

  function object(value: unknown, at: string): Row {
    if (!isRecord(value)) invalid(at)
    return value
  }

  function fields(row: Row, at: string, ...keys: string[]) {
    if (Object.keys(row).length !== keys.length || !keys.every(key => Object.hasOwn(row, key))) invalid(at)
  }

  function text(value: unknown, at: string, limit = labelLimit): string {
    if (typeof value !== 'string' || !value.trim() || /[\ud800-\udfff]/u.test(value)
      || Array.from(value).length > limit) invalid(at)
    return value
  }

  function id(value: unknown, at: string): string {
    if (typeof value !== 'string' || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(value)) invalid(at)
    return value
  }

  function rows<T>(value: unknown, at: string, limit: number, parse: (row: Row, at: string) => T, allowEmpty = false): T[] {
    if (!Array.isArray(value) || value.length > limit || (!allowEmpty && !value.length)) invalid(at)
    return value.map((row, index) => {
      const location = at + '[' + index + ']'
      return parse(object(row, location), location)
    })
  }

  const source = object(input, '')
  if (!Object.hasOwn(source, 'schemaVersion') || source.schemaVersion !== 1) invalid('.schemaVersion')
  if (Object.keys(source).some(key => key !== 'schemaVersion' && !names.some(name => name === key))) invalid('')

  function collection<T>(name: typeof names[number], parse: (row: Row, at: string, identity: Identity) => T): T[] {
    const taken = new Set<string>()
    if (!Object.hasOwn(source, name)) return []
    return rows(source[name], '.' + name, collectionLimit, (row, at) => {
      const current = id(row.id, at + '.id')
      if (taken.has(current)) invalid(at + '.id')
      taken.add(current)
      return parse(row, at, { pluginId, id: current })
    }, true)
  }

  function action(value: unknown, at: string): HostAction {
    const row = object(value, at)
    if (row.kind === 'open_route') {
      fields(row, at, 'kind', 'route')
      const route = id(row.route, at + '.route')
      references.set(route, at + '.route')
      return { kind: row.kind, route }
    }
    fields(row, at, 'kind')
    if (row.kind === 'open_plugins') return { kind: row.kind }
    if (row.kind !== 'refresh_status') invalid(at + '.kind')
    refresh = at
    return { kind: row.kind }
  }

  function fact(row: Row, at: string): Fact {
    const label = text(row.label, at + '.label')
    if (Object.hasOwn(row, 'value')) {
      fields(row, at, 'label', 'value')
      return { label, value: text(row.value, at + '.value', valueLimit) }
    }
    fields(row, at, 'label', 'binding')
    if (row.binding !== 'incremental_updates' || !permissions.includes('console.read')) invalid(at + '.binding')
    readsStatus = true
    return { label, binding: row.binding }
  }

  function sections(value: unknown, path: string): Section[] {
    return rows<Section>(value, path + '.sections', collectionLimit, (row, at) => {
      if (row.type === 'text') {
        fields(row, at, 'type', 'text')
        return { type: row.type, text: text(row.text, at + '.text', valueLimit) }
      }
      if (row.type === 'facts') {
        fields(row, at, 'type', 'title', 'items')
        return { type: row.type, title: text(row.title, at + '.title'), items: rows(row.items, at + '.items', itemLimit, fact) }
      }
      if (row.type !== 'actions') invalid(at + '.type')
      fields(row, at, 'type', 'items')
      const items = rows(row.items, at + '.items', itemLimit, (item, key) => {
        fields(item, key, 'label', 'action')
        return { label: text(item.label, key + '.label'), action: action(item.action, key + '.action') }
      })
      return { type: row.type, items }
    })
  }

  const routes = collection<PluginRoute>('routes', (row, at, identity) => {
    fields(row, at, 'id', 'path', 'title', 'template', 'sections')
    const { path, template } = row
    if (typeof path !== 'string' || !pluginPath.test(path) || (path !== root && !path.startsWith(root + '/')) || paths.has(path)) invalid(at + '.path')
    paths.add(path)
    if (template !== 'resource' && template !== 'settings' && template !== 'status') invalid(at + '.template')
    return { ...identity, path, template, title: text(row.title, at + '.title'), sections: sections(row.sections, at) }
  })
  const destinations = new Map(routes.map(route => [route.id, route.path]))
  const navigation = collection('navigation', (row, at, identity) => {
    fields(row, at, 'id', 'label', 'route')
    const href = destinations.get(id(row.route, at + '.route'))
    if (!href || links.has(href)) invalid(at + '.route')
    links.add(href)
    return { ...identity, href, label: text(row.label, at + '.label') }
  })
  const panels = collection<PluginPanel>('panels', (row, at, identity) => {
    fields(row, at, 'id', 'slot', 'title', 'sections')
    if (row.slot !== 'plugins') invalid(at + '.slot')
    return { ...identity, slot: row.slot, title: text(row.title, at + '.title'), sections: sections(row.sections, at) }
  })
  const settings = collection('settings', (row, at, identity) => {
    fields(row, at, 'id', 'label', 'sections')
    return { ...identity, label: text(row.label, at + '.label'), sections: sections(row.sections, at) }
  })
  const commands = collection('commands', (row, at, identity) => {
    fields(row, at, 'id', 'label', 'action')
    return { ...identity, label: text(row.label, at + '.label'), action: action(row.action, at + '.action') }
  })
  if (!routes.length && !panels.length && !settings.length && !commands.length) invalid('')
  for (const [route, at] of references) if (!destinations.has(route)) invalid(at)
  if (refresh && !readsStatus) invalid(refresh)
  return { routes, panels, settings, commands, navigation, readsStatus }
}
