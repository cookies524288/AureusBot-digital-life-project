import { useRef, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'

import { Facts, FormDialog, FormRow, Input, Select, Text, Textarea } from '../../ui'
import { clearKeyInputs, keyTypes, type KeyAction, type KeyKind } from './keys-data'

export const keyActions = {
  create: ['添加密钥', '保存密钥', '密钥已保存。'], rename: ['修改密钥名称', '保存名称', '名称已更新。'],
  update: ['修改密钥值', '保存密钥', '密钥值已更新。'], remove: ['删除密钥', '确定删除', '密钥已删除。'],
} as const

interface KeyDialogProps {
  action: KeyAction
  busy: boolean
  error?: string
  feedback?: ReactNode
  submitDisabled?: boolean
  apiKeyOnly?: boolean
  onClose: () => void
  onSubmit: (form: HTMLFormElement) => void
}

export function KeyDialog({ action, busy, error, feedback, submitDisabled, apiKeyOnly, onClose, onSubmit }: KeyDialogProps) {
  const valueField = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)
  const [kind, setKind] = useState<KeyKind>(action.type === 'create' ? 'api_key' : action.entry.kind)
  const [title, submit] = keyActions[action.type]
  const wantsValue = action.type === 'create' || action.type === 'update'

  const options = (apiKeyOnly ? ['api_key'] as const : Object.keys(keyTypes) as KeyKind[])
    .map(value => ({ value, label: keyTypes[value] }))
  const assignValue = (element: HTMLInputElement | HTMLTextAreaElement | null) => { valueField.current = element }
  const passwordError = error === '密码不对。'
  const nameError = (action.type === 'create' || action.type === 'rename') && error?.includes('名称')
  const valueError = wantsValue && error?.startsWith('密钥不能为空')
  return <FormDialog open busy={busy} error={!passwordError && !nameError && !valueError ? error : undefined}
    feedback={feedback} submitDisabled={submitDisabled} danger={action.type === 'remove'}
    title={apiKeyOnly && action.type === 'create' ? '新增 API 密钥' : title}
    submitLabel={submit} cancelLabel={apiKeyOnly ? '取消' : undefined}
    onSubmit={onSubmit} onDispose={clearKeyInputs} onClose={onClose}>
    {(action.type === 'update' || action.type === 'remove') &&
      <Facts items={[{ label: '名称', value: action.entry.name }, { label: '类型', value: keyTypes[action.entry.kind] }]} />}
    {action.type === 'remove' && <Text>删除后，相关功能将无法使用此密钥。</Text>}
    {(action.type === 'create' || action.type === 'rename') && <FormRow label="名称"
      error={nameError && <Text role="alert">{error}</Text>}>
      <Input name="name" required maxLength={128} defaultValue={action.type === 'rename' ? action.entry.name : ''} />
    </FormRow>}
    {action.type === 'create' && <FormRow label="类型">
      <Select name="kind" value={kind} options={options} onChange={event => {
        const next = event.target.value as KeyKind
        const previous = valueField.current
        const value = previous?.value ?? ''
        if (previous) previous.value = ''
        flushSync(() => setKind(next))
        if (valueField.current) valueField.current.value = value
      }} />
    </FormRow>}
    {wantsValue && <FormRow label={action.type === 'update' ? '新密钥值' : '密钥原文'}
      error={valueError && <Text role="alert">{error}</Text>}>
      {kind === 'other'
        ? <Textarea ref={assignValue} name="value" rows={5} maxLength={4096} required autoComplete="off" spellCheck={false} data-key-sensitive />
        : <Input ref={assignValue} name="value" type="password" maxLength={4096} required autoComplete="off" spellCheck={false} data-key-sensitive />}
    </FormRow>}
    <FormRow label="当前网页登录密码" description="仅限本机操作" error={passwordError && <Text role="alert">{error}</Text>}>
      <Input type="password" data-key-sensitive name="password" autoComplete="off" required />
    </FormRow>
  </FormDialog>
}
