import { useEffect, useRef, useState } from 'react'
import { useRouter } from '@tanstack/react-router'

import { requestLogin, useAuth } from '../../lib/auth'
import '../console-pages.css'
import './learning-host.css'

declare global {
  interface Window {
    __aureusWorkbenchHost?: HTMLElement
    __aureusWorkbenchSession?: number
    __aureusWorkbenchLoad?: Promise<void>
  }
}

let sessionNumber = 0

async function loadWorkbench(root: HTMLElement, session: number) {
  const previous = window.__aureusWorkbenchLoad ?? Promise.resolve()
  const load = previous.then(async () => {
    window.__aureusWorkbenchHost = root
    window.__aureusWorkbenchSession = session
    await import(/* @vite-ignore */ `/learning-workbench/workbench.js?session=${session}`)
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

export default function LearningHost() {
  const auth = useAuth()
  const router = useRouter()
  const host = useRef<HTMLDivElement>(null)
  const [error, setError] = useState('')
  const mounted = useRef(true)
  const activeSession = useRef(0)
  const loginRequested = useRef(false)

  useEffect(() => {
    mounted.current = true
    const container = host.current
    if (!container) return () => { mounted.current = false }
    const shadow = container.attachShadow({ mode: 'open' })
    const root = document.createElement('div')
    root.id = 'root'
    shadow.append(root)
    const style = document.createElement('link')
    style.rel = 'stylesheet'
    style.href = '/learning-workbench/workbench.css'
    style.crossOrigin = 'anonymous'
    shadow.append(style)
    const session = ++sessionNumber
    activeSession.current = session
    void loadWorkbench(root, session).catch(failure => {
      if (mounted.current && activeSession.current === session) setError(failure instanceof Error ? failure.message : '学习工作台加载失败。')
    })
    window.dispatchEvent(new Event('aureus-learning-enter'))
    const unauthorized = (event: Event) => {
      const next = (event as CustomEvent<{ next?: unknown }>).detail?.next
      loginRequested.current = true
      requestLogin(next === '/learning' ? next : '/learning')
    }
    window.addEventListener('aureus-login-required', unauthorized)
    return () => {
      mounted.current = false
      window.dispatchEvent(new Event('aureus-learning-leave'))
      endWorkbench()
      window.removeEventListener('aureus-login-required', unauthorized)
      if (window.__aureusWorkbenchHost === root) delete window.__aureusWorkbenchHost
      if (window.__aureusWorkbenchSession === session) delete window.__aureusWorkbenchSession
    }
  }, [])

  useEffect(() => {
    if (auth.mode === 'ready') return
    endWorkbench()
    if (host.current) host.current.replaceChildren()
  }, [auth.mode])

  useEffect(() => {
    if (auth.mode === 'login' && loginRequested.current) {
      loginRequested.current = false
      void router.navigate({ to: '/auth', search: { next: '/learning' }, replace: true })
    }
  }, [auth.mode, router])

  return <section className="learning-host-page" aria-labelledby="learning-title">
    <header className="console-page-header"><h1 id="learning-title">学习</h1></header>
    {error && <div className="console-page-error" role="alert">{error}<button type="button" onClick={() => location.reload()}>重新加载学习工作台</button></div>}
    <div ref={host} className="learning-workbench-host" data-dashboard-style="aureus" aria-label="学习工作台" />
  </section>
}
