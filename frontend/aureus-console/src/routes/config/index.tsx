import { useNavigate, useSearch } from '@tanstack/react-router'
import { PluginContributionView } from '../../plugins/PluginViews'
import { usePluginContributions } from '../../plugins/PluginRuntime'
import { CardHeading, Section } from '../../ui'
import RuntimeSettings from './settings'

export default function ConfigPage() {
  const navigate = useNavigate()
  const focus = useSearch({ strict: false, select: search => search.focus })
  const { settings } = usePluginContributions()
  return <RuntimeSettings focusField={focus}
    openPlatform={key => void navigate({ to: '/inbox', search: { platformSetting: key } })}
    openEditor={editor => void navigate({ to: editor[2], hash: editor[3] })}
    extensions={settings.map(section => <Section key={`${section.pluginId}:${section.id}`} aria-label={section.label}>
      <CardHeading level={2} title={section.label} />
      <PluginContributionView contribution={section} />
    </Section>)} />
}
