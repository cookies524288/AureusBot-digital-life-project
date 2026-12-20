import { useSyncExternalStore } from 'react'

import { advanceApiSession, apiData, apiFailure, setUnauthorizedHandler } from './api'
import { typedGet, typedGetResponse, typedPost, typedPostResponse, type EndpointResponse } from './typed-api'
import { queryClient } from './query'
import { clearActiveRequests } from './wait'

export type SessionStatus = EndpointResponse<'GET /api/status'>

const DEFAULT_BOT_PRONOUN = 'Ta'

type ReadyState = { mode: 'ready'; canOpenTerminal?: true; canRestart?: true }

type AuthState =
  | { mode: 'checking' }
  | { mode: 'login'; message?: string }
  | { mode: 'change'; mandatory: boolean }
  | ReadyState
  | { mode: 'error'; error: Error }
  | { mode: 'shutdown' }

let state: AuthState = { mode: 'checking' }
let readyState: ReadyState = { mode: 'ready' }
let botPronoun = DEFAULT_BOT_PRONOUN
let pronounRevision = 0
let lastCrash: SessionStatus['last_crash']
let pendingStatus: Promise<void> | undefined
let generation = 0
let incremental = true

export function incrementalUpdates() { return incremental }

export function adoptUpdateMode(status: SessionStatus) {
  incremental = status.incremental_updates !== false
}
const listeners = new Set<() => void>()

function setAuth(next: AuthState) {
  state = next
  notifyAuth()
}

function notifyAuth() {
  for (const listener of listeners) listener()
}

export function getAuth() {
  return state
}

export function subscribeAuth(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useAuth() {
  return useSyncExternalStore(subscribeAuth, getAuth)
}

export function getLastCrash() {
  return state.mode === 'ready' ? lastCrash : undefined
}

export function useLastCrash() {
  return useSyncExternalStore(subscribeAuth, getLastCrash, getLastCrash)
}

export async function acknowledgeCrash() {
  const summary = getLastCrash()
  if (!summary) return
  const result = await typedPost('/api/crash/ack', undefined)
  if (result.ok !== true) throw new Error('未收到确认结果。')
  if (lastCrash === summary) {
    lastCrash = undefined
    notifyAuth()
  }
}

export function useBotPronoun() {
  return useSyncExternalStore(subscribeAuth, getBotPronoun, getBotPronoun)
}

export function getBotPronoun() {
  return state.mode === 'ready' ? botPronoun : DEFAULT_BOT_PRONOUN
}

export async function refreshBotPronoun() {
  const session = state
  if (session.mode !== 'ready') return
  const revision = ++pronounRevision
  try {
    const status = await typedGet('/api/status', { signal: AbortSignal.timeout(5_000) })
    if (session === state && revision === pronounRevision) updateBotPronoun(status.bot_pronoun ?? DEFAULT_BOT_PRONOUN)
  } catch (error) {
    if (session === state && revision === pronounRevision) throw error
  }
}

export function updateBotPronoun(pronoun: string) {
  pronounRevision++
  const next = pronoun || DEFAULT_BOT_PRONOUN
  if (state.mode !== 'ready' || next === botPronoun) return
  botPronoun = next
  notifyAuth()
}

function resetSession(next: AuthState) {
  generation += 1
  incremental = true
  pendingStatus = undefined
  botPronoun = DEFAULT_BOT_PRONOUN
  lastCrash = undefined
  readyState = { mode: 'ready' }
  advanceApiSession()
  setAuth(next)
  queryClient.clear()
  clearActiveRequests()
}

setUnauthorizedHandler(() => {
  if (state.mode === 'ready' || state.mode === 'change') {
    resetSession({ mode: 'login', message: '登录已失效，请重新登录。' })
  }
})

export function refreshAuth() {
  if (pendingStatus) return pendingStatus
  const current = generation
  pendingStatus = typedGetResponse('/api/status', { ignoreUnauthorized: true }).then(response => {
    if (current !== generation) return
    if (response.status === 401) {
      resetSession({ mode: 'login' })
    } else if (!response.ok) {
      setAuth({ mode: 'error', error: apiFailure(response) })
    } else if (typeof response.data?.must_change_password !== 'boolean') {
      setAuth({ mode: 'error', error: new Error('服务未返回登录状态。') })
    } else if (response.data.must_change_password) {
      setAuth({ mode: 'change', mandatory: true })
    } else {
      adoptUpdateMode(response.data)
      botPronoun = response.data.bot_pronoun || DEFAULT_BOT_PRONOUN
      lastCrash = response.data.last_crash
      readyState = {
        mode: 'ready',
        ...(response.data.can_open_terminal && { canOpenTerminal: true }),
        ...(response.data.restart_instance && { canRestart: true }),
      }
      setAuth(readyState)
    }
  }).catch((error: Error) => {
    if (current === generation) setAuth({ mode: 'error', error })
  }).finally(() => {
    if (current === generation) pendingStatus = undefined
  })
  return pendingStatus
}

export async function login(password: string) {
  const current = generation
  await typedPost('/api/login', { password }, { ignoreUnauthorized: true })
  if (current !== generation) return
  resetSession({ mode: 'checking' })
  await refreshAuth()
}

export function requestPasswordChange() {
  if (state.mode === 'ready') setAuth({ mode: 'change', mandatory: false })
}

export function requestLogin(next: string = '/overview') {
  if (state.mode === 'login' || state.mode === 'checking') return
  resetSession({ mode: 'login', message: '登录已失效，请重新登录。' })
}

export function cancelPasswordChange() {
  if (state.mode === 'change' && !state.mandatory) {
    setAuth(readyState)
  }
}

export async function changePassword(oldPassword: string, newPassword: string) {
  const current = generation
  const response = await typedPostResponse('/api/password', { old_password: oldPassword, new_password: newPassword },
    { ignoreUnauthorized: true })
  if (response.status === 401) {
    const check = await typedGetResponse('/api/status', { ignoreUnauthorized: true })
    if (current === generation && check.status === 401) {
      resetSession({ mode: 'login', message: '登录已失效，请重新登录。' })
    }
  }
  if (!response.ok) throw apiFailure(response)
  if (current === generation) {
    resetSession({ mode: 'login', message: '密码已修改，所有设备都已退出，请用新密码重新登录。' })
  }
}

export async function logout() {
  const current = generation
  const response = await typedPostResponse('/api/logout', undefined, { ignoreUnauthorized: true })
  if (!response.ok && response.status !== 401) throw apiFailure(response)
  if (current === generation) resetSession({ mode: 'login', message: '已退出登录。' })
}

export function showShutdown() {
  resetSession({ mode: 'shutdown' })
}

export async function shutdown() {
  await apiData('/api/shutdown', { method: 'POST' })
  showShutdown()
}
