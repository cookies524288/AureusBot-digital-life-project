import { createContext, useContext } from 'react'
import { Button } from '../ui'
import type { HostAction, PluginPanel, PluginRoute, PluginSettingsSection } from './description'
import type { PluginOwner } from './PluginManager'
import { usePluginContributions, usePluginRuntime } from './PluginRuntime'
import { PluginControl, PluginSections, type PluginControls } from './PluginSections'

export const PluginRouteContext = createContext<((routeId: string) => void) | null>(null)

function usePluginControls(owner: PluginOwner, onBack: () => void): PluginControls {
  const openRoute = useContext(PluginRouteContext)
  const runtime = usePluginRuntime()
  const { routes, projections } = usePluginContributions()
  return {
    status: projections.get(owner.pluginId),
    refresh: () => void runtime?.refresh(owner),
    destination(label, action) {
      if (action.kind === 'open_plugins') return <Button onClick={onBack}>{label}</Button>
      const target = routes.find(item => item.pluginId === owner.pluginId && item.id === action.route)
      return target && openRoute && <Button onClick={() => openRoute(target.id)}>{label}</Button>
    },
  }
}

export function PluginActionView({ owner, label, action, onBack }: {
  owner: PluginOwner; label: string; action: HostAction; onBack: () => void
}) {
  return <PluginControl controls={usePluginControls(owner, onBack)} label={label} action={action} />
}

export function PluginContributionView({ contribution, onBack }: {
  readonly onBack: () => void
  readonly contribution: PluginPanel | PluginRoute | PluginSettingsSection
}) {
  return <PluginSections contribution={contribution} controls={usePluginControls(contribution, onBack)} />
}
