import type { PluginContext, PluginHandle, PluginManifest } from './plugin-types'
import { createIframePluginHost, createReactPluginHost, type PluginHost, type PluginPortalStore } from './PluginHost'
import type { PluginModule } from './plugin-types'
import type { PluginRegistry } from './registries'
import { validatePluginManifest } from './plugin-manifest'
import type { LocalPluginPackage } from './plugin-manifest'

export { resolvePluginEntry, validatePluginManifest } from './plugin-manifest'
export type { LocalPluginPackage } from './plugin-manifest'

export interface PluginHosts {
  readonly react: PluginHost
  readonly iframe: PluginHost
}

export type PluginModuleImporter = (entryPath: string) => Promise<PluginModule>

export async function importPluginModule(entryPath: string): Promise<PluginModule> {
  return import(/* @vite-ignore */ entryPath) as Promise<PluginModule>
}

export function createLocalPluginHosts(
  registry: PluginRegistry,
  portals: PluginPortalStore,
  onPluginError: (pluginId: string, error: Error) => void,
  prepareSnapshot: (manifest: PluginManifest) => Promise<{ url: string; isCurrent: () => boolean }>,
  importModule: PluginModuleImporter = importPluginModule,
): PluginHosts {
  return {
    react: createReactPluginHost(
      registry,
      portals,
      async plugin => {
        const snapshot = await prepareSnapshot(plugin)
        const module = await importModule(snapshot.url)
        if (!snapshot.isCurrent()) throw new Error('插件已关闭。')
        return module
      },
      onPluginError,
    ),
    iframe: createIframePluginHost(),
  }
}

export async function activateLocalPlugin(
  plugin: LocalPluginPackage,
  container: HTMLElement,
  context: PluginContext,
  hosts: PluginHosts,
  onError: (error: Error) => void,
): Promise<PluginHandle> {
  if (plugin.packageChanged) throw new Error('插件包内容已变化，需要重新确认。')
  if (!plugin.trusted) throw new Error('插件尚未获维护者信任。')
  if (!plugin.enabled) throw new Error('插件尚未启用。')
  if (!plugin.compatible) throw new Error('插件与当前 Aureus 版本不兼容。')
  validatePluginManifest(plugin.manifest)
  if (context.pluginId !== plugin.manifest.id) throw new Error('插件上下文 ID 不匹配。')
  const host = hosts[plugin.manifest.ui.host]
  try {
    return await host.mount(plugin.manifest, container, context)
  } catch (error) {
    onError(error instanceof Error ? error : new Error(String(error)))
    throw error
  }
}
