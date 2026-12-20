import { useState } from 'react'
import { Button, Field, Inline, Select, Stack, Switch } from '../../ui'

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
    <h3>群管理授权</h3>
    <p>机器人 {account} · 群 {group}。当前授权为「{levels[saved]}」。仅本群，确认后立即生效。</p>
    <p>需已开启 QQ 原生聊天动作，且机器人仍为本群管理员或群主。关闭授权可阻止后续操作，已经踢出的人不会自动回群。</p>
    <Field label="本群允许的操作">
      <Select disabled={blocked} value={kick ? 'kick' : level} onChange={event => setLevel(event.target.value as Moderation)}>
        <option value="off">{levels.off}</option>
        <option value="mute">{levels.mute}</option>
        <option value="kick">{levels.kick}</option>
      </Select>
    </Field>
    {kick && <Field label="踢人时允许拒绝对方再次入群">
      <Switch disabled={blocked} checked={level === 'kick_reject'} onChange={event => setLevel(event.target.checked ? 'kick_reject' : 'kick')} />
    </Field>}
    {level !== saved && <Inline>
      <Button disabled={blocked} type="button" onClick={() => setLevel(saved)}>取消</Button>
      <Button disabled={blocked} type="button" variant="danger" onClick={() => save(level)}>确认{levels[level]}</Button>
    </Inline>}
  </Stack>
}
