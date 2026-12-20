import { queryOptions } from '@tanstack/react-query'

import { ApiError, apiData, jsonPost } from '../../lib/api'

export const keyTypes = { api_key: 'API key', password: '密码', other: '其他' } as const
export type KeyKind = keyof typeof keyTypes
export interface KeyEntry { id: string; name: string; kind: KeyKind }
export interface KeyList { vault: 'none' | 'ok' | 'unreadable'; entries: KeyEntry[] }
export type KeyAction = { type: 'create' } | { type: 'rename' | 'update' | 'remove'; entry: KeyEntry }
export type KeyReceipt = { ok: true; id?: string; restart_required: boolean; qq_reconnect_required?: boolean }

export function keyActivationMessage(receipt: KeyReceipt) {
  if (receipt.qq_reconnect_required) return ' QQ 将在下次连接时使用新凭据，当前连接不受影响。'
  return receipt.restart_required ? ' 重启程序后生效。' : ''
}

const keysPath = '/api/keys'
export const keysKey = ['keys', 'metadata'] as const
export const keysWriteKey = ['keys', 'write'] as const

export function keyMetadata(data: KeyList): KeyList {
  return { vault: data.vault, entries: data.vault === 'unreadable' ? [] : data.entries.map(({ id, name, kind }) => ({ id, name, kind })) }
}

export const keysOptions = queryOptions({ queryKey: keysKey, queryFn: async ({ signal }) =>
  keyMetadata(await apiData<KeyList>(keysPath, { signal })) })

export async function submitKey(action: KeyAction, form: HTMLFormElement) {
  const fields = new FormData(form)
  const password = String(fields.get('password') ?? '')
  const value = String(fields.get('value') ?? '')
  const name = String(fields.get('name') ?? '').trim()
  const kind = String(fields.get('kind') ?? 'api_key')
  const path = action.type === 'create' ? keysPath : `${keysPath}/${action.type}`
  const request = jsonPost(action.type === 'create' ? { name, kind, value, password } : {
    id: action.entry.id, password,
    ...(action.type === 'rename' ? { name } : action.type === 'update' ? { value } : {}),
  })
  clearKeyInputs(form)
  return apiData<KeyReceipt>(path, request)
}

export function clearKeyInputs(form: HTMLFormElement) {
  for (const input of form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('[data-key-sensitive]')) input.value = ''
}

export function keyAccessDenied(error: unknown) {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}
