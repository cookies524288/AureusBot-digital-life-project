import { afterEach, beforeEach, expect, test, vi } from 'vitest'

import { connectLive } from './ws'

class FakeSocket {
  static OPEN = 1
  static connections: FakeSocket[] = []
  readyState = 0
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: () => void
  close = vi.fn(() => { this.readyState = 3; this.onclose?.() })
  send = vi.fn()

  constructor(readonly url: string) { FakeSocket.connections.push(this) }

  receive(topic: string) { this.onmessage?.({ data: JSON.stringify({ type: 'event', topic }) }) }
  open() { this.readyState = FakeSocket.OPEN; this.onopen?.() }
  frame(frame: object) { this.onmessage?.({ data: JSON.stringify(frame) }) }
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
  return { onEvent: vi.fn(), onStatus: vi.fn(), onPasswordRequired: vi.fn(), onConnection: vi.fn(), onChat: vi.fn() }
}

test('连接真实协议、忽略 ping、传递 resync；停止时关闭并清计时器', async () => {
  const events = callbacks()
  const { stop } = connectLive(events)
  const [socket] = FakeSocket.connections
  expect(socket.url).toBe('wss://example.invalid/ws?events=1')
  socket.open()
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
  const { stop } = connectLive(events)
  FakeSocket.connections[0].open()
  FakeSocket.connections[0].close()
  await vi.advanceTimersByTimeAsync(999)
  expect(probe).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1)
  expect(probe).toHaveBeenCalledOnce()
  await vi.advanceTimersByTimeAsync(1_999)
  expect(FakeSocket.connections).toHaveLength(1)
  await vi.advanceTimersByTimeAsync(1)
  expect(FakeSocket.connections).toHaveLength(2)
  FakeSocket.connections[1].open()
  expect(events.onEvent).toHaveBeenCalledExactlyOnceWith({ type: 'event', topic: 'resync' })
  FakeSocket.connections[1].close()
  await vi.advanceTimersByTimeAsync(1_000)
  expect(events.onStatus).toHaveBeenLastCalledWith('unavailable')
  await vi.advanceTimersByTimeAsync(60_000)
  expect(probe).toHaveBeenCalledTimes(3)
  stop()
})

test('在同一事件连接中发送一帧，保留四种回执原字段，不接收不合法帧', () => {
  const events = callbacks()
  const { stop, sendChat } = connectLive(events)
  const [socket] = FakeSocket.connections
  const message = { text: '合成私聊', request_id: 21 }
  expect(sendChat(message)).toBe(false)
  socket.open()
  expect(sendChat({ ...message, request_id: 0 })).toBe(false)
  expect(sendChat(message)).toBe(true)
  expect(socket.send).toHaveBeenCalledExactlyOnceWith(JSON.stringify(message))
  expect(FakeSocket.connections).toHaveLength(1)
  const frames = [
    { type: 'accepted', request_id: 21, message_key: 'web:fixture' },
    { type: 'error', request_id: 22, detail: '队列已满', code: 'inbound_queue_full' },
    { type: 'error', detail: '没有请求号的错误' },
    { type: 'reply', sender: '她', content: '合成回复', id: 32, delivery_key: '32:0', channel: 'web', time: '2026-11-30T00:00:00Z' },
    { type: 'notice', content: '合成提醒', channel: 'web' },
  ]
  for (const frame of frames) socket.frame(frame)
  socket.frame({ type: 'accepted', request_id: 21 })
  socket.frame({ type: 'reply', content: { invalid: true } })
  socket.receive('round')
  expect(events.onChat.mock.calls).toEqual(frames.map(frame => [frame]))
  expect(events.onEvent).toHaveBeenCalledExactlyOnceWith({ type: 'event', topic: 'round' })
  stop()
})

test('断线即时告知，旧帧被丢弃，重连后不补发；关闭后不发送', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ must_change_password: false })))
  const events = callbacks()
  const { stop, sendChat } = connectLive(events)
  const [first] = FakeSocket.connections
  first.open()
  expect(sendChat({ text: '结果待确认', request_id: 1 })).toBe(true)
  first.close()
  expect(events.onConnection.mock.calls).toEqual([[true], [false]])
  expect(events.onStatus).not.toHaveBeenCalledWith('reconnecting')
  expect(sendChat({ text: '断线时拒绝', request_id: 2 })).toBe(false)
  first.frame({ type: 'accepted', request_id: 1, message_key: 'web:late' })
  expect(events.onChat).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(1_000)
  const second = FakeSocket.connections[1]
  second.open()
  expect(events.onConnection.mock.calls).toEqual([[true], [false], [true]])
  expect(second.send).not.toHaveBeenCalled()
  stop()
  expect(events.onConnection).toHaveBeenLastCalledWith(false)
  expect(sendChat({ text: '停止后拒绝', request_id: 3 })).toBe(false)
})
