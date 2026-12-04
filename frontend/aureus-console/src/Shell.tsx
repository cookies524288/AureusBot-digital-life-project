import { Link, Outlet, useRouterState } from '@tanstack/react-router'
import { Fragment, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { logout, refreshAuth, requestPasswordChange, shutdown } from './lib/auth'
import { ConsoleLiveContext, createConsoleLive, type ConsoleLive } from './lib/console-live'
import { createLiveQueryUpdates } from './lib/live-query'
import { queryClient } from './lib/query'
import { currentTheme, initializeTheme, subscribeTheme, toggleTheme } from './lib/theme'
import { getWaitMessage, runActiveRequest, subscribeWait } from './lib/wait'
import type { LiveStatus } from './lib/ws'
import { ToastHost } from './notices/ToastHost'
import { CONNECTION_NOTICE_CATEGORY, dismissNotices, pushToast } from './notices/toast'
import { ChatProvider } from './routes/chat/chat-context'
import { BrandMark, ShellIcon } from './shell-icons'
import { startRouteEntrance } from './shell-motion'
import { trackScrollbarEdge } from './shell-scrollbar'
import { ConfirmDialog } from './ui/ConfirmDialog'
import {
  GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH,
  MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH,
} from './routes/memory/paths'

export { initializeTheme }

export function ThemeToggle({ label = false, className }: { label?: boolean; className?: string }) {
  const theme = useSyncExternalStore(subscribeTheme, currentTheme, () => 'light')
  const dark = theme === 'dark'
  return (
    <button
      className={className ?? 'shell-theme'}
      type="button"
      title={dark ? '切到浅色主题' : '切到深色主题'}
      aria-label="深色主题"
      aria-pressed={dark}
      onClick={() => toggleTheme()}
    >
      <ShellIcon name="theme" />
      {label && <span className="shell-label">主题</span>}
    </button>
  )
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
      onEvent: updates.onEvent,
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

export function ConsoleShell() {
  const [liveSession] = useState(createConsoleLive)
  const [pending, setPending] = useState(false)
  const [confirmShutdown, setConfirmShutdown] = useState(false)
  // 滚动置顶与入场动画按已解析路由触发，避免加载过渡期误触发。
  const pathname = useRouterState({ select: state => state.resolvedLocation?.pathname ?? state.location.pathname })
  const navRef = useRef<HTMLElement>(null)
  const routeRef = useRef<HTMLDivElement>(null)
  const menuRef = useRef<HTMLDetailsElement>(null)

  useEffect(trackScrollbarEdge, [pathname])

  useEffect(() => {
    collapseNav()
    if (routeRef.current) {
      routeRef.current.scrollTop = 0
      return startRouteEntrance(routeRef.current)
    }
  }, [pathname])

  useEffect(() => {
    function closeMenu(event: PointerEvent) {
      if (menuRef.current?.open && !event.composedPath().includes(menuRef.current)) menuRef.current.open = false
    }
    document.addEventListener('pointerdown', closeMenu)
    return () => document.removeEventListener('pointerdown', closeMenu)
  }, [])

  function collapseNav() {
    if (menuRef.current) menuRef.current.open = false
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
            {items.map(([to, text, icon]) => <Link key={to} to={to} aria-label={text} className="shell-item" title={text} onClick={collapseNav}><ShellIcon name={icon} /><span className="shell-label">{text}</span></Link>)}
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
              <Link to={PICTURE_MEMORY_PATH} onClick={collapseNav}>图片记忆</Link>
              <Link to={TEXT_MEMORY_PATH} onClick={collapseNav}>文字记忆</Link>
              <Link to={GRAPH_MEMORY_PATH} onClick={collapseNav}>关系图</Link>
              <Link to="/memory/profiles" onClick={collapseNav}>人物画像</Link>
              <Link to={MEMORY_TRANSFER_PATH} onClick={collapseNav}>记忆导入导出</Link>
              <Link to={MEMORY_FLOW_PATH} onClick={collapseNav}>记忆流</Link>
              <Link to={MEMORY_OPERATIONS_PATH} onClick={collapseNav}>移除记录</Link>
              <Link to={MEMORY_INSPECTION_PATH} onClick={collapseNav}>记忆检修</Link>
            </div>
          </details>
          <ThemeToggle label className="shell-item" />
          <button className="shell-item" type="button" disabled={pending} title="修改密码" aria-label="修改密码" onClick={requestPasswordChange}>
            <ShellIcon name="password" /><span className="shell-label">修改密码</span>
          </button>
          <button className="shell-item" type="button" disabled={pending} title="退出登录" aria-label="退出登录" onClick={() => void perform(logout)}>
            <ShellIcon name="logout" /><span className="shell-label">退出登录</span>
          </button>
          <button className="shell-item" type="button" disabled={pending} title="关闭程序" aria-label="关闭程序" onClick={() => setConfirmShutdown(true)}>
            <ShellIcon name="power" /><span className="shell-label">关机</span>
          </button>
        </div>
      </nav>
      <div className="shell-backdrop" aria-hidden="true" onClick={collapseNav} />
      <main className="console-main" id="main-content" tabIndex={-1}>
        <WaitStatus />
        <div className="console-route" ref={routeRef} data-page={pathname.split('/')[1]}>
          <ConsoleLiveContext.Provider value={live}><ChatProvider><Outlet /></ChatProvider></ConsoleLiveContext.Provider>
        </div>
      </main>
      <ToastHost />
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
    </div>
  )
}
