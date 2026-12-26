import { useId } from 'react'
import type { FormEvent } from 'react'

import type { EndpointResponse } from '../../lib/typed-api'
import { Button, Dialog, Input, Stack } from '../../ui'
import { configDisplayValue, configFields, memoLimitKey, type ConfigData, type ConfigField } from './config-data'
import { CapacityReview } from './memo-capacity'

export type ResetScope = { fields?: string[]; protected: boolean }
export type ResetReview = EndpointResponse<'POST /api/config/restore-defaults/preview'> & {
  title: string; scope: ResetScope
}
type DraftValues = Record<string, string | boolean>

export function resetValue(field: ConfigField, value: unknown) {
  if (field.key === 'safety.monthly_token_limit' && value == null) return '不限制每月用量'
  if (field.key === 'qzone.allowed_friend_account_ids' && Array.isArray(value) && !value.length) return '不限制可互动的好友'
  return configDisplayValue(field, value)
}

export function ResetPreview({ data, review, drafts, pending, error, onCancel, onConfirm }: {
  data: ConfigData; review: ResetReview; drafts: [string, DraftValues][]
  pending: boolean; error: string; onCancel: () => void; onConfirm: (password: string) => void
}) {
  const form = useId()
  const fields = new Map(configFields(data).map(field => [field.key, field]))
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const password = new FormData(event.currentTarget).get('password')
    if (!password || typeof password !== 'string' || pending) return
    event.currentTarget.reset()
    onConfirm(password)
  }
  return <Dialog open title={review.title} onOpenChange={onCancel} dismissible={!pending}
    actions={<>
      <Button disabled={pending} onClick={onCancel}>取消</Button>
      {!!review.changes.length && <Button form={form} type="submit" variant="danger" disabled={pending}>确认恢复这些设置</Button>}
    </>}>
    <Stack>
      <p>{review.scope.protected
        ? '仅恢复下列受保护项。可能扩大权限和公开操作范围、取消用量限制、清空名单或永久删除过期数据。'
        : '仅恢复普通偏好。保留权限、公开操作、名单、用量限制和数据保留设置。'}
        凭据、账号绑定、人设、模型和本机外观不变。</p>
      {!review.changes.length && <p>所选范围内没有可恢复的改动。</p>}
      {review.changes.map(({ key, before, after, running }) => {
        const field = fields.get(key)
        const display = (value: unknown) => field ? resetValue(field, value) : JSON.stringify(value)
        return <section key={key}>
          <strong>{field?.title ?? key}</strong> <code>{key}</code>
          <p>{display(before)} → {display(after)}{JSON.stringify(before) === JSON.stringify(after) && '（仅移除显式设置）'}</p>
          <p>当前运行值为 {display(running)} · {key === memoLimitKey ? '恢复后立即生效'
            : JSON.stringify(after) === JSON.stringify(running) ? '恢复后与当前运行值一致' : '重启后生效'}</p>
          {data.retention_warnings?.[key] && <p>{data.retention_warnings[key]}</p>}
          {key === memoLimitKey && review.memo_capacity && <CapacityReview preview={review.memo_capacity} />}
        </section>
      })}
      {drafts.map(([editor, raw]) => Object.keys(raw).length > 0 && <section key={editor}>
        <strong>{editor}未保存的修改会保留，请在恢复后重新核对。</strong>
        <ul>{Object.entries(raw).map(([key, value]) => <li key={key}>
          {fields.get(key)?.title ?? key} · {typeof value === 'boolean' ? value ? '开启' : '关闭' : value || '空白'}
        </li>)}</ul>
      </section>)}
      {!!review.changes.length && <form id={form} onSubmit={submit}>
        <label>当前网页密码<Input name="password" type="password" autoComplete="current-password" required disabled={pending} /></label>
      </form>}
      {error && <p role="alert">{error}</p>}
    </Stack>
  </Dialog>
}
