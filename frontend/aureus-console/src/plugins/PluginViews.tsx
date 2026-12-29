import { Destination } from '../ui'
import type { HostAction, PluginPanel, PluginRoute, PluginSettingsSection } from './description'
import type { PluginOwner } from './PluginManager'
import { usePluginContributions, usePluginRuntime } from './PluginRuntime'
import { PluginControl, PluginSections, type PluginControls } from './PluginSections'

function usePluginControls(owner: PluginOwner): PluginControls {
  const runtime = usePluginRuntime()
  const { routes, projections } = usePluginContributions()
  return {
    status: projections.get(owner.pluginId),
    refresh: () => void runtime?.refresh(owner),
    destination(label, action) {
      if (action.kind === 'open_plugins') return <Destination to="/plugins">{label}</Destination>
      const target = routes.find(item => item.pluginId === owner.pluginId && item.id === action.route)
      return target && <Destination to={target.path}>{label}</Destination>
    },
  }
}

export function PluginActionView({ owner, label, action }: { owner: PluginOwner; label: string; action: HostAction }) {
  return <PluginControl controls={usePluginControls(owner)} label={label} action={action} />
}

export function PluginContributionView({ contribution }: {
  readonly contribution: PluginPanel | PluginRoute | PluginSettingsSection
}) {
  return <PluginSections contribution={contribution} controls={usePluginControls(contribution)} />
}
