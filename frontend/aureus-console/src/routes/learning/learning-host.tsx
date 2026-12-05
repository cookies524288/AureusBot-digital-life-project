import { useEffect, useRef, useState } from 'react'
import { useRouter } from '@tanstack/react-router'

import { requestLogin, useAuth } from '../../lib/auth'
import { useConsoleLive } from '../../lib/console-live'
import { currentFont } from '../../lib/font'
import { currentTheme, subscribeTheme } from '../../lib/theme'
import { beginInitialRead } from '../../lib/wait'
import { Button, PageHeader } from '../../ui'
import '../console-pages.css'
import './learning-host.css'

declare global {
  interface Window {
    __aureusWorkbenchHost?: HTMLElement
    __aureusWorkbenchSession?: number
    __aureusWorkbenchLoad?: Promise<void>
    __aureusWorkbenchMount?: (host: HTMLElement, session?: number) => void
  }
}

let sessionNumber = 0

async function loadWorkbench(root: HTMLElement, session: number, isActive: () => boolean) {
  const previous = window.__aureusWorkbenchLoad ?? Promise.resolve()
  const load = previous.then(async () => {
    if (!isActive()) return
    window.__aureusWorkbenchHost = root
    window.__aureusWorkbenchSession = session
    // 不拼接 ?session= 查询参数，避免每次进入重复下载并泄漏 ESM 模块缓存。
    const modulePath = '/learning-workbench/workbench.js'
    await import(/* @vite-ignore */ modulePath)
    if (isActive()) {
      window.__aureusWorkbenchMount?.(root, session)
    }
  })
  window.__aureusWorkbenchLoad = load.catch(() => undefined)
  try {
    await load
  } finally {
    if (window.__aureusWorkbenchHost === root) {
      delete window.__aureusWorkbenchHost
      if (window.__aureusWorkbenchSession === session) delete window.__aureusWorkbenchSession
    }
  }
}

function endWorkbench() {
  window.dispatchEvent(new Event('aureus-learning-session-end'))
}

function syncHostAppearance(container: HTMLElement, root?: HTMLElement) {
  const dark = currentTheme() === 'dark'
  const font = currentFont()
  container.classList.toggle('dark', dark)
  container.dataset.font = font
  if (root) {
    root.classList.toggle('dark', dark)
    root.dataset.font = font
  }
}

export default function LearningHost() {
  const auth = useAuth()
  const live = useConsoleLive()
  const router = useRouter()
  const host = useRef<HTMLDivElement>(null)
  const rootRef = useRef<HTMLElement | undefined>(undefined)
  const [error, setError] = useState('')
  const mounted = useRef(true)
  const activeSession = useRef(0)
  const loginRequested = useRef(false)

  useEffect(() => {
    if (auth.mode !== 'ready') {
      endWorkbench()
      host.current?.shadowRoot?.replaceChildren()
      rootRef.current = undefined
      return
    }
    mounted.current = true
    const container = host.current
    if (!container) return () => { mounted.current = false }
    // 复用已有的 shadowRoot，避免在 auth.mode 恢复时重复 attachShadow 抛错。
    const shadow = container.shadowRoot ?? container.attachShadow({ mode: 'open' })
    shadow.replaceChildren()
    const root = document.createElement('div')
    root.id = 'root'
    rootRef.current = root
    syncHostAppearance(container, root)
    shadow.append(root)
    const style = document.createElement('link')
    style.rel = 'stylesheet'
    style.href = '/learning-workbench/workbench.css'
    style.crossOrigin = 'anonymous'
    const styled = new Promise<void>((resolve, reject) => {
      style.onload = () => resolve()
      style.onerror = () => reject(new Error('学习工作台样式加载失败。'))
    })
    shadow.append(style)
    const session = ++sessionNumber
    activeSession.current = session
    const initialReadDone = beginInitialRead()
    const isActive = () => mounted.current && activeSession.current === session
    void Promise.all([styled, loadWorkbench(root, session, isActive)])
      .catch(failure => {
        if (isActive()) setError(failure instanceof Error ? failure.message : '学习工作台加载失败。')
      })
      .finally(initialReadDone)
    window.dispatchEvent(new Event('aureus-learning-enter'))
    const unauthorized = (event: Event) => {
      const next = (event as CustomEvent<{ next?: unknown }>).detail?.next
      loginRequested.current = true
      requestLogin(next === '/learning' ? next : '/learning')
    }
    window.addEventListener('aureus-login-required', unauthorized)
    return () => {
      mounted.current = false
      initialReadDone()
      style.onload = style.onerror = null
      window.dispatchEvent(new Event('aureus-learning-leave'))
      endWorkbench()
      window.removeEventListener('aureus-login-required', unauthorized)
      if (window.__aureusWorkbenchHost === root) delete window.__aureusWorkbenchHost
      if (window.__aureusWorkbenchSession === session) delete window.__aureusWorkbenchSession
    }
  }, [auth.mode])

  useEffect(() => {
    const sync = () => {
      if (host.current) syncHostAppearance(host.current, rootRef.current)
    }
    sync()
    const unsubscribeTheme = subscribeTheme(sync)
    const observer = new MutationObserver(sync)
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-font', 'data-theme', 'class'] })
    return () => {
      unsubscribeTheme()
      observer.disconnect()
    }
  }, [])

  useEffect(() => live.subscribe({
    onEvent(event) {
      if (event.topic === 'resync') {
        window.dispatchEvent(new CustomEvent('aureus-learning-refresh', { detail: { resource: 'resync' } }))
      }
    },
  }), [live])

  useEffect(() => {
    if (auth.mode === 'login' && loginRequested.current) {
      loginRequested.current = false
      void router.navigate({ to: '/auth', search: { next: '/learning' }, replace: true })
    }
  }, [auth.mode, router])

  return <section className="learning-host-page" aria-labelledby="learning-title">
    <PageHeader className="learning-host-heading" title="学习" headingId="learning-title" />
    {error && <div className="console-page-error" role="alert">{error}<Button onClick={() => location.reload()}>重新加载学习工作台</Button></div>}
    <div ref={host} className="learning-workbench-host" data-dashboard-style="aureus" aria-label="学习工作台" />
  </section>
}
