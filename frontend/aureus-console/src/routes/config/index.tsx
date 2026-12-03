import { useSearch } from '@tanstack/react-router'
import { PluginContributionView, usePluginContributions } from '../../plugins/PluginRuntime'
import RuntimeSettings from './settings'

export default function ConfigPage() {
  const focus = useSearch({ strict: false, select: search => search.focus })
  const { settings } = usePluginContributions()
  return <>
    <RuntimeSettings focusField={focus} />
    {settings.map(section => <section key={`${section.pluginId}:${section.id}`} className="console-page-card" aria-label={section.label}>
      <h2>{section.label}</h2>
      <PluginContributionView pluginId={section.pluginId} component={section.component} />
    </section>)}
  </>
}
