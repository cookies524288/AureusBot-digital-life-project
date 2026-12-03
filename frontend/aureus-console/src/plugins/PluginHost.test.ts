import { expect, expectTypeOf, test, vi } from 'vitest'

import { createIframePluginHost, createReactPluginHost, PluginPortalStore } from './PluginHost'
import type { IframePluginHost, PluginHost, ReactPluginHost } from './PluginHost'
import { createPluginContext, PluginStorageBank } from './permissions'
import type { PluginContext, PluginHandle, PluginManifest, PluginModule } from './plugin-types'
import { PluginRegistry, pluginRegistries } from './registries'

const manifest: PluginManifest = {
  id: 'demo', name: '合成插件', version: '1.0.0', apiVersion: '1', compatibility: { aureus: '*' },
  ui: { entry: './entry.js', host: 'react', permissions: [] },
}

function contextFor(plugin: PluginManifest, registry: PluginRegistry) {
  return createPluginContext(plugin, registry, new PluginStorageBank(), {
    readApi: vi.fn(), locale: 'zh-CN', theme: 'light',
  })
}

function exampleModule(cleanup?: () => void): PluginModule {
  return {
    activate(context) {
      context.registerPanel({ pluginId: context.pluginId, id: 'panel', slot: 'plugins', component: () => null })
      return cleanup
    },
    component: () => null,
  }
}

test('声明同进程与 iframe 宿主接口，但不注册或加载插件', () => {
  expectTypeOf<ReactPluginHost['kind']>().toEqualTypeOf<'react'>()
  expectTypeOf<IframePluginHost['kind']>().toEqualTypeOf<'iframe'>()
  expectTypeOf<PluginHost['mount']>().parameters.toEqualTypeOf<[PluginManifest, HTMLElement, PluginContext]>()
  expectTypeOf<PluginHost['mount']>().returns.toEqualTypeOf<Promise<PluginHandle>>()
  expectTypeOf<PluginHost['unmount']>().parameters.toEqualTypeOf<[PluginHandle]>()
  expect(pluginRegistries).toEqual({ routes: [], navigation: [], panels: [], settings: [], commands: [] })
  expect(Object.isFrozen(pluginRegistries.routes)).toBe(true)
})

test('iframe 宿主占位明确报未支持，react 宿主拒绝 iframe 清单', async () => {
  const registry = new PluginRegistry()
  const iframe = createIframePluginHost()
  await expect(iframe.mount(manifest, {} as HTMLElement, contextFor(manifest, registry)))
    .rejects.toThrow('iframe 插件宿主尚未支持。')

  const react = createReactPluginHost(
    registry,
    new PluginPortalStore(),
    async () => exampleModule(),
    vi.fn(),
  )
  await expect(react.mount(
    { ...manifest, ui: { ...manifest.ui, host: 'iframe' } },
    {} as HTMLElement,
    contextFor(manifest, registry),
  )).rejects.toThrow('不支持插件宿主：iframe')
})

test('同 ID 并发挂载不影响首次挂载或其他插件', async () => {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const other = { ...manifest, id: 'other' }
  let finishImport!: (module: PluginModule) => void
  const pendingImport = new Promise<PluginModule>(resolve => { finishImport = resolve })
  const load = vi.fn((plugin: PluginManifest) => plugin.id === manifest.id ? pendingImport : Promise.resolve(exampleModule()))
  const host = createReactPluginHost(registry, portals, load, vi.fn())
  const container = {} as HTMLElement
  const first = host.mount(manifest, container, contextFor(manifest, registry))
  await expect(host.mount(manifest, {} as HTMLElement, contextFor(manifest, registry)))
    .rejects.toThrow('插件已挂载：demo')
  await host.mount(other, {} as HTMLElement, contextFor(other, registry))
  finishImport(exampleModule())
  await first

  expect(load.mock.calls.map(([plugin]) => plugin.id)).toEqual(['demo', 'other'])
  expect(portals.getSnapshot()).toMatchObject([{ pluginId: 'other' }, { pluginId: 'demo', container }])
  expect(registry.snapshot().panels.map(panel => panel.pluginId)).toEqual(['other', 'demo'])
})

test('模块导入失败后释放同 ID 挂载保护', async () => {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const failure = new Error('合成导入失败')
  const load = vi.fn(async () => exampleModule()).mockRejectedValueOnce(failure)
  const host = createReactPluginHost(registry, portals, load, vi.fn())
  const container = {} as HTMLElement
  const context = contextFor(manifest, registry)
  await expect(host.mount(manifest, container, context)).rejects.toBe(failure)
  await host.mount(manifest, container, context)
  expect(portals.getSnapshot()).toHaveLength(1)
})

test('渲染报错后依旧上报原错误，即使清理抛错也只卸载故障插件', async () => {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const other = { ...manifest, id: 'other' }
  const renderError = new Error('合成渲染失败')
  const cleanupError = new Error('合成清理失败')
  const cleanup = vi.fn(() => { throw cleanupError })
  const report = vi.fn()
  const host = createReactPluginHost(registry, portals, async plugin =>
    exampleModule(plugin.id === manifest.id ? cleanup : undefined), report)
  const handle = await host.mount(manifest, {} as HTMLElement, contextFor(manifest, registry))
  await host.mount(other, {} as HTMLElement, contextFor(other, registry))

  expect(() => portals.getSnapshot()[0].onError(renderError)).not.toThrow()
  expect(report.mock.calls).toEqual([['demo', renderError], ['demo', cleanupError]])
  host.unmount(handle)
  expect(cleanup).toHaveBeenCalledOnce()
  expect(portals.getSnapshot()).toMatchObject([{ pluginId: 'other' }])
  expect(registry.snapshot().panels.map(panel => panel.pluginId)).toEqual(['other'])
})

test('挂载回滚时清理失败不盖过原始挂载异常', async () => {
  const registry = new PluginRegistry()
  const portals = new PluginPortalStore()
  const mountError = new Error('合成挂载失败')
  const cleanupError = new Error('合成清理失败')
  const report = vi.fn()
  vi.spyOn(portals, 'set').mockImplementationOnce(() => { throw mountError })
  const host = createReactPluginHost(registry, portals, async () =>
    exampleModule(() => { throw cleanupError }), report)

  await expect(host.mount(manifest, {} as HTMLElement, contextFor(manifest, registry))).rejects.toBe(mountError)
  expect(report.mock.calls).toEqual([['demo', mountError], ['demo', cleanupError]])
  expect(portals.getSnapshot()).toEqual([])
  expect(registry.snapshot().panels).toEqual([])
})
