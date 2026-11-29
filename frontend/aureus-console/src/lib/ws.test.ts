import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import { connectLive } from './ws'

class FakeSocket {
  static connections: FakeSocket[] = []
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: () => void
  close = vi.fn(() => this.onclose?.())

  constructor(readonly url: string) { FakeSocket.connections.push(this) }

  receive(topic: string) { this.onmessage?.({ data: JSON.stringify({ type: 'event', topic }) }) }
}

beforeEach(() => {
  FakeSocket.connections.length = 0
  vi.useFakeTimers()
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('location', new URL('https://example.invalid/timeline'))
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  vi.stubGlobal('window', new EventTarget())
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function callbacks() {
  return { onEvent: vi.fn(), onStatus: vi.fn(), onPasswordRequired: vi.fn() }
}

test('连接真实协议、忽略 ping、传递 resync；停止时关闭并清计时器', async () => {
  const events = callbacks()
  const stop = connectLive(events)
  const [socket] = FakeSocket.connections
  expect(socket.url).toBe('wss://example.invalid/ws?events=1')
  socket.onopen?.()
  await vi.advanceTimersByTimeAsync(89_999)
  socket.receive('ping')
  socket.receive('resync')
  await vi.advanceTimersByTimeAsync(89_999)
  expect(socket.close).not.toHaveBeenCalled()
  expect(events.onEvent.mock.calls).toEqual([[{ type: 'event', topic: 'resync' }]])
  expect(events.onStatus.mock.calls).toEqual([['connecting'], ['connected']])
  stop()
  expect(socket.close).toHaveBeenCalledOnce()
  expect(vi.getTimerCount()).toBe(0)
})

test('断线探测失败按 1、2 秒递增，恢复后标记 resync；401 停止重试', async () => {
  const probe = vi.fn()
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ must_change_password: false }))
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
  vi.stubGlobal('fetch', probe)
  const events = callbacks()
  const stop = connectLive(events)
  FakeSocket.connections[0].onopen?.()
  FakeSocket.connections[0].close()
  await vi.advanceTimersByTimeAsync(999)
  expect(probe).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1)
  expect(probe).toHaveBeenCalledOnce()
  await vi.advanceTimersByTimeAsync(1_999)
  expect(FakeSocket.connections).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(1)
  expect(FakeSocket.connections).toHaveLength(2)
  FakeSocket.connections[1].onopen?.()
  expect(events.onEvent).toHaveBeenCalledExactlyOnceWith({ type: 'event', topic: 'resync' })
  FakeSocket.connections[1].close()
  await vi.advanceTimersByTimeAsync(1_000)
  expect(events.onStatus).toHaveBeenLastCalledWith('unavailable')
  await vi.advanceTimersByTimeAsync(60_000)
  expect(probe).toHaveBeenCalledTimes(3)
  stop()
})
