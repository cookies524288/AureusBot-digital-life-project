import { useId } from 'react'
import type { FormEvent } from 'react'

import type { EndpointResponse } from '../../lib/typed-api'
import { DecisionButton, CardHeading, Dialog, Facts, Field, Input, Stack, Text } from '../../ui'
import { EditForm, ParameterName } from '../../ui/Editing'
import { configDisplayValue, configFields, configSection, memoLimitKey, type ConfigData, type ConfigField } from './config-data'
import { CapacityReview } from './memo-capacity'

export type ResetScope = { fields?: string[]; protected: boolean }
export type ResetReview = EndpointResponse<'POST /api/config/restore-defaults/preview'> & {
  title: string; scope: ResetScope
}
type DraftValues = Record<string, string | boolean>

export function resetValue(field: ConfigField, value: unknown, totalLimit?: unknown) {
  if (field.key === 'safety.monthly_token_limit' && value == null) return '不限制每月用量'
  if (field.key === 'qzone.allowed_friend_account_ids' && Array.isArray(value) && !value.length) return '不限制可互动的好友'
  if (field.key === 'vision.high_detail_images_per_request' && typeof value === 'number' && typeof totalLimit === 'number') {
    return String(value) + ' 张（本次最多 ' + Math.min(value, totalLimit) + ' 张）'
  }
  return configDisplayValue(field, value)
}

export function ResetPreview({ data, review, drafts, pending, error, onCancel, onConfirm }: {
  data: ConfigData; review: ResetReview; drafts: [string, DraftValues][]
  pending: boolean; error: string; onCancel: () => void; onConfirm: (password: string) => void
}) {
  const form = useId()
  const fields = new Map(configFields(data).map(field => [field.key, field]))
  const totalKey = 'vision.max_images_per_request'
  const savedTotal = configSection(data.config, 'vision').max_images_per_request
  const runningTotal = data.pending_runtime?.[totalKey] ?? savedTotal
  const totalFor = (phase: 'before' | 'after' | 'running') => {
    const change = review.changes.find(item => item.key === totalKey)
    if (phase === 'before') return change?.before ?? savedTotal
    if (phase === 'after') return change?.after ?? savedTotal
    return change?.running ?? runningTotal
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const password = new FormData(event.currentTarget).get('password')
    if (!password || typeof password !== 'string' || pending) return
    event.currentTarget.reset()
    onConfirm(password)
  }
  return <Dialog open title={review.title} onOpenChange={onCancel} dismissible={!pending}
    actions={<>
      <DecisionButton choice="cancel" disabled={pending} onClick={onCancel} />
      {!!review.changes.length && <DecisionButton choice="confirm" label="确认恢复这些设置" form={form} type="submit" variant="danger" disabled={pending} />}
    </>}>
    <Stack>
      <Text>{review.scope.protected
        ? '仅恢复下列受保护项。可能扩大权限和公开操作范围、取消用量限制、清空名单或永久删除过期数据。'
        : '仅恢复普通偏好。保留权限、公开操作、名单、用量限制和数据保留设置。'}
        凭据、账号绑定、人设、模型和本机外观不变。</Text>
      {!review.changes.length && <Text>所选范围内没有可恢复的改动。</Text>}
      {review.changes.map(({ key, before, after, running }) => {
        const field = fields.get(key)
        const display = (value: unknown, phase: 'before' | 'after' | 'running') => field
          ? resetValue(field, value, field.key === 'vision.high_detail_images_per_request' ? totalFor(phase) : undefined)
          : JSON.stringify(value)
        return <Stack gap="xs" key={key}>
          <CardHeading title={field?.title ?? key} />
          {field && <ParameterName name={key} />}
          <Text>{display(before, 'before')} → {display(after, 'after')}{JSON.stringify(before) === JSON.stringify(after) && '（仅移除显式设置）'}</Text>
          <Text>当前运行值为 {display(running, 'running')}</Text>
          <Text>{key === memoLimitKey ? '恢复后立即生效'
            : JSON.stringify(after) === JSON.stringify(running) ? '恢复后与当前运行值一致' : '重启后生效'}</Text>
          {data.retention_warnings?.[key] && <Text>{data.retention_warnings[key]}</Text>}
          {key === memoLimitKey && review.memo_capacity && <CapacityReview preview={review.memo_capacity} />}
        </Stack>
      })}
      {drafts.map(([editor, raw]) => Object.keys(raw).length > 0 && <Stack key={editor} gap="xs">
        <Text>{editor}未保存的修改会保留，请在恢复后重新核对。</Text>
        <Facts items={Object.entries(raw).map(([key, value]) => ({
          label: fields.get(key)?.title ?? key, value: typeof value === 'boolean' ? value ? '开启' : '关闭' : value || '空白',
        }))} />
      </Stack>)}
      {!!review.changes.length && <EditForm id={form} onSubmit={submit}>
        <Field label="当前网页密码"><Input name="password" type="password" autoComplete="current-password" required disabled={pending} /></Field>
      </EditForm>}
      {error && <Text role="alert">{error}</Text>}
    </Stack>
  </Dialog>
}
