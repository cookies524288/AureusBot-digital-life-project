import { useNavigate, useSearch } from '@tanstack/react-router'
import { PluginContributionView, usePluginContributions } from '../../plugins/PluginRuntime'
import RuntimeSettings from './settings'

export default function ConfigPage() {
  const navigate = useNavigate()
  const focus = useSearch({ strict: false, select: search => search.focus })
  const { settings } = usePluginContributions()
  return <>
    <RuntimeSettings focusField={focus}
      openPlatform={key => void navigate({ to: '/inbox', search: { platformSetting: key } })}
      openEditor={editor => void navigate({ to: editor[2], hash: editor[3] })} />
    {settings.map(section => <section key={`${section.pluginId}:${section.id}`} className="console-page-card" aria-label={section.label}>
      <h2>{section.label}</h2>
      <PluginContributionView pluginId={section.pluginId} component={section.component} />
    </section>)}
  </>
}
