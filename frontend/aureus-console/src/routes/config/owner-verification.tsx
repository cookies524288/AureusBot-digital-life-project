import type { FormEvent } from 'react'
import { DecisionButton, IconButton, Field, Inline, Input, NavItem, Stack, Text } from '../../ui'
import { EditForm } from '../../ui/Editing'

const effects = {
  new: '此账号将关联到你，获得维护员权限。',
  manual: '此账号已有手动授权。验证后两种来源独立，移除手动授权仍保留维护员权限。',
  legacy: '此旧关联将重新获得维护员权限，原联系人的历史归属不变。',
  transfer: '此联系人的导入资料和历史将归到你名下。撤销权限不会还原这次转移。',
}

export interface Challenge {
  account_id: string
  challenge_id: string
  effect: keyof typeof effects
  command: string
  expires_in: number
}

export function OwnerVerification({ challenge, issue, finish }: {
  challenge?: Challenge | null
  issue: (event: FormEvent<HTMLFormElement>) => void
  finish: (grant: boolean) => void
}) {
  return <>
    <Text>只验证本人的 QQ。确认后立即授予维护员权限。</Text>
    <Text><NavItem href="/persona#owner-accounts">查看维护员账号</NavItem>可用当前密码撤销全部授权。</Text>
    {!challenge ? <EditForm onSubmit={issue} actions={<IconButton icon="key" label="生成验证码" type="submit" />}>
      <Field label="本人的 QQ 号"><Input name="account_id" inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></Field>
    </EditForm> : <Stack>
      <Text>QQ {challenge.account_id}</Text>
      <Text>{effects[challenge.effect]}</Text>
      <Field label="到 QQ 私聊发送的验证命令"><Input readOnly value={challenge.command} /></Field>
      <Text>有效期 {challenge.expires_in} 秒。发送后请再次核对账号。</Text>
      <Inline justify="end">
        <IconButton icon="close" label="撤销验证码" onClick={() => finish(false)} />
        <DecisionButton choice="confirm" label={`确认授予 QQ ${challenge.account_id} 维护员权限`} variant="primary" onClick={() => finish(true)} />
      </Inline>
    </Stack>}
  </>
}
