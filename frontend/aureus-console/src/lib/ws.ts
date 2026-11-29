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

export type LiveStatus = 'connecting' | 'connected' | 'reconnecting' | 'unavailable'

interface LiveCallbacks {
  onEvent: (event: LiveEvent) => void
  onStatus: (status: LiveStatus) => void
  onPasswordRequired: () => void
}

export function connectLive({ onEvent, onStatus, onPasswordRequired }: LiveCallbacks) {
  let socket: WebSocket | undefined
  let reconnectTimer: ReturnType<typeof setTimeout> | undefined
  let watchdog: ReturnType<typeof setTimeout> | undefined
  let disconnectNotice: ReturnType<typeof setTimeout> | undefined
  let probe: AbortController | undefined
  let attempts = 0
  let stopped = false
  let needsResync = false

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
      if (needsResync) {
        needsResync = false
        onEvent({ type: 'event', topic: 'resync' })
      }
    }
    connection.onmessage = event => {
      if (connection !== socket) return
      armWatchdog(connection)
      if (typeof event.data !== 'string') return
      let message: LiveEvent | null
      try {
        message = JSON.parse(event.data) as LiveEvent | null
      } catch {
        return
      }
      if (message?.type === 'event' && typeof message.topic === 'string' && message.topic !== 'ping') {
        onEvent(message)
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
    connection?.close()
    document.removeEventListener('visibilitychange', reconnectVisible)
    window.removeEventListener('online', reconnectOnline)
  }

  onStatus('connecting')
  openSocket()
  document.addEventListener('visibilitychange', reconnectVisible)
  window.addEventListener('online', reconnectOnline)
  return stop
}
