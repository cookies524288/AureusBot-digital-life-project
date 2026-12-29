import { api } from './api'
import type { SessionStatus } from './auth'

const RECONNECT_BASE_MS = 1_000
const RECONNECT_MAX_MS = 30_000
const RECONNECT_PROBE_MS = 10_000
const SILENCE_LIMIT_MS = 90_000
const DISCONNECT_NOTICE_MS = 5_000

export interface LiveEvent {
  type: 'event'
  topic: string
  data?: unknown
}

export interface ChatSend {
  text: string
  request_id: number
}

export type ChatFrame =
  | { type: 'accepted'; request_id: number; message_key: string }
  | { type: 'error'; detail: string; request_id?: number; code?: string }
  | { type: 'reply' | 'notice'; content: string; sender?: string; channel?: string;
      id?: number; delivery_key?: string; time?: string }

function requestId(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 1
}

function isChatFrame(value: Record<string, unknown>): value is Record<string, unknown> & ChatFrame {
  if (value.type === 'accepted') return requestId(value.request_id) && typeof value.message_key === 'string'
  if (value.type === 'error') {
    return typeof value.detail === 'string' && (value.request_id === undefined || requestId(value.request_id))
      && (value.code === undefined || typeof value.code === 'string')
  }
  return (value.type === 'reply' || value.type === 'notice') && typeof value.content === 'string'
    && (value.id === undefined || typeof value.id === 'number')
    && (value.delivery_key === undefined || typeof value.delivery_key === 'string')
    && (value.time === undefined || typeof value.time === 'string')
    && (value.channel === undefined || typeof value.channel === 'string')
    && (value.sender === undefined || typeof value.sender === 'string')
}

export type LiveStatus = 'connecting' | 'connected' | 'reconnecting' | 'unavailable'

interface LiveCallbacks {
  onEvent: (event: LiveEvent) => void
  onStatus: (status: LiveStatus) => void
  onPasswordRequired: () => void
  onReconnectStatus?: (status: SessionStatus) => void
  onConnection?: (connected: boolean) => void
  onChat?: (frame: ChatFrame) => void
}

export function connectLive({ onEvent, onStatus, onPasswordRequired, onReconnectStatus, onConnection, onChat }: LiveCallbacks) {
  let socket: WebSocket | undefined
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined
  let watchdog: ReturnType<typeof setTimeout> | undefined
  let disconnectNotice: ReturnType<typeof setTimeout> | undefined
  let probe: AbortController | undefined
  let attempts = 0
  let stopped = false
  let needsResync = false
  let connected = false

  function setConnected(value: boolean) {
    if (value === connected) return
    connected = value
    onConnection?.(value)
  }

  function armWatchdog(connection: WebSocket) {
    clearTimeout(watchdog)
    watchdog = setTimeout(() => {
      connection.close()
      disconnect(connection)
    }, SILENCE_LIMIT_MS)
  }

  function scheduleReconnect() {
    if (stopped || reconnectTimer !== undefined) return
    const delay = Math.min(RECONNECT_BASE_MS * 2 ** attempts, RECONNECT_MAX_MS)
    attempts += 1
    reconnectTimer = setTimeout(attemptReconnect, delay)
  }

  function disconnect(connection: WebSocket) {
    if (connection !== socket || stopped) return
    socket = undefined
    clearTimeout(watchdog)
    setConnected(false)
    needsResync = true
    disconnectNotice ??= setTimeout(() => onStatus('reconnecting'), DISCONNECT_NOTICE_MS)
    scheduleReconnect()
  }

  async function attemptReconnect() {
    clearTimeout(reconnectTimer)
    reconnectTimer = undefined
    if (stopped || socket || probe) return
    const controller = new AbortController()
    probe = controller
    const timeout = setTimeout(() => controller.abort(), RECONNECT_PROBE_MS)
    try {
      const response = await api<SessionStatus>('/api/status', { signal: controller.signal })
      if (stopped) return
      if (response.status === 401 || response.status === 403) {
        stop()
        onStatus('unavailable')
      } else if (response.ok && response.data?.must_change_password === true) {
        stop()
        onPasswordRequired()
      } else if (response.ok && response.data?.must_change_password === false) {
        onReconnectStatus?.(response.data)
        openSocket()
      } else {
        scheduleReconnect()
      }
    } catch {
      if (!stopped) scheduleReconnect()
    } finally {
      clearTimeout(timeout)
      probe = undefined
    }
  }

  function openSocket() {
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const connection = new WebSocket(`${scheme}//${location.host}/ws?events=1`)
    socket = connection
    armWatchdog(connection)
    connection.onopen = () => {
      if (connection !== socket) return
      attempts = 0
      clearTimeout(disconnectNotice)
      disconnectNotice = undefined
      armWatchdog(connection)
      onStatus('connected')
      setConnected(true)
      if (needsResync) {
        needsResync = false
        onEvent({ type: 'event', topic: 'resync' })
      }
    }
    connection.onmessage = event => {
      if (connection !== socket) return
      armWatchdog(connection)
      if (typeof event.data !== 'string') return
      let message: unknown
      try {
        message = JSON.parse(event.data)
      } catch {
        return
      }
      if (!message || typeof message !== 'object') return
      const frame = message as Record<string, unknown>
      if (frame.type === 'event' && typeof frame.topic === 'string' && frame.topic !== 'ping') {
        onEvent({ type: 'event', topic: frame.topic, ...(Object.hasOwn(frame, 'data') && { data: frame.data }) })
      } else if (isChatFrame(frame)) {
        onChat?.(frame)
      }
    }
    connection.onclose = () => disconnect(connection)
  }

  const reconnectVisible = () => {
    if (!document.hidden && reconnectTimer !== undefined) void attemptReconnect()
  }
  const reconnectOnline = () => {
    if (reconnectTimer !== undefined) void attemptReconnect()
  }

  function stop() {
    stopped = true
    clearTimeout(reconnectTimer)
    clearTimeout(watchdog)
    clearTimeout(disconnectNotice)
    probe?.abort()
    const connection = socket
    socket = undefined
    setConnected(false)
    connection?.close()
    document.removeEventListener('visibilitychange', reconnectVisible)
    window.removeEventListener('online', reconnectOnline)
  }

  function sendChat({ text, request_id }: ChatSend): boolean {
    if (!connected || socket?.readyState !== WebSocket.OPEN || !requestId(request_id)) return false
    try {
      socket.send(JSON.stringify({ text, request_id }))
      return true
    } catch {
      return false
    }
  }

  onStatus('connecting')
  openSocket()
  document.addEventListener('visibilitychange', reconnectVisible)
  window.addEventListener('online', reconnectOnline)
  return { stop, sendChat }
}
