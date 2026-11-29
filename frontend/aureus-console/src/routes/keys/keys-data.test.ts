import { expect, test } from 'vitest'

import { ApiError } from '../../lib/api'
import { keyAccessDenied, keyMetadata, type KeyList } from './keys-data'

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
