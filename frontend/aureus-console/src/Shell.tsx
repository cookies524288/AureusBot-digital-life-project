import { Link, Outlet } from '@tanstack/react-router'
import { useEffect, useState, useSyncExternalStore } from 'react'

import { logout, refreshAuth, requestPasswordChange, shutdown } from './lib/auth'
import { legacyPages } from './lib/bookmarks'
import { ConsoleLiveContext, createConsoleLive } from './lib/console-live'
import { createLiveQueryUpdates } from './lib/live-query'
import { queryClient } from './lib/query'
import { getWaitMessage, runActiveRequest, subscribeWait } from './lib/wait'
import type { LiveStatus } from './lib/ws'
import { ChatProvider } from './routes/chat/chat-context'
import { GRAPH_MEMORY_PATH, MEMORY_FLOW_PATH, MEMORY_HOME_PATH, MEMORY_INSPECTION_PATH, MEMORY_OPERATIONS_PATH, MEMORY_TRANSFER_PATH, PICTURE_MEMORY_PATH, TEXT_MEMORY_PATH } from './routes/memory/paths'

const THEME_KEY = 'aureus-theme'

export function initializeTheme() {
  try {
    document.documentElement.dataset.theme = localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light'
  } catch {
    document.documentElement.dataset.theme = 'light'
  }
}

function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')
  return <button type="button" aria-label="深色主题" aria-pressed={dark} onClick={() => {
    const theme = dark ? 'light' : 'dark'
    setDark(!dark)
    document.documentElement.dataset.theme = theme
    try { localStorage.setItem(THEME_KEY, theme) } catch {}
  }}>{dark ? '浅色' : '深色'}</button>
}

export function WaitStatus() {
  const message = useSyncExternalStore(subscribeWait, getWaitMessage)
  return <div className="console-wait" id="console-wait-status" role="status" aria-live="polite" hidden={!message}>{message}</div>
}

export function ConsoleShell() {
  const [live, setLive] = useState<LiveStatus>('connecting')
  const [liveSession] = useState(createConsoleLive)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)

  useEffect(() => {
    const updates = createLiveQueryUpdates(queryClient)
    const stop = liveSession.start({
      onStatus: setLive,
      onEvent: updates.onEvent,
      onPasswordRequired: () => { void refreshAuth() },
    })
    return () => { stop(); updates.stop() }
  }, [liveSession])

  async function perform(action: () => Promise<void>) {
    setError('')
    setPending(true)
    try {
      await runActiveRequest(action, 'save')
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="console-layout">
      <a href="#main-content" className="console-skip">跳到主要内容</a>
      <header className="console-header">
        <Link to="/overview" className="console-wordmark" aria-label="Aureus 首页">AUREUS</Link>
        <div className="console-account">
          <ThemeToggle />
          <button type="button" disabled={pending} onClick={requestPasswordChange}>修改密码</button>
          <button type="button" disabled={pending} onClick={() => void perform(logout)}>退出登录</button>
          <button type="button" disabled={pending} onClick={() => {
            if (window.confirm('确定要关闭程序吗？')) void perform(shutdown)
          }}>退出程序</button>
        </div>
      </header>
      <nav className="console-nav" aria-label="主导航">
        <div className="console-native-nav">
          <Link to="/overview">总览</Link>
          <Link to="/timeline">时间线</Link>
          <Link to="/chat">私聊</Link>
          <Link to="/people">人际</Link>
          <Link to="/monitor">观察</Link>
          <Link to="/inbox">平台</Link>
          <Link to="/config">设置</Link>
          <Link to="/persona">人设</Link>
          <Link to="/keys">密钥</Link>
          <Link to="/learning">学习</Link>
        </div>
        <details className="console-legacy-nav">
          <summary>更多页面</summary>
          <div className="console-legacy-links">
            <Link to={MEMORY_HOME_PATH}>长期记忆</Link>
            <Link to={PICTURE_MEMORY_PATH}>图片记忆</Link>
            <Link to={TEXT_MEMORY_PATH}>文字记忆</Link>
            <Link to={GRAPH_MEMORY_PATH}>关系图</Link>
            <Link to={MEMORY_TRANSFER_PATH}>记忆导入导出</Link>
            <Link to={MEMORY_FLOW_PATH}>记忆流</Link>
            <Link to={MEMORY_OPERATIONS_PATH}>记忆移除</Link>
            <Link to={MEMORY_INSPECTION_PATH}>记忆检修</Link>
            {legacyPages.map(([page, title]) => <a key={page} href={`/legacy#${page}`}>{title}</a>)}
            <Link to="/models">模型</Link>
            <Link to="/organs">器官</Link>
            <Link to="/prompts">Prompt 管理</Link>
            <a href="/legacy">旧版首页</a>
          </div>
        </details>
      </nav>
      <main className="console-main" id="main-content" tabIndex={-1}>
        {error && <p className="console-error" role="alert">{error}</p>}
        {live === 'reconnecting' && <p className="console-notice" role="status">连接中断，正在重连…</p>}
        {live === 'unavailable' && <p className="console-notice" role="status">实时连接不可用，请刷新页面重试。</p>}
        <WaitStatus />
        <ConsoleLiveContext.Provider value={liveSession.live}><ChatProvider><Outlet /></ChatProvider></ConsoleLiveContext.Provider>
      </main>
    </div>
  )
}
