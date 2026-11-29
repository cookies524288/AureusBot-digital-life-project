import { afterEach, expect, test, vi } from 'vitest'

import { apiData } from './api'
import { logout, refreshAuth } from './auth'
import { createConsoleLive } from './console-live'

class FixtureSocket {
  static OPEN = 1
  static connections: FixtureSocket[] = []
  readyState = 0
  onopen?: () => void
  onclose?: () => void
  onmessage?: (event: { data: string }) => void
  close = vi.fn(() => { this.readyState = 3; this.onclose?.() })
  send = vi.fn()

  constructor() { FixtureSocket.connections.push(this) }

  open() { this.readyState = FixtureSocket.OPEN; this.onopen?.() }
  frame(value: object) { this.onmessage?.({ data: JSON.stringify(value) }) }
}

afterEach(() => {
  FixtureSocket.connections.length = 0
  vi.unstubAllGlobals()
})

test('登录壳独享一条连接，401 同步失效，迟到帧不进入新会话', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ must_change_password: false }))
    .mockResolvedValueOnce(Response.json({ detail: '登录已失效' }, { status: 401 }))
    .mockResolvedValueOnce(Response.json({ must_change_password: false }))
    .mockResolvedValueOnce(Response.json({ ok: true }))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('WebSocket', FixtureSocket)
  vi.stubGlobal('location', new URL('http://example.invalid/overview'))
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  const callbacks = { onStatus: vi.fn(), onEvent: vi.fn(), onPasswordRequired: vi.fn() }
  const disconnected = createConsoleLive()
  disconnected.start(callbacks)()
  expect(FixtureSocket.connections).toHaveLength(0)
  await refreshAuth()

  const first = createConsoleLive()
  const connection = vi.fn()
  const chat = vi.fn()
  first.live.subscribe({ onConnection: connection, onChat: chat })
  const stopFirst = first.start(callbacks)
  const [firstSocket] = FixtureSocket.connections
  firstSocket.open()
  const lateSubscriber = vi.fn()
  const cancel = first.live.subscribe({ onConnection: lateSubscriber, onChat: lateSubscriber })
  expect(lateSubscriber).toHaveBeenCalledExactlyOnceWith(true)
  cancel()
  const receipt = { type: 'accepted', request_id: 1, message_key: 'web:fixture' }
  expect(first.live.sendChat({ text: '合成消息', request_id: 1 })).toBe(true)
  firstSocket.frame(receipt)
  expect(chat).toHaveBeenCalledExactlyOnceWith(receipt)
  expect(lateSubscriber).toHaveBeenCalledTimes(1)
  const unauthorized = apiData('/api/overview')
  await expect(unauthorized).rejects.toMatchObject({ status: 401 })
  expect(connection.mock.calls).toEqual([[false], [true], [false]])
  expect(firstSocket.close).toHaveBeenCalledOnce()
  expect(first.live.sendChat({ text: '已失去会话', request_id: 2 })).toBe(false)

  await refreshAuth()
  const second = createConsoleLive()
  const nextChat = vi.fn()
  second.live.subscribe({ onChat: nextChat })
  const stopSecond = second.start(callbacks)
  const secondSocket = FixtureSocket.connections[1]
  secondSocket.open()
  stopFirst()
  firstSocket.frame(receipt)
  expect(chat).toHaveBeenCalledTimes(1)
  expect(nextChat).not.toHaveBeenCalled()
  expect(second.live.sendChat({ text: '新会话的合成消息', request_id: 1 })).toBe(true)
  expect(first.live.sendChat({ text: '旧会话不能复活', request_id: 3 })).toBe(false)
  await logout()
  expect(secondSocket.close).toHaveBeenCalledOnce()
  expect(second.live.sendChat({ text: '已退出', request_id: 2 })).toBe(false)
  stopSecond()
})
