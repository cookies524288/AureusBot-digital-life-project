import { Link, Outlet, useRouterState } from '@tanstack/react-router'
import { useQueryClient } from '@tanstack/react-query'
import { Fragment, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'

import { logout, refreshAuth, refreshBotPronoun, shutdown, useAuth } from './lib/auth'
import { openTerminal, restartConsole } from './lib/console-actions'
import { ConsoleLiveContext, createConsoleLive, type ConsoleLive } from './lib/console-live'
import { desktopBridge } from './lib/desktop'
import { createLiveQueryUpdates } from './lib/live-query'
import { queryClient } from './lib/query'
import { openStartupShell } from './lib/startup'
import { currentTheme, initializeTheme, subscribeTheme, toggleTheme } from './lib/theme'
import { refreshThemePack, reportThemePackReadFailure, themePackMessage, useThemePackState } from './lib/theme-pack'
import { getWaitMessage, hasInitialReads, runActiveRequest, subscribeInitialReads, subscribeWait } from './lib/wait'
import type { LiveStatus } from './lib/ws'
import { ToastHost } from './notices/ToastHost'
import { CONNECTION_NOTICE_CATEGORY, dismissNotices, pushToast } from './notices/toast'
import { ChatProvider } from './routes/chat/chat-context'
import { BrandMark } from './ui/icons/marks'
import { Icon } from './ui/icons/Icon'
import { Button } from './ui/Button'
import { NoticeSurface } from './ui/NoticeSurface'
import { PageFrame } from './ui/PageFrame'
import { ScrollEdge } from './ui/ScrollEdge'
import { revealReadyRoute } from './ui/motion/controller'
import { useSmoothScrolling } from './ui/motion/smooth-scroll'
import { trackScrollbarEdge } from './shell-scrollbar'
import { ConfirmDialog } from './ui/ConfirmDialog'
import { SourceLicenseDialog } from './SourceLicenseDialog'
import { MEMORY_HOME_PATH } from './routes/memory/paths'
import { MONITOR_STATUS_PATH } from './routes/monitor/paths'

export { initializeTheme }

export function ThemeToggle({ label = false, className }: { label?: boolean; className?: string }) {
  const theme = useSyncExternalStore(subscribeTheme, currentTheme, () => 'light')
  const dark = theme === 'dark'
  return <Button className={className ?? 'shell-theme'}
    title={dark ? '切到浅色主题' : '切到深色主题'} aria-label="深色主题" aria-pressed={dark}
    onClick={() => toggleTheme()}><Icon className="shell-icon" name="theme" />{label && <span className="shell-label">主题</span>}</Button>
}

const sections = [
  ['', [['/overview', '总览', 'home'], ['/chat', '私聊', 'chat'], ['/monitor', '观察', 'pulse'], ['/timeline', '时间线', 'timeline'], ['/inbox', '平台', 'inbox'], ['/people', '人际', 'people']]],
  ['资源管理', [['/learning', '学习', 'learning'], [MEMORY_HOME_PATH, '长期记忆', 'memory'], ['/plugins', '插件', 'plugin']]],
  ['配置', [['/persona', '人设', 'persona'], ['/models', '模型', 'model'], ['/organs', '器官', 'organ'], ['/keys', '密钥', 'key']]],
  ['高级管理', [['/prompts', 'Prompt 管理', 'prompt'], ['/config', '设置', 'sliders']]],
] as const

export function WaitStatus() {
  const message = useSyncExternalStore(subscribeWait, getWaitMessage)
  return <div className="console-wait" id="console-wait-status" role="status" aria-live="polite" hidden={!message}>{message}</div>
}

/** 独立管理实时连接状态，避免连接状态变化触发整棵外壳重渲染。 */
function LiveConnectionBridge({ liveSession }: { liveSession: ReturnType<typeof createConsoleLive> }) {
  const [live, setLive] = useState<LiveStatus>('connecting')

  useEffect(() => {
    const updates = createLiveQueryUpdates(queryClient)
    const stop = liveSession.start({
      onStatus: setLive,
      onEvent(event) {
        updates.onEvent(event)
        const data = event.data as { section?: string } | null
        if (event.topic === 'resync' || (event.topic === 'console' && data?.section === 'theme-packs')) {
          void refreshThemePack().catch(reportThemePackReadFailure)
        }
        if (event.topic === 'resync' || (event.topic === 'console' && data?.section === 'persona')) {
          void refreshBotPronoun().catch(() => pushToast('暂时无法更新称呼。', 'error'))
        }
      },
      onPasswordRequired: () => { void refreshAuth() },
    })
    return () => { stop(); updates.stop() }
  }, [liveSession])

  // 连接性提示恢复后自动关闭，错误提示持久驻留直到手动关闭或恢复。
  useEffect(() => {
    if (live === 'reconnecting') pushToast('连接中断，正在重连…', 'error', CONNECTION_NOTICE_CATEGORY)
    else if (live === 'unavailable') pushToast('实时连接不可用，请刷新页面重试。', 'error', CONNECTION_NOTICE_CATEGORY)
    else dismissNotices(CONNECTION_NOTICE_CATEGORY)
  }, [live])

  return null
}

// Bound route-reveal waiting so slow secondary queries never freeze the shell behind inert.
const ROUTE_REVEAL_MAX_WAIT_MS = 450

// The memory and monitor workbenches own tab motion below their persistent headers.
function entrancePath(pathname: string | undefined) {
  if (pathname?.startsWith(`${MEMORY_HOME_PATH}/`)) return MEMORY_HOME_PATH
  if (pathname?.startsWith(`${MONITOR_STATUS_PATH}/`)) return MONITOR_STATUS_PATH
  return pathname
}

export function ConsoleShell() {
  const appearanceMessage = themePackMessage(useThemePackState())
  const auth = useAuth()
  const [liveSession] = useState(createConsoleLive)
  const [pending, setPending] = useState(false)
  const [showLicense, setShowLicense] = useState(false)
  const [confirmRestart, setConfirmRestart] = useState(false)
  const [confirmShutdown, setConfirmShutdown] = useState(false)
  const pathname = useRouterState({ select: state => state.location.pathname })
  const resolvedPathname = useRouterState({ select: state => state.resolvedLocation?.pathname })
  const resolvedPathnameRef = useRef(resolvedPathname)
  resolvedPathnameRef.current = resolvedPathname
  const entrance = entrancePath(pathname)
  const resolvedEntrance = entrancePath(resolvedPathname)
  const pageLayout = useRouterState({ select: state => state.matches.at(-1)?.staticData.layout })
  const page = (resolvedPathname ?? pathname).split('/')[1]
  const queries = useQueryClient()
  const navRef = useRef<HTMLElement>(null)
  const routeRef = useRef<HTMLDivElement>(null)
  const skeletonRef = useRef<HTMLDivElement>(null)

  useSmoothScrolling()
  useEffect(trackScrollbarEdge, [resolvedPathname])

  useLayoutEffect(() => {
    const strip = navRef.current?.querySelector<HTMLElement>('.shell-scroll')
    if (!strip) return
    function revealDestination() {
      const target = strip?.querySelector('[aria-current="page"]')
      if (!strip || !target || strip.scrollWidth <= strip.clientWidth) return
      const bounds = strip.getBoundingClientRect()
      const item = target.getBoundingClientRect()
      if (item.left < bounds.left || item.right > bounds.right) {
        strip.scrollLeft += item.left - bounds.left - (bounds.width - item.width) / 2
      }
    }
    // Observe the lane itself because available system actions can change its width.
    const observer = new ResizeObserver(revealDestination)
    observer.observe(strip)
    revealDestination()
    return () => observer.disconnect()
  }, [resolvedPathname])

  useLayoutEffect(() => {
    const page = routeRef.current
    const skeleton = skeletonRef.current
    if (!page || !skeleton) return
    // 保留主内容区的背景，在浏览器绘制下一帧前先隐藏旧页和加载占位。
    page.dataset.routeWaiting = ''
    page.inert = true
    if (entrance !== resolvedEntrance) return
    collapseNav()
    page.scrollTo({ top: 0, behavior: 'instant' })
    if (resolvedPathnameRef.current === '/overview' || resolvedPathnameRef.current === MONITOR_STATUS_PATH) {
      return revealReadyRoute({ page, skeleton }, () => true, () => () => {}, openStartupShell)
    }
    return revealReadyRoute({ page, skeleton }, () => !hasInitialReads() && queries.isFetching({
      type: 'active', predicate: query => query.state.data === undefined,
    }) === 0, onChange => {
      const unsubscribeQueries = queries.getQueryCache().subscribe(onChange)
      const unsubscribeReads = subscribeInitialReads(onChange)
      return () => { unsubscribeQueries(); unsubscribeReads() }
    }, openStartupShell, ROUTE_REVEAL_MAX_WAIT_MS)
  }, [entrance, resolvedEntrance, queries])

  function collapseNav() {
    if (navRef.current?.matches(':hover')) navRef.current.dataset.collapsed = 'true'
    const active = document.activeElement
    if (active instanceof HTMLElement && navRef.current?.contains(active)) active.blur()
  }

  function clearNavCollapse() {
    delete navRef.current?.dataset.collapsed
  }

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

  const live: ConsoleLive = liveSession.live

  return (
    <div className="console-layout">
      <LiveConnectionBridge liveSession={liveSession} />
      <a href="#main-content" className="console-skip">跳到主要内容</a>
      <nav ref={navRef} className="console-nav" aria-label="主导航" onPointerLeave={clearNavCollapse}>
        <div className="shell-brand"><Link to="/overview" className="shell-brand-link" aria-label="Aureus 首页" onClick={collapseNav}><BrandMark /><span className="shell-label">AureusBot</span></Link></div>
        <div className="shell-scroll">
          {sections.map(([group, items]) => <Fragment key={group}>
            {group && <div className="shell-group"><span className="shell-label">{group}</span></div>}
            {items.map(([to, text, icon]) => <Link key={to} to={to} aria-label={text} className="ui-nav-item shell-item" title={text} onClick={collapseNav}><Icon className="shell-icon" name={icon} /><span className="shell-label">{text}</span></Link>)}
          </Fragment>)}
        </div>
        <div className="shell-foot">
          {!desktopBridge && <button className="ui-nav-item shell-item" type="button" title="源码与许可" aria-label="源码与许可" aria-haspopup="dialog" onClick={() => setShowLicense(true)}>
            <Icon className="shell-icon" name="info" /><span className="shell-label">源码与许可</span>
          </button>}
          {auth.mode === 'ready' && auth.canOpenTerminal && <button className="ui-nav-item shell-item" type="button" disabled={pending} title="打开终端" aria-label="打开终端" onClick={() => void perform(openTerminal)}>
            <Icon className="shell-icon" name="terminal" /><span className="shell-label">打开终端</span>
          </button>}
          {auth.mode === 'ready' && auth.canRestart && <button className="ui-nav-item shell-item" type="button" disabled={pending} title="重启" aria-label="重启" onClick={() => setConfirmRestart(true)}>
            <Icon className="shell-icon" name="restart" /><span className="shell-label">重启</span>
          </button>}
          <button className="ui-nav-item shell-item" type="button" disabled={pending} title="退出登录" aria-label="退出登录" onClick={() => void perform(logout)}>
            <Icon className="shell-icon" name="logout" /><span className="shell-label">退出登录</span>
          </button>
          <button className="ui-nav-item shell-item" type="button" disabled={pending} title="关闭程序" aria-label="关闭程序" onClick={() => setConfirmShutdown(true)}>
            <Icon className="shell-icon" name="power" /><span className="shell-label">关机</span>
          </button>
        </div>
      </nav>
      <div className="shell-backdrop" aria-hidden="true" onClick={collapseNav} />
      <main className="console-main" id="main-content" tabIndex={-1}>
        <WaitStatus />
        {appearanceMessage && <NoticeSurface tone="warn">{appearanceMessage}</NoticeSurface>}
        <ScrollEdge className="console-route-viewport">
          <PageFrame {...pageLayout} className="console-route" ref={routeRef} data-page={page}>
            <ConsoleLiveContext.Provider value={live}><ChatProvider><Outlet /></ChatProvider></ConsoleLiveContext.Provider>
          </PageFrame>
          <PageFrame {...pageLayout} className="console-route-skeleton" ref={skeletonRef} data-page={page} aria-hidden="true" hidden>
            <div className="console-route-skeleton-content">
              <div className="console-route-skeleton-title" />
              <div className="console-route-skeleton-line" />
              <div className="console-route-skeleton-cards"><span /><span /><span /></div>
              <div className="console-route-skeleton-panel" />
            </div>
          </PageFrame>
        </ScrollEdge>
      </main>
      <ToastHost />
      {showLicense && <SourceLicenseDialog onClose={() => setShowLicense(false)} />}
      <ConfirmDialog
        open={confirmShutdown}
        title="关闭程序"
        message="确定要关闭 Aureus 吗？关闭后需要重新启动程序才能访问控制台。"
        confirmLabel="确定关机"
        danger
        pending={pending}
        onCancel={() => setConfirmShutdown(false)}
        onConfirm={async () => {
          setConfirmShutdown(false)
          await perform(shutdown)
        }}
      />
      <ConfirmDialog
        open={confirmRestart}
        title="重启程序"
        message={pending ? <span role="status">正在重启，服务恢复后会自动刷新。</span> : '确定要重启 Aureus 吗？'}
        confirmLabel="确定重启"
        pending={pending}
        onCancel={() => setConfirmRestart(false)}
        onConfirm={async () => {
          await perform(restartConsole)
          setConfirmRestart(false)
        }}
      />
    </div>
  )
}
