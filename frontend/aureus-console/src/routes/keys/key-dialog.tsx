import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { flushSync } from 'react-dom'

import { Button, FormRow, Input, Select, Stack, Textarea } from '../../ui'
import { Icon } from '../../ui/icons/Icon'
import { clearKeyInputs, keyTypes, type KeyAction, type KeyKind } from './keys-data'
import './keys.css'

export const keyActions = {
  create: ['添加密钥', '保存密钥', '密钥已保存。'], rename: ['修改密钥名称', '保存名称', '名称已更新。'],
  update: ['修改密钥值', '保存密钥', '密钥值已更新。'], remove: ['删除密钥', '确定删除', '密钥已删除。'],
} as const

interface KeyDialogProps {
  action: KeyAction
  busy: boolean
  error?: string
  apiKeyOnly?: boolean
  onClose: () => void
  onSubmit: (form: HTMLFormElement) => void
}

export function KeyDialog({ action, busy, error, apiKeyOnly, onClose, onSubmit }: KeyDialogProps) {
  const id = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const form = useRef<HTMLFormElement>(null)
  const returnFocus = useRef<HTMLElement | null>(null)
  const valueField = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)
  const [kind, setKind] = useState<KeyKind>(action.type === 'create' ? 'api_key' : action.entry.kind)
  const [title, submit] = keyActions[action.type]
  const wantsValue = action.type === 'create' || action.type === 'update'
  const fieldProps = { id: `${id}-value`, name: 'value', required: true, maxLength: 4096,
    autoComplete: 'off', spellCheck: false, 'data-key-sensitive': '' }

  useEffect(() => {
    const element = dialog.current
    const fields = form.current
    returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    element?.showModal()
    fields?.querySelector<HTMLElement>('input:not([disabled]), textarea:not([disabled]), select:not([disabled])')?.focus()
    return () => {
      if (fields) clearKeyInputs(fields)
      element?.close()
      if (returnFocus.current?.isConnected) returnFocus.current.focus()
    }
  }, [])

  function close() {
    if (busy) return
    if (form.current) clearKeyInputs(form.current)
    onClose()
  }

  function submitForm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!busy) onSubmit(event.currentTarget)
  }

  const assignValue = (element: HTMLInputElement | HTMLTextAreaElement | null) => { valueField.current = element }
  return <dialog className="ui-dialog key-dialog" ref={dialog} aria-labelledby={`${id}-title`} closedby={busy ? 'closerequest' : 'any'} onCancel={event => { event.preventDefault(); close() }}>
    <Stack className="key-dialog-shell"><header className="ui-dialog-head key-dialog-head"><h2 id={`${id}-title`}>{apiKeyOnly && action.type === 'create' ? '新增 API 密钥'
      : action.type === 'update' || action.type === 'remove' ? `${title} · ${action.entry.name}` : title}</h2>
      <Button type="button" iconOnly aria-label="关闭编辑" disabled={busy} onClick={close}><Icon name="close" /></Button></header>
    <form ref={form} onSubmit={submitForm} className="key-dialog-form">
      <div className="ui-dialog-body key-dialog-body">
        {action.type === 'remove' && <p>删除后，使用此密钥的功能将无法再引用它。</p>}
        <fieldset disabled={busy}>
        {(action.type === 'create' || action.type === 'rename') && <FormRow label="名称">
          <Input name="name" required maxLength={128} defaultValue={action.type === 'rename' ? action.entry.name : ''} />
        </FormRow>}
        {action.type === 'create' && <FormRow label="类型"><Select name="kind" value={kind} onChange={event => {
          const next = event.target.value as KeyKind
          const previous = valueField.current
          const value = previous?.value ?? ''
          if (previous) previous.value = ''
          flushSync(() => setKind(next))
          if (valueField.current) valueField.current.value = value
        }}>{(apiKeyOnly ? ['api_key'] as const : Object.keys(keyTypes) as KeyKind[]).map(type =>
          <option key={type} value={type}>{keyTypes[type]}</option>)}</Select></FormRow>}
        {wantsValue && <FormRow label={action.type === 'update' ? '新密钥值' : '密钥原文'}>
          {kind === 'other' ? <Textarea {...fieldProps} ref={assignValue} rows={5} /> : <Input {...fieldProps} ref={assignValue} type="password" />}
        </FormRow>}
        <FormRow label="当前密码"><Input type="password" data-key-sensitive name="password" autoComplete="off" required /></FormRow>
        </fieldset>
      {error && <p role="alert" className="console-error">{error}</p>}
      </div><div className="ui-dialog-actions key-dialog-actions">
        <Button type="submit" disabled={busy} variant={action.type === 'remove' ? 'danger' : 'primary'}>{submit}</Button>
        {apiKeyOnly && <Button type="button" disabled={busy} onClick={close}>取消</Button>}
      </div>
    </form>
    </Stack>
  </dialog>
}
