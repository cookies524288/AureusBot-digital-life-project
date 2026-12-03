import { Link, Outlet, useRouterState } from '@tanstack/react-router'
import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { logout, refreshAuth, requestPasswordChange, shutdown } from './lib/auth'
import { legacyPages } from './lib/bookmarks'
import { ConsoleLiveContext, createConsoleLive } from './lib/console-live'
import { createLiveQueryUpdates } from './lib/live-query'
import { queryClient } from './lib/query'
import { getWaitMessage, runActiveRequest, subscribeWait } from './lib/wait'
import type { LiveStatus } from './lib/ws'
import { ToastHost } from './notices/ToastHost'
import { CONNECTION_NOTICE_CATEGORY, dismissNotices, pushToast } from './notices/toast'
import { ChatProvider } from './routes/chat/chat-context'
import { BrandMark, ShellIcon } from './shell-icons'
import { startRouteEntrance } from './shell-motion'
import { trackScrollbarEdge } from './shell-scrollbar'
import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH } from './routes/memory/paths'

const THEME_KEY = 'aureus-theme'

export function initializeTheme() {
  try {
    document.documentElement.dataset.theme = localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light'
  } catch {
    document.documentElement.dataset.theme = 'light'
  }
}

export function ThemeToggle({ label = false }: { label?: boolean }) {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')
  return <button className="shell-theme" type="button" title="切换主题" aria-label="深色主题" aria-pressed={dark} onClick={() => {
    const theme = dark ? 'light' : 'dark'
    setDark(!dark)
    document.documentElement.dataset.theme = theme
    try { localStorage.setItem(THEME_KEY, theme) } catch {}
  }}><ShellIcon name="theme" />{label && <span>主题</span>}</button>
}

const sections = [
  ['', [['/overview', '总览', 'home'], ['/chat', '私聊', 'chat'], ['/monitor', '观察', 'pulse'], ['/timeline', '时间线', 'timeline'], ['/inbox', '平台', 'inbox'], ['/people', '人际', 'people']]],
  ['资源管理', [['/learning', '学习', 'learning'], [MEMORY_HOME_PATH, '长期记忆', 'memory']]],
  ['配置', [['/persona', '人设', 'persona'], ['/models', '模型', 'model'], ['/organs', '器官', 'organ'], ['/keys', '密钥', 'key']]],
  ['高级管理', [['/prompts', 'Prompt 管理', 'prompt'], ['/config', '设置', 'sliders']]],
] as const

export function WaitStatus() {
  const message = useSyncExternalStore(subscribeWait, getWaitMessage)
  return <div className="console-wait" id="console-wait-status" role="status" aria-live="polite" hidden={!message}>{message}</div>
}

export function ConsoleShell() {
  const [live, setLive] = useState<LiveStatus>('connecting')
  const [liveSession] = useState(createConsoleLive)
  const [pending, setPending] = useState(false)
  const pathname = useRouterState({ select: state => state.location.pathname })
  const routeRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDetailsElement>(null)

  useEffect(trackScrollbarEdge, [pathname])

  useEffect(() => {
    if (menuRef.current) menuRef.current.open = false
    if (routeRef.current) {
      routeRef.current.scrollTop = 0
      if (pathname !== '/people') return startRouteEntrance(routeRef.current)
    }
  }, [pathname])

  useEffect(() => {
    function closeMenu(event: PointerEvent) {
      if (menuRef.current?.open && !event.composedPath().includes(menuRef.current)) menuRef.current.open = false
    }
    document.addEventListener('pointerdown', closeMenu)
    return () => document.removeEventListener('pointerdown', closeMenu)
  }, [])

  useEffect(() => {
    const updates = createLiveQueryUpdates(queryClient)
    const stop = liveSession.start({
      onStatus: setLive,
      onEvent: updates.onEvent,
      onPasswordRequired: () => { void refreshAuth() },
    })
    return () => { stop(); updates.stop() }
  }, [liveSession])

  // 连接性提示恢复后自动关闭，错误提示保留到用户手动关闭（旧壳 D202）。
  useEffect(() => {
    if (live === 'reconnecting') pushToast('连接中断，正在重连…', 'error', CONNECTION_NOTICE_CATEGORY)
    else if (live === 'unavailable') pushToast('实时连接不可用，请刷新页面重试。', 'error', CONNECTION_NOTICE_CATEGORY)
    else dismissNotices(CONNECTION_NOTICE_CATEGORY)
  }, [live])

  async function perform(action: () => Promise<void>) {
    setPending(true)
    try {
      await runActiveRequest(action, 'save')
    } catch (failure) {
      pushToast(failure instanceof Error ? failure.message : String(failure), 'error')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="console-layout">
      <a href="#main-content" className="console-skip">跳到主要内容</a>
      <div className="shell-trigger" aria-hidden="true" />
      <nav className="console-nav" aria-label="主导航">
        <div className="shell-brand"><Link to="/overview" className="shell-brand-link" aria-label="Aureus 首页"><BrandMark /><span className="shell-label">AureusBot</span></Link></div>
        <div className="shell-scroll">
          {sections.map(([group, items]) => <Fragment key={group}>
            {group && <div className="shell-group"><span className="shell-label">{group}</span></div>}
            {items.map(([to, text, icon]) => <Link key={to} to={to} aria-label={text} className="shell-item" title={text}><ShellIcon name={icon} /><span className="shell-label">{text}</span></Link>)}
          </Fragment>)}
        </div>
        <div className="shell-foot">
          <details className="console-legacy-nav" ref={menuRef} onKeyDown={event => {
            if (event.key === 'Escape' && menuRef.current?.open) {
              menuRef.current.open = false
              menuRef.current.querySelector('summary')?.focus()
            }
          }}>
            <summary className="shell-item" aria-label="更多页面"><ShellIcon name="more" /><span className="shell-label">更多页面</span></summary>
            <div className="console-legacy-links">
              <Link to={PICTURE_MEMORY_PATH}>图片记忆</Link>
              <Link to={TEXT_MEMORY_PATH}>文字记忆</Link>
              <Link to={GRAPH_MEMORY_PATH}>关系图</Link>
              <Link to={MEMORY_TRANSFER_PATH}>记忆导入导出</Link>
              <Link to={MEMORY_FLOW_PATH}>记忆流</Link>
              <Link to={MEMORY_OPERATIONS_PATH}>记忆移除</Link>
              <Link to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
              <Link to="/plugins">插件</Link>
              {legacyPages.map(([page, title]) => <a key={page} href={`/legacy#${page}`}>{title}</a>)}
              <a href="/legacy">旧版首页</a>
              <div className="console-legacy-separator" />
              {pathname !== '/overview' && <ThemeToggle label />}
              <button type="button" disabled={pending} onClick={requestPasswordChange}>修改密码</button>
              <button type="button" disabled={pending} onClick={() => void perform(logout)}>退出登录</button>
            </div>
          </details>
          <button className="shell-item" type="button" disabled={pending} title="退出程序" aria-label="退出程序" onClick={() => {
            if (window.confirm('确定要关闭程序吗？')) void perform(shutdown)
          }}><ShellIcon name="logout" /><span className="shell-label">退出</span></button>
        </div>
      </nav>
      <main className="console-main" id="main-content" tabIndex={-1}>
        <WaitStatus />
        <div className="console-route" ref={routeRef} data-page={pathname.split('/')[1]}><ConsoleLiveContext.Provider value={liveSession.live}><ChatProvider><Outlet /></ChatProvider></ConsoleLiveContext.Provider></div>
      </main>
      <ToastHost />
    </div>
  )
}
