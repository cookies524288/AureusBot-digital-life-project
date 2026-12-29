import { Outlet, useRouterState } from '@tanstack/react-router'
import { useEffect, useState, useSyncExternalStore } from 'react'

import { getAuth, logout, refreshAuth, refreshBotPronoun, shutdown, useAuth } from './lib/auth'
import { openTerminal, restartConsole } from './lib/console-actions'
import { ConsoleLiveContext, createConsoleLive } from './lib/console-live'
import { desktopBridge } from './lib/desktop'
import { createLiveQueryUpdates } from './lib/live-query'
import { queryClient } from './lib/query'
import { currentTheme, initializeTheme, subscribeTheme, toggleTheme } from './lib/theme'
import { refreshThemePack, themePackMessage, useThemePackState } from './lib/theme-pack'
import { getWaitMessage, runActiveRequest, subscribeWait } from './lib/wait'
import type { LiveStatus } from './lib/ws'
import { ToastHost } from './notices/ToastHost'
import { CONNECTION_NOTICE_CATEGORY, dismissNotices, pushToast } from './notices/toast'
import { ChatProvider } from './routes/chat/chat-context'
import { PluginRuntimeProvider } from './plugins/PluginRuntime'
import { AppShell, ThemeSwitch, type NavigationCommand } from './ui/AppShell'
import { NoticeDeck, NoticeWait } from './ui/NoticeCard'
import { Text } from './ui/Composites'
import { ConfirmDialog } from './ui/ConfirmDialog'
import { SourceLicenseDialog } from './SourceLicenseDialog'
import { MEMORY_HOME_PATH } from './routes/memory/paths'
import { MONITOR_STATUS_PATH } from './routes/monitor/paths'

export { initializeTheme }

export function ThemeToggle() {
  const theme = useSyncExternalStore(subscribeTheme, currentTheme, () => 'light')
  return <ThemeSwitch dark={theme === 'dark'} onToggle={toggleTheme} />
}

const sections = [
  ['', [['/overview', '总览', 'home'], ['/chat', '私聊', 'chat'], ['/monitor', '观察', 'pulse'], ['/timeline', '时间线', 'timeline'], ['/inbox', '平台', 'inbox'], ['/people', '人际', 'people']]],
  ['资源管理', [['/learning', '学习', 'learning'], [MEMORY_HOME_PATH, '长期记忆', 'memory'], ['/plugins', '插件', 'plugin'], ['/data-management', '数据管理', 'folder']]],
  ['配置', [['/persona', '人设', 'persona'], ['/models', '模型', 'model'], ['/organs', '器官', 'organ'], ['/keys', '密钥', 'key']]],
  ['高级管理', [['/prompts', '提示词模板', 'prompt'], ['/config', '设置', 'sliders']]],
] as const

export function WaitStatus() {
  const message = useSyncExternalStore(subscribeWait, getWaitMessage)
  return <NoticeDeck active={Boolean(message)}><NoticeWait id="console-wait-status" message={message} /></NoticeDeck>
}

/** 独立管理实时连接状态，避免连接状态变化触发整棵外壳重渲染。 */
function LiveConnectionBridge({ liveSession }: { liveSession: ReturnType<typeof createConsoleLive> }) {
  const [live, setLive] = useState<LiveStatus>('connecting')

  useEffect(() => {
    const updates = createLiveQueryUpdates(queryClient)
    const session = getAuth()
    let pronounRevision = 0
    const stop = liveSession.start({
      onStatus: setLive,
      onEvent(event) {
        updates.onEvent(event)
        const data = event.data as { section?: string } | null
        if (event.topic === 'resync' || (event.topic === 'console' && data?.section === 'theme-packs')) {
          void refreshThemePack().then(() => {
            if (getAuth() === session) dismissNotices('shell', 'theme-read')
          }, error => {
            if (getAuth() === session) pushToast(error instanceof Error ? error.message : String(error), 'error', 'shell', 'theme-read')
          })
        }
        if (event.topic === 'resync' || (event.topic === 'console' && data?.section === 'persona')) {
          const revision = ++pronounRevision
          void refreshBotPronoun().then(() => {
            if (getAuth() === session && revision === pronounRevision) dismissNotices('shell', 'pronoun')
          }, () => {
            if (getAuth() === session && revision === pronounRevision) pushToast('暂时无法更新称呼。', 'error', 'shell', 'pronoun')
          })
        }
      },
      onPasswordRequired: () => { void refreshAuth() },
    })
    return () => { stop(); updates.stop() }
  }, [liveSession])

  // 连接性提示恢复后自动关闭，错误提示持久驻留直到手动关闭或恢复。
  useEffect(() => {
    if (live === 'reconnecting') pushToast('连接中断，正在重连…', 'error', CONNECTION_NOTICE_CATEGORY)
    else if (live === 'unavailable') pushToast('实时连接不可用，请刷新页面重试。', 'error', CONNECTION_NOTICE_CATEGORY, 'live', true)
    else dismissNotices(CONNECTION_NOTICE_CATEGORY)
  }, [live])

  return null
}

// The memory and monitor workbenches own tab motion below their persistent headers.
function entrancePath(pathname: string | undefined): string | undefined {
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
  const [actionError, setActionError] = useState('')
  const pathname = useRouterState({ select: state => state.location.pathname })
  const resolvedPathname = useRouterState({ select: state => state.resolvedLocation?.pathname })
  const entrance = entrancePath(pathname)!
  const resolvedEntrance = entrancePath(resolvedPathname)
  const pageLayout = useRouterState({ select: state => state.matches.at(-1)?.staticData.layout })
  const page = (resolvedPathname ?? pathname).split('/')[1]
  useEffect(() => {
    if (appearanceMessage) pushToast(appearanceMessage, 'error', 'shell', 'theme')
    else dismissNotices('shell', 'theme')
  }, [appearanceMessage])

  async function perform(action: () => Promise<void>) {
    const session = getAuth()
    const operation = action === logout ? 'logout' : 'terminal'
    const modal = action === shutdown || action === restartConsole
    setActionError('')
    setPending(true)
    try {
      await runActiveRequest(action, 'save')
      if (getAuth() === session && !modal) dismissNotices('shell', operation)
    } catch (failure) {
      if (getAuth() !== session) return
      const message = failure instanceof Error ? failure.message : String(failure)
      if (modal) setActionError(message)
      else pushToast(message, 'error', 'shell', operation)
    } finally {
      setPending(false)
    }
  }

  const commands: NavigationCommand[] = []
  if (!desktopBridge) commands.push({ label: '源码与许可', icon: 'info', dialog: true, onSelect: () => setShowLicense(true) })
  if (auth.mode === 'ready' && auth.canOpenTerminal) {
    commands.push({ label: '打开终端', icon: 'terminal', disabled: pending, onSelect: () => void perform(openTerminal) })
  }
  if (auth.mode === 'ready' && auth.canRestart) {
    commands.push({ label: '重启', icon: 'restart', dialog: true, disabled: pending, onSelect: () => setConfirmRestart(true) })
  }
  commands.push(
    { label: '退出登录', icon: 'logout', disabled: pending, onSelect: () => void perform(logout) },
    { label: '关机', title: '关闭程序', icon: 'power', dialog: true, disabled: pending, onSelect: () => setConfirmShutdown(true) },
  )

  const dialogs = <>
    {showLicense && <SourceLicenseDialog onClose={() => setShowLicense(false)} />}
    <ConfirmDialog
      open={confirmShutdown}
      title="关闭程序"
      message={actionError ? <Text role="alert">{actionError}</Text> : '关闭 Aureus 后，需要重新启动程序才能访问控制台。'}
      confirmLabel="确定关机"
      danger
      pending={pending}
      onCancel={() => { setConfirmShutdown(false); setActionError('') }}
      onConfirm={() => perform(shutdown)}
    />
    <ConfirmDialog
      open={confirmRestart}
      title="重启程序"
      message={actionError ? <Text role="alert">{actionError}</Text>
        : pending ? <Text role="status">正在重启，服务恢复后会自动刷新。</Text> : '确定要重启 Aureus 吗？'}
      confirmLabel="确定重启"
      pending={pending}
      onCancel={() => { setConfirmRestart(false); setActionError('') }}
      onConfirm={() => perform(restartConsole)}
    />
  </>
  return <PluginRuntimeProvider>
    <ToastHost>
      <AppShell navigation={{
        home: { to: '/overview', label: 'Aureus 首页', name: 'AureusBot' },
        sections, commands, current: resolvedPathname,
      }} route={{ name: page, destination: entrance, resolved: resolvedEntrance, layout: pageLayout }}
        dialogs={dialogs}>
        <LiveConnectionBridge liveSession={liveSession} />
        <ConsoleLiveContext.Provider value={liveSession.live}><ChatProvider><Outlet /></ChatProvider></ConsoleLiveContext.Provider>
      </AppShell>
    </ToastHost>
  </PluginRuntimeProvider>
}
