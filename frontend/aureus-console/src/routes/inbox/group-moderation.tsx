import { OptionRow } from '../../ui/Editing'
import { useState } from 'react'
import { DecisionButton, CardHeading, Facts, Field, Inline, Select, Stack, Switch, Text } from '../../ui'

const levels = {
  off: '关闭群管理',
  mute: '允许禁言和解除禁言',
  kick: '允许禁言、解除禁言和踢人',
  kick_reject: '允许禁言、解除禁言、踢人和拒绝再次入群',
}
export type Moderation = keyof typeof levels

export function GroupModeration({ account, group, saved, blocked, save }: {
  account: string; group: string; saved: Moderation; blocked: boolean
  save: (level: Moderation) => void
}) {
  const [level, setLevel] = useState(saved)
  const kick = level === 'kick' || level === 'kick_reject'
  return <Stack>
    <CardHeading title="群管理授权" />
    <Facts items={[
      { label: '机器人', value: account },
      { label: '群', value: group },
      { label: '当前授权', value: levels[saved] },
    ]} />
    <Text>仅本群生效。需开启 QQ 原生聊天动作，机器人须为群主或管理员。</Text>
    <Text>确认后立即生效。关闭授权后，已踢出的人不会自动回群。</Text>
    <Field label="本群允许的操作">
      <Select disabled={blocked} value={kick ? 'kick' : level} onChange={event => setLevel(event.target.value as Moderation)}
        options={[{ value: 'off', label: levels.off }, { value: 'mute', label: levels.mute }, { value: 'kick', label: levels.kick }]} />
    </Field>
    {kick && <OptionRow label="踢人时允许拒绝对方再次入群">
      <Switch disabled={blocked} checked={level === 'kick_reject'} onChange={event => setLevel(event.target.checked ? 'kick_reject' : 'kick')} />
    </OptionRow>}
    {level !== saved && <Inline justify="center">
      <DecisionButton choice="cancel" disabled={blocked} type="button" onClick={() => setLevel(saved)} />
      <DecisionButton choice="confirm" label={`确认${levels[level]}`} disabled={blocked} type="button" variant="danger" onClick={() => save(level)} />
    </Inline>}
  </Stack>
}
