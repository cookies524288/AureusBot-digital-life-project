import type { FormEvent } from 'react'
import { Button, Inline, Input } from '../../ui'
import { Icon } from '../../ui/icons/Icon'

const effects = {
  new: '此账号将关联到你，获得主人权限。',
  manual: '此账号已有手动授权。验证后两种来源独立，移除手动授权仍保留主人权限。',
  legacy: '此旧关联将重新获得主人权限，原联系人的历史归属不变。',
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
    <p>只验证你本人的 QQ。最后确认后立即授予主人权限。可在<a href="/persona#owner-accounts">人设 · 主人账号</a>查看手动和验证来源，输入密码撤销全部授权。</p>
    {!challenge ? <form onSubmit={issue}>
      <label>本人的 QQ 号<Input name="account_id" inputMode="numeric" pattern="[1-9][0-9]{0,19}" required /></label>
      <Button type="submit"><Icon name="key" />生成验证码</Button>
    </form> : <div>
      <p>QQ {challenge.account_id} · {effects[challenge.effect]}</p>
      <label>到 QQ 私聊发送的验证命令<Input readOnly value={challenge.command} /></label>
      <p>有效期 {challenge.expires_in} 秒。发送后请再次核对账号。</p>
      <Inline>
        <Button variant="primary" onClick={() => finish(true)}><Icon name="check" />确认授予 QQ {challenge.account_id} 主人权限</Button>
        <Button onClick={() => finish(false)}><Icon name="close" />撤销验证码</Button>
      </Inline>
    </div>}
  </>
}
