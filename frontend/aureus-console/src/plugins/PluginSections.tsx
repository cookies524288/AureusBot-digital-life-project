import type { ReactNode } from 'react'

import { LoadingDots, CardHeading, Facts, IconButton, Inline, Stack, Text } from '../ui'
import type { HostAction, PluginPanel, PluginRoute, PluginSettingsSection } from './description'
import type { Projection } from './PluginManager'

export interface PluginControls {
  status: Projection | undefined
  refresh: () => void
  destination: (label: string, action: Exclude<HostAction, { kind: 'refresh_status' }>) => ReactNode
}

function StatusValue({ controls: { status, refresh } }: { controls: PluginControls }) {
  if (status === 'pending') return <LoadingDots label="读取中…" />
  if (status === 'failed') return <Inline>
    <Text role="alert">读取失败</Text>
    <IconButton icon="refresh" label="重试" onClick={refresh} />
  </Inline>
  return typeof status === 'boolean' ? (status ? '开启' : '关闭') : '不可用'
}

export function PluginControl({ label, action, controls }: {
  label: string; action: HostAction; controls: PluginControls
}) {
  if (action.kind !== 'refresh_status') return controls.destination(label, action)
  return <IconButton icon="refresh" label={label} disabled={controls.status === undefined || controls.status === 'pending'}
    onClick={controls.refresh} />
}

export function PluginSections({ contribution, controls }: {
  contribution: PluginPanel | PluginRoute | PluginSettingsSection
  controls: PluginControls
}) {
  return <Stack>{contribution.sections.map((section, index) => {
    if (section.type === 'text') return <Text preserve key={index}>{section.text}</Text>
    if (section.type === 'facts') return <Stack key={index} gap="sm">
      <CardHeading title={section.title} />
      <Facts items={section.items.map(item => ({
        label: item.label, value: 'value' in item ? item.value : <StatusValue controls={controls} />,
      }))} />
    </Stack>
    return <Inline key={index} role="group" justify="end">{section.items.map(({ label, action }, position) =>
      <PluginControl key={position} controls={controls} label={label} action={action} />)}
    </Inline>
  })}</Stack>
}
