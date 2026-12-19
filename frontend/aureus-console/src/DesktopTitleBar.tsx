import { useEffect, useState } from 'react'

import type { DesktopBridge } from './lib/desktop'
import { SourceLicenseDialog } from './SourceLicenseDialog'
import { IconButton } from './ui/Button'

interface ConsoleNavigation extends EventTarget {
  readonly canGoBack: boolean
  readonly canGoForward: boolean
}

function HistoryButtons() {
  // Navigation exposes only contiguous same-origin history, excluding the launcher startup page.
  const { navigation } = window as typeof window & { navigation: ConsoleNavigation }
  const readHistory = () => ({ back: navigation.canGoBack, forward: navigation.canGoForward })
  const [available, setAvailable] = useState(readHistory)

  useEffect(() => {
    const update = () => setAvailable(readHistory())
    navigation.addEventListener('currententrychange', update)
    update()
    return () => navigation.removeEventListener('currententrychange', update)
  }, [navigation])

  return <>
    <IconButton variant="ghost" icon="chevronRight" className="desktop-back" label="后退" title=""
      disabled={!available.back} onClick={() => history.back()} />
    <IconButton variant="ghost" icon="chevronRight" label="前进" title=""
      disabled={!available.forward} onClick={() => history.forward()} />
  </>
}

export function DesktopTitleBar({ bridge }: { bridge: DesktopBridge }) {
  const [maximized, setMaximized] = useState(false)
  const [showLicense, setShowLicense] = useState(false)

  useEffect(() => bridge.watchMaximized(setMaximized), [bridge])

  return <>
    <header className="desktop-titlebar" aria-label="窗口操作">
      <IconButton variant="ghost" icon="folder" label="打开根目录" title="" onClick={() => bridge.send('open-root')} />
      <HistoryButtons />
      <IconButton variant="ghost" icon="info" label="源码与许可" title="" aria-haspopup="dialog" onClick={() => setShowLicense(true)} />
      <div className="desktop-drag" aria-hidden="true" />
      <IconButton variant="ghost" icon="minimize" label="最小化" title="" onClick={() => bridge.send('minimize')} />
      <IconButton variant="ghost" icon={maximized ? 'restore' : 'maximize'} label={maximized ? '还原窗口' : '最大化'}
        title="" onClick={() => bridge.send('toggle-maximize')} />
      <IconButton variant="ghost" icon="close" label="关闭到托盘" title="" onClick={() => bridge.send('hide')} />
    </header>
    {showLicense && <SourceLicenseDialog onClose={() => setShowLicense(false)} />}
  </>
}
