import { useState } from 'react'

import { ConfirmDialog, IconButton, Switch, Text } from '../../ui'
import { FieldHeading, SettingRow } from '../../ui/Editing'

interface PluginSwitchRowProps {
  id: string
  label: string
  description?: string
  checked: boolean
  disabled: boolean
  defaultChecked: boolean
  resetMessage: string
  onChange: (checked: boolean) => void
}

export function PluginSwitchRow({ id, label, description, checked, disabled, defaultChecked,
  resetMessage, onChange }: PluginSwitchRowProps) {
  const [confirming, setConfirming] = useState(false)
  const hint = description ? id + '-hint' : undefined
  const resetLabel = '恢复' + label + '默认值'
  return <SettingRow label={<>
    <FieldHeading htmlFor={id} label={label} />
    {description && <Text id={hint}>{description}</Text>}
  </>} reset={<>
    <IconButton size="sm" icon="reset" label={resetLabel} disabled={disabled}
      onClick={() => setConfirming(true)} />
    {confirming && <ConfirmDialog open title={resetLabel} message={resetMessage} confirmLabel="恢复默认"
      onCancel={() => setConfirming(false)} onConfirm={() => {
        setConfirming(false)
        if (!disabled && checked !== defaultChecked) onChange(defaultChecked)
      }} />}
  </>}>
    <Switch id={id} aria-label={label} aria-describedby={hint} checked={checked} disabled={disabled}
      onChange={event => onChange(event.currentTarget.checked)} />
  </SettingRow>
}
