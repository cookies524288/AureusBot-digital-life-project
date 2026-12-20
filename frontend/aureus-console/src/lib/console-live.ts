import { createContext, useContext } from 'react'

import { adoptUpdateMode, getAuth, subscribeAuth } from './auth'
import { connectLive, type ChatFrame, type ChatSend, type LiveEvent, type LiveStatus } from './ws'

interface LiveSubscriber {
  onConnection?: (connected: boolean) => void
  onChat?: (frame: ChatFrame) => void
  onEvent?: (event: LiveEvent) => void
}

export interface ConsoleLive {
  sendChat: (message: ChatSend) => boolean
  subscribe: (subscriber: LiveSubscriber) => () => void
}

export const ConsoleLiveContext = createContext<ConsoleLive | null>(null)

export function useConsoleLive() {
  const live = useContext(ConsoleLiveContext)
  if (!live) throw new Error('实时连接只能在登录后的控制台中使用。')
  return live
}

interface ShellLiveCallbacks {
  onEvent: (event: LiveEvent) => void
  onStatus: (status: LiveStatus) => void
  onPasswordRequired: () => void
}

export function createConsoleLive() {
  const subscribers = new Set<LiveSubscriber>()
  let connected = false
  let transport: ReturnType<typeof connectLive> | undefined

  function start(callbacks: ShellLiveCallbacks) {
    if (getAuth().mode !== 'ready') return () => {}
    if (transport) throw new Error('当前控制台已有实时连接。')
    const unsubscribeAuth = subscribeAuth(() => {
      if (getAuth().mode !== 'ready') stop()
    })

    function stop() {
      unsubscribeAuth()
      const connection = transport
      transport = undefined
      connection?.stop()
      subscribers.clear()
    }

    transport = connectLive({
      ...callbacks,
      onReconnectStatus: adoptUpdateMode,
      onEvent(event) {
        callbacks.onEvent(event)
        for (const subscriber of subscribers) subscriber.onEvent?.(event)
      },
      onChat(frame) {
        for (const subscriber of subscribers) subscriber.onChat?.(frame)
      },
      onConnection(value) {
        connected = value
        for (const subscriber of subscribers) subscriber.onConnection?.(value)
      },
    })
    return stop
  }

  const live: ConsoleLive = {
    sendChat: message => getAuth().mode === 'ready' && (transport?.sendChat(message) ?? false),
    subscribe(subscriber) {
      subscribers.add(subscriber)
      subscriber.onConnection?.(connected)
      return () => { subscribers.delete(subscriber) }
    },
  }
  return { live, start }
}
