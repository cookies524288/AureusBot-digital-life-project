import { useId, useState } from 'react'

import { Card, IconButton, Input, RegionFeedback, Select, Switch, Timestamp } from '..'
import { EditForm, FieldGroup, FieldHeading, OptionRow, ParameterName, SettingRow } from '../Editing'

export function EditingExamples() {
  const nameId = useId()
  const [follow, setFollow] = useState(false)
  const [saved, setSaved] = useState(false)
  return <EditForm onSubmit={event => { event.preventDefault(); setSaved(true) }}
    actions={<IconButton icon="save" label="保存偏好" type="submit" />}>
    <FieldGroup label="阅读偏好">
      <Card variant="option">
        <OptionRow label="跟随主题" description="自动切换纸张颜色">
          <Switch checked={follow} onChange={event => { setFollow(event.target.checked); setSaved(false) }} />
        </OptionRow>
      </Card>
      <SettingRow label="纸张" feedback={<ParameterName name="reader.paper" />}>
        <Select aria-label="纸张" disabled={follow} onChange={() => setSaved(false)} groups={[
          { label: '常用', options: [{label: '浅色', value: 'light'}, {label: '深色', value: 'dark'}] },
        ]} />
      </SettingRow>
      <FieldHeading label="方案名称" htmlFor={nameId} actions={<Timestamp value="2026-12-01" label="更新于 12 月 1 日" />} />
      <Input id={nameId} defaultValue="日常阅读" onChange={() => setSaved(false)} />
    </FieldGroup>
    <RegionFeedback operation="保存偏好" phase={saved ? 'success' : 'idle'} message={saved ? '已保存' : ''} />
  </EditForm>
}
