import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import { refreshAuth, requestLogin } from '../lib/auth'
import { PluginManager } from './PluginManager'
import type { LocalPluginPackage } from './plugin-manifest'

const plugin: LocalPluginPackage = {
  manifest: {
    id: 'demo', name: '合成插件', version: '1.2.0', apiVersion: '1', compatibility: { aureus: '*' },
    ui: { entry: 'entry.json', host: 'declarative', permissions: ['console.read'] },
  },
  packageSha256: 'a'.repeat(64), source: 'user', trusted: true, enabled: true,
  packageChanged: false, compatible: true, uiCompatible: true, uiError: null, backendPermissions: ['storage'],
}
const sections = [{ type: 'facts', title: '状态', items: [{ label: '增量', binding: 'incremental_updates' }] }]
const description = {
  schemaVersion: 1,
  routes: [{ id: 'home', title: '首页', path: '/extensions/demo', template: 'resource', sections }],
  navigation: [{ id: 'link', label: '入口', route: 'home' }],
  panels: [{ id: 'panel', title: '面板', slot: 'plugins', sections }],
  settings: [{ id: 'settings', label: '设置', sections }],
  commands: [{ id: 'refresh', label: '刷新', action: { kind: 'refresh_status' } }],
}
const response = { description, package_sha256: plugin.packageSha256 }
const mock = vi.fn<typeof fetch>()
let runtime: PluginManager
let unsubscribe: () => void

beforeEach(async () => {
  vi.stubGlobal('fetch', mock)
  mock.mockResolvedValueOnce(Response.json({ must_change_password: false }))
  await refreshAuth()
  mock.mockClear()
  runtime = new PluginManager()
  unsubscribe = runtime.observeSession()
})

afterEach(() => {
  unsubscribe()
  mock.mockReset()
  vi.unstubAllGlobals()
})

function counts() {
  const { routes, panels, settings, commands, navigation } = runtime.getSnapshot()
  return [routes, panels, settings, commands, navigation].map(items => items.length).join('')
}

test('the entire UI is registered atomically and sees only the exact projected boolean', async () => {
  const observed: string[] = []
  const cancel = runtime.subscribe(() => observed.push(counts()))
  mock.mockResolvedValueOnce(Response.json(response))
    .mockResolvedValueOnce(Response.json({ incremental_updates: false, hidden: 'not-for-display' }))
  await runtime.open(plugin)
  expect(mock.mock.calls.map(([path]) => path)).toEqual(['/api/plugins/demo/activate', '/api/status'])
  expect(JSON.parse(String(mock.mock.calls[0][1]?.body))).toEqual({
    package_sha256: plugin.packageSha256, source: 'user', manifest_version: '1.2.0',
  })
  expect(runtime.getSnapshot().projections.get('demo')).toBe(false)
  expect(JSON.stringify(runtime.getSnapshot())).not.toContain('not-for-display')
  runtime.stop('demo')
  expect(runtime.getSnapshot().projections.size).toBe(0)
  expect(observed).toEqual(['00000', '11111', '11111', '00000'])
  cancel()
})

test.each([
  { entry_url: '/old.js' }, { ...response, entry_url: '/old.js' }, { ...response, package_sha256: 'b'.repeat(64) },
  { ...response, description: { ...description, commands: [{ ...description.commands[0], handler: true }] } },
  { ...response, description: { ...description, navigation: [{ ...description.navigation[0], route: 'missing' }] } },
])('a rejected response grants no reads, never disables the package and leaves a sibling mounted', async invalid => {
  const sibling = { ...plugin, manifest: { ...plugin.manifest, id: 'other' } }
  mock.mockResolvedValueOnce(Response.json({ ...response, description: { schemaVersion: 1,
    commands: [{ id: 'back', label: '返回', action: { kind: 'open_plugins' } }] } }))
    .mockResolvedValueOnce(Response.json(invalid))
  await runtime.open(sibling)
  await runtime.open(plugin)
  expect(runtime.getSnapshot().active).toEqual([sibling])
  expect(runtime.getSnapshot().errors[0].id).toBe('demo')
  expect(counts()).toBe('00010')
  expect(mock.mock.calls.map(([path]) => path)).toEqual(['/api/plugins/other/activate', '/api/plugins/demo/activate'])
})

test('a binding without permission fails before the first read', async () => {
  mock.mockResolvedValueOnce(Response.json(response))
  await runtime.open({ ...plugin, manifest: { ...plugin.manifest, ui: { ...plugin.manifest.ui, permissions: [] } } })
  expect(runtime.getSnapshot().errors[0].reason).toContain('.binding')
  expect(counts()).toBe('00000')
  expect(mock).toHaveBeenCalledTimes(1)
})

test('no open without a ready session and an enabled trusted compatible package', async () => {
  for (const flags of [
    { enabled: false }, { trusted: false }, { uiCompatible: false }, { compatible: false }, { packageChanged: true },
  ]) await runtime.open({ ...plugin, ...flags })
  requestLogin()
  await runtime.open(plugin)
  expect(mock).not.toHaveBeenCalled()
})

test('a missing value is unavailable, read failures retry and denied refresh fully revokes', async () => {
  mock.mockResolvedValueOnce(Response.json(response))
    .mockResolvedValueOnce(Response.json({ unrelated: true }))
    .mockResolvedValueOnce(Response.json({ incremental_updates: 'true' }))
    .mockResolvedValueOnce(Response.json({ detail: 'not-for-display' }, { status: 500 }))
    .mockResolvedValueOnce(Response.json({ incremental_updates: true }))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
  await runtime.open(plugin)
  const command = runtime.getSnapshot().commands[0]
  const value = () => runtime.getSnapshot().projections.get('demo')
  expect(value()).toBe('unavailable')
  for (const state of ['unavailable', 'failed', true, undefined]) {
    const retry = runtime.refresh(command)
    expect(value()).toBe('pending')
    await runtime.refresh(command)
    await retry
    expect(value()).toBe(state)
  }
  expect(counts()).toBe('00000')
  expect(runtime.getSnapshot().errors[0].reason).toContain('无权读取')
  await runtime.refresh(command)
  expect(mock).toHaveBeenCalledTimes(6)
})

function delayed() {
  let resolve!: (value: Response) => void
  const promise = new Promise<Response>(done => { resolve = done })
  return { resolve, promise }
}

test('withdrawal during activation rejects late replies, even after reopen of the identical version', async () => {
  const late = delayed()
  mock.mockReturnValueOnce(late.promise)
    .mockResolvedValueOnce(Response.json(response))
    .mockResolvedValueOnce(Response.json({ incremental_updates: true }))
  const opening = runtime.open(plugin)
  expect(runtime.getSnapshot().opening.has('demo')).toBe(true)
  expect(counts()).toBe('00000')
  runtime.reconcile([{ ...plugin, enabled: false }])
  expect(runtime.getSnapshot().opening.size).toBe(0)
  expect(mock.mock.calls[0][1]?.signal?.aborted).toBe(true)
  await runtime.open(plugin)
  late.resolve(Response.json(response))
  await opening
  expect(mock).toHaveBeenCalledTimes(3)
  expect(runtime.getSnapshot().opening.size).toBe(0)
  expect(runtime.getSnapshot().projections.get('demo')).toBe(true)
  expect(counts()).toBe('11111')
})

test.each(['logout', 'close'] as const)('a late read and previous callback cannot affect a new open after %s', async mode => {
  const late = delayed()
  mock.mockResolvedValueOnce(Response.json(response)).mockReturnValueOnce(late.promise)
  const opening = runtime.open(plugin)
  await vi.waitFor(() => expect(counts()).toBe('11111'))
  const stale = runtime.getSnapshot().panels[0]
  if (mode === 'logout') requestLogin()
  else runtime.stop('demo')
  expect(mock.mock.calls[1][1]?.signal?.aborted).toBe(true)
  expect(counts()).toBe('00000')
  if (mode === 'close') {
    mock.mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({ incremental_updates: false }))
    await runtime.open(plugin)
    await runtime.refresh(stale)
  }
  late.resolve(Response.json({ incremental_updates: true }))
  await opening
  expect(runtime.getSnapshot().projections.get('demo')).toBe(mode === 'logout' ? undefined : false)
  expect(mock).toHaveBeenCalledTimes(mode === 'logout' ? 2 : 4)
})

test('source collision, package changes, lost permissions and removal revoke the whole snapshot', async () => {
  const duplicate = { ...plugin, source: 'builtin' as const }
  const manifest = plugin.manifest
  const lists: LocalPluginPackage[][] = [
    [], [duplicate], [plugin, duplicate], [{ ...plugin, trusted: false }], [{ ...plugin, uiCompatible: false }],
    [{ ...plugin, enabled: false }], [{ ...plugin, compatible: false }], [{ ...plugin, packageChanged: true }],
    [{ ...plugin, manifest: { ...manifest, version: '1.3.0' } }], [{ ...plugin, packageSha256: 'b'.repeat(64) }],
    [{ ...plugin, manifest: { ...manifest, ui: { ...manifest.ui, permissions: [] } } }],
  ]
  for (const list of lists) {
    mock.mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({ incremental_updates: true }))
    await runtime.open(plugin)
    await runtime.open(duplicate)
    runtime.reconcile([{ ...plugin }])
    expect(counts()).toBe('11111')
    runtime.reconcile(list)
    expect(counts()).toBe('00000')
    expect(runtime.getSnapshot().projections.size).toBe(0)
  }
  expect(mock).toHaveBeenCalledTimes(lists.length * 2)
})

test.each(['activation', 'status'])('%s errors are scoped to their source, revision and authorization', async phase => {
  for (const list of [
    [], [{ ...plugin, enabled: false }], [{ ...plugin, source: 'builtin' as const }],
    [{ ...plugin, manifest: { ...plugin.manifest, version: '2.0.0' } }], [{ ...plugin, packageSha256: 'b'.repeat(64) }],
  ]) {
    if (phase === 'activation') mock.mockResolvedValueOnce(Response.json({}))
    else mock.mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({}, { status: 403 }))
    await runtime.open(plugin)
    runtime.reconcile([{ ...plugin }])
    expect(runtime.getSnapshot().errors).toHaveLength(1)
    expect(runtime.getSnapshot().active).toHaveLength(0)
    runtime.reconcile(list)
    expect(runtime.getSnapshot().errors).toHaveLength(0)
    runtime.reconcile([plugin])
    expect(runtime.getSnapshot().errors).toHaveLength(0)
  }
})

test('an explicit retry clears only its own error and logout clears all residual issues', async () => {
  mock.mockResolvedValueOnce(Response.json({})).mockResolvedValueOnce(Response.json({}))
    .mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({ incremental_updates: true }))
  await runtime.open(plugin)
  await runtime.open({ ...plugin, manifest: { ...plugin.manifest, id: 'other' } })
  expect(runtime.getSnapshot().errors).toHaveLength(2)
  await runtime.open(plugin)
  expect(runtime.getSnapshot().errors.map(error => error.id)).toEqual(['other'])
  expect(counts()).toBe('11111')
  requestLogin()
  expect(runtime.getSnapshot().errors).toHaveLength(0)
  expect(counts()).toBe('00000')
})

test('status denial revokes all bound views atomically, including late reads and activations, but not static views', async () => {
  const make = (id: string) => ({ ...plugin, manifest: { ...plugin.manifest, id } })
  const bound = { ...response, description: { schemaVersion: 1, panels: description.panels } }
  const standalone = { ...response, description: { schemaVersion: 1,
    commands: [{ id: 'home', label: '返回', action: { kind: 'open_plugins' } }] } }
  const pendingRead = delayed()
  const pendingOpen = delayed()
  const pendingStatic = delayed()
  mock.mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({ incremental_updates: true }))
    .mockResolvedValueOnce(Response.json(standalone))
    .mockResolvedValueOnce(Response.json(bound)).mockReturnValueOnce(pendingRead.promise)
    .mockReturnValueOnce(pendingOpen.promise).mockReturnValueOnce(pendingStatic.promise)
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
  await runtime.open(plugin)
  await runtime.open(make('static'))
  const loading = runtime.open(make('pending'))
  await vi.waitFor(() => expect(runtime.getSnapshot().projections.get('pending')).toBe('pending'))
  const opening = runtime.open(make('unresolved'))
  const openingStatic = runtime.open(make('unresolved-static'))
  const observed: string[] = []
  const stop = runtime.subscribe(() => observed.push(counts()))
  await runtime.refresh(runtime.getSnapshot().routes[0])
  stop()
  expect(observed).toEqual(['12121', '00010'])
  expect(mock.mock.calls[4][1]?.signal?.aborted).toBe(true)
  expect(runtime.getSnapshot().projections.size).toBe(0)
  pendingOpen.resolve(Response.json(bound))
  pendingStatic.resolve(Response.json(standalone))
  pendingRead.resolve(Response.json({ incremental_updates: true }))
  await Promise.all([loading, opening, openingStatic])
  expect(mock).toHaveBeenCalledTimes(8)
  expect(runtime.getSnapshot().errors.map(item => item.id)).toEqual(['demo', 'pending', 'unresolved'])
  expect(runtime.getSnapshot().commands.map(item => item.pluginId)).toEqual(['static', 'unresolved-static'])
  expect(runtime.getSnapshot().projections.size).toBe(0)
  mock.mockResolvedValueOnce(Response.json(response)).mockResolvedValueOnce(Response.json({ incremental_updates: false }))
  await runtime.open(plugin)
  expect(runtime.getSnapshot().projections.get('demo')).toBe(false)
})
