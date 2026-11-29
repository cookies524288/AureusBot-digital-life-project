import { getAuth, subscribeAuth } from '../../lib/auth'

let pending: { query: string; clear(): void } | undefined

export function offerGraphQuery(query: string, subscribeLeave: (clear: () => void) => () => void) {
  pending?.clear()
  if (getAuth().mode !== 'ready') return () => {}
  const unsubscribeAuth = subscribeAuth(() => { if (getAuth().mode !== 'ready') clear() })
  const unsubscribeLeave = subscribeLeave(clear)
  function clear() {
    unsubscribeAuth()
    unsubscribeLeave()
    if (pending?.clear === clear) pending = undefined
  }
  pending = { query, clear }
  return clear
}

export function takeGraphQuery() {
  const current = pending
  current?.clear()
  return getAuth().mode === 'ready' ? current?.query ?? '' : ''
}
