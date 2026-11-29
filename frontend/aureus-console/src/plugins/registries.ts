import type { PluginContribution } from './plugin-types'

export interface PluginRegistries {
  readonly routes: readonly PluginContribution[]
  readonly navigation: readonly PluginContribution[]
  readonly panels: readonly PluginContribution[]
  readonly settings: readonly PluginContribution[]
  readonly commands: readonly PluginContribution[]
}

const empty: readonly PluginContribution[] = Object.freeze([])

export const pluginRegistries: PluginRegistries = Object.freeze({
  routes: empty,
  navigation: empty,
  panels: empty,
  settings: empty,
  commands: empty,
})
