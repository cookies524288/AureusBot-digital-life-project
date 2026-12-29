import { useSyncExternalStore } from 'react'

import { typedDelete, typedGet, typedPostForm, typedPut, type EndpointResponse } from './typed-api'
import { currentTheme, subscribeTheme } from './theme'
import { setIconOverrides, type IconName, type IconOverride } from '../ui/icons/registry'
import { applyMotionPresets } from '../ui/motion/presets'

export const BUILTIN_THEME_PACK = 'builtin-warm-paper'
export const THEME_PACK_CHANGE = 'aureus-theme-pack-change'
export const THEME_PACK_QUERY_KEY = ['theme-packs'] as const
export const THEME_PACK_API = '/api/theme-packs'
const startupTimeoutMs = 4000
const reducedMotionStyle = `@layer aureus-theme-reduced-motion { @media (prefers-reduced-motion: reduce) { :where(*, *::before, *::after) { animation: none !important; transition: none !important; } } }`
let reducedMotionGuard: HTMLStyleElement | undefined

export type ActiveThemePack = EndpointResponse<'GET /api/theme-packs/active'>
export type ThemePack = ActiveThemePack['pack']

export function readThemePacks(signal: AbortSignal) {
  return typedGet(THEME_PACK_API, { signal })
}

export function selectThemePack(packId: string) {
  return typedPut('/api/theme-packs/active', { pack_id: packId })
}

export function importThemePack(file: File, overwrite: boolean) {
  return typedPostForm('/api/theme-packs/import', { file, overwrite: overwrite || undefined })
}

export function deleteThemePack(packId: string) {
  return typedDelete('/api/theme-packs/{pack_id}', { path: { pack_id: packId } })
}

interface ThemePackState {
  active?: ActiveThemePack
  modeFallback: boolean
  error?: string
}

const builtinState: ThemePackState = { modeFallback: false }
let state = builtinState
let active: ActiveThemePack | undefined
let readyStyles: HTMLLinkElement[] = []
let stylesheetKey: string | undefined
let loading: AbortController | undefined
let startup: Promise<void> | undefined
let activationSequence = 0
const listeners = new Set<() => void>()

function ensureReducedMotionGuard() {
  if (reducedMotionGuard) return
  reducedMotionGuard = document.createElement('style')
  reducedMotionGuard.dataset.themePackReducedMotion = ''
  reducedMotionGuard.textContent = reducedMotionStyle
  document.head.prepend(reducedMotionGuard)
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useThemePackState() {
  return useSyncExternalStore(subscribe, () => state, () => builtinState)
}

export function themePackMessage(state: ThemePackState) {
  return state.error ?? state.active?.fallback_reason ?? (state.modeFallback
    ? '当前材质包没有提供此明暗模式，已使用默认材质。' : undefined)
}

function packAsset(packId: string, path: string, revision: string) {
  const url = new URL(path, location.origin)
  if (url.origin !== location.origin || !url.pathname.startsWith(`/themes/${packId}/`)) {
    throw new Error('材质包包含不属于此包的资源地址。')
  }
  url.searchParams.set('revision', revision)
  return url.pathname + url.search
}

function stageStylesheet(href: string, signal: AbortSignal) {
  const link = document.createElement('link')
  link.rel = 'stylesheet'
  link.href = href
  link.media = 'not all'
  link.dataset.themePackStylesheet = ''
  const loaded = new Promise<void>((resolve, reject) => {
    function finish(error?: unknown) {
      link.onload = link.onerror = null
      signal.removeEventListener('abort', abort)
      if (error) reject(error)
      else resolve()
    }
    function abort() { finish(signal.reason) }
    link.onload = () => finish()
    link.onerror = () => finish(new Error('材质包样式表无法加载。'))
    signal.addEventListener('abort', abort, { once: true })
  })
  document.head.append(link)
  return { link, loaded }
}

function publish(pack: ThemePack | undefined, modeFallback: boolean, error?: string) {
  const icons: Partial<Record<IconName, IconOverride>> = {}
  if (pack && active) {
    for (const [name, icon] of Object.entries(pack.icons ?? {})) {
      icons[name as IconName] = { ...icon, src: packAsset(pack.id, icon.src, active.revision) }
    }
  }
  setIconOverrides(icons)
  applyMotionPresets(pack?.motion_presets ?? {})
  state = { active, modeFallback, error }
  for (const listener of listeners) listener()
  window.dispatchEvent(new CustomEvent(THEME_PACK_CHANGE, { detail: state }))
}

async function updateAppearance() {
  loading?.abort()
  const request = new AbortController()
  loading = request
  const mode = currentTheme()
  const modeFallback = Boolean(active && !active.pack.modes.includes(mode))
  const pack = modeFallback || active?.pack.id === BUILTIN_THEME_PACK ? undefined : active?.pack
  const revision = active?.revision ?? ''
  const nextKey = pack ? `${pack.id}:${revision}` : undefined
  const staged: ReturnType<typeof stageStylesheet>[] = []
  const timer = setTimeout(() => request.abort(new Error('等待材质包样式表超时。')), startupTimeoutMs)
  try {
    if (nextKey !== stylesheetKey) {
      const hrefs = pack?.entry_css?.map(path => packAsset(pack.id, path, revision)) ?? []
      staged.push(...hrefs.map(href => stageStylesheet(href, request.signal)))
      await Promise.all(staged.map(sheet => sheet.loaded))
      if (loading !== request) return
      readyStyles.forEach(link => link.remove())
      readyStyles = staged.map(sheet => sheet.link)
      stylesheetKey = nextKey
      readyStyles.forEach(link => { link.media = 'all' })
    }
    publish(pack, modeFallback)
  } catch (failure) {
    if (loading !== request) return
    readyStyles.forEach(link => link.remove())
    readyStyles = []
    stylesheetKey = undefined
    publish(undefined, modeFallback, failure instanceof Error ? failure.message : String(failure))
  } finally {
    clearTimeout(timer)
    request.abort()
    for (const {link} of staged) if (!readyStyles.includes(link)) link.remove()
  }
}

/** 应用已持久化的材质包，等资源可用后一起切换。 */
export function applyActiveThemePack(value: ActiveThemePack) {
  activationSequence += 1
  active = value
  return updateAppearance()
}

export async function refreshThemePack() {
  const sequence = ++activationSequence
  try {
    const value = await typedGet('/api/theme-packs/active', {
      ignoreUnauthorized: true,
      signal: AbortSignal.timeout(startupTimeoutMs),
    })
    if (sequence === activationSequence) await applyActiveThemePack(value)
  } catch (failure) {
    if (sequence === activationSequence) throw failure
  }
}

export function reportThemePackReadFailure(failure: unknown) {
  state = { ...state, error: failure instanceof Error ? failure.message : String(failure) }
  for (const listener of listeners) listener()
}

/** 登录页面和控制台都在首次挂载前加载同一份公开材质配置。 */
export function initializeThemePack() {
  ensureReducedMotionGuard()
  startup ??= refreshThemePack().catch(reportThemePackReadFailure).then(() => {
    subscribeTheme(() => { void updateAppearance() })
  })
  return startup
}
