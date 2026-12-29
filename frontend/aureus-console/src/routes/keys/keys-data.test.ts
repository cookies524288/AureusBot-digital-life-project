import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { keyAccessDenied, keyActivationMessage, keyMetadata, keyWriteUncertain, type KeyList } from './keys-data'

test('查询缓存只留下密钥元数据；不可解锁时不保留任何条目', () => {
  const response = { vault: 'ok', entries: [{ id: 'one', name: '合成条目', kind: 'other', extra: true }] } as const
  const data = { ...response, entries: [...response.entries] } satisfies KeyList
  expect(keyMetadata(data)).toEqual({ vault: 'ok', entries: [{ id: 'one', name: '合成条目', kind: 'other' }] })
  expect(keyMetadata({ ...data, vault: 'unreadable' })).toEqual({ vault: 'unreadable', entries: [] })
})

test('读取权限失效不沿用旧列表，网络错误可重试', () => {
  for (const status of [401, 403]) expect(keyAccessDenied(new ApiError(status, 'failed'))).toBe(true)
  for (const status of [0, 422, 500]) expect(keyAccessDenied(new ApiError(status, 'failed'))).toBe(false)
})

test('写入超时、回执损坏与服务异常都不能推断为已保存或可重发', () => {
  for (const status of [0, 200, 204, 408, 500, 502]) expect(keyWriteUncertain(new ApiError(status, 'failed'))).toBe(true)
  for (const status of [403, 409, 422, 429]) expect(keyWriteUncertain(new ApiError(status, 'failed'))).toBe(false)
})

test('只在有效 QQ 凭据发生变化时提示下次连接生效', () => {
  const receipt = { ok: true, restart_required: false } as const
  expect(keyActivationMessage(receipt)).toBe('')
  expect(keyActivationMessage({ ...receipt, restart_required: true })).toContain('重启后生效')
  const text = keyActivationMessage({ ...receipt, qq_reconnect_required: true })
  expect(text).toContain('下次连接')
  expect(text).toContain('当前连接不受影响')
  expect(text).not.toContain('重启')
})
