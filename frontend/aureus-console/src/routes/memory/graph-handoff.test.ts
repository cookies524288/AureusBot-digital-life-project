import { afterEach, expect, test, vi } from 'vitest'

import { offerGraphQuery, takeGraphQuery } from './graph-handoff'

const auth = vi.hoisted(() => ({ ready: true, listeners: new Set<() => void>() }))
vi.mock('../../lib/auth', () => ({
  getAuth: () => ({ mode: auth.ready ? 'ready' : 'login' }),
  subscribeAuth: (listener: () => void) => { auth.listeners.add(listener); return () => auth.listeners.delete(listener) },
}))

afterEach(() => { takeGraphQuery(); auth.ready = true })

test('关键词只交接一次，消费或放弃时都清理监听', () => {
  const unlisten = vi.fn()
  let leave: (() => void) | undefined
  function subscribe(clear: () => void) { leave = clear; return unlisten }

  offerGraphQuery('临时关键词', subscribe)
  expect(takeGraphQuery()).toBe('临时关键词')
  expect(takeGraphQuery()).toBe('')
  expect(unlisten).toHaveBeenCalledTimes(1)
  offerGraphQuery('导航已取消', subscribe)
  leave?.()
  expect(takeGraphQuery()).toBe('')
  expect(unlisten).toHaveBeenCalledTimes(2)
  expect(auth.listeners.size).toBe(0)
})

test('会话切换清理未消费的交接，下一位登录者拿不到它', () => {
  offerGraphQuery('前次会话的关键词', () => () => {})
  auth.ready = false
  for (const listener of auth.listeners) listener()
  auth.ready = true
  expect(takeGraphQuery()).toBe('')
})
