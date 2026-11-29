import { expect, expectTypeOf, test } from 'vitest'

import type { IframePluginHost, PluginHost, ReactPluginHost } from './PluginHost'
import type { PluginContext, PluginHandle, PluginManifest } from './plugin-types'
import { pluginRegistries } from './registries'

test('声明同进程与 iframe 宿主接口，但不注册或加载插件', () => {
  expectTypeOf<ReactPluginHost['kind']>().toEqualTypeOf<'react'>()
  expectTypeOf<IframePluginHost['kind']>().toEqualTypeOf<'iframe'>()
  expectTypeOf<PluginHost['mount']>().parameters.toEqualTypeOf<[PluginManifest, HTMLElement, PluginContext]>()
  expectTypeOf<PluginHost['mount']>().returns.toEqualTypeOf<Promise<PluginHandle>>()
  expectTypeOf<PluginHost['unmount']>().parameters.toEqualTypeOf<[PluginHandle]>()
  expect(pluginRegistries).toEqual({ routes: [], navigation: [], panels: [], settings: [], commands: [] })
  expect(Object.isFrozen(pluginRegistries.routes)).toBe(true)
})
