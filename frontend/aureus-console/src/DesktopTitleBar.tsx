import { useEffect, useState } from 'react'

import type { DesktopBridge } from './lib/desktop'
import { SourceLicenseDialog } from './SourceLicenseDialog'
import { WindowBar } from './ui/WindowBar'

interface ConsoleNavigation extends EventTarget {
  readonly canGoBack: boolean
  readonly canGoForward: boolean
}

function useHistoryDirections() {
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

  return available
}

export function DesktopTitleBar({ bridge }: { bridge: DesktopBridge }) {
  const [maximized, setMaximized] = useState(false)
  const [showLicense, setShowLicense] = useState(false)
  const available = useHistoryDirections()

  useEffect(() => bridge.watchMaximized(setMaximized), [bridge])

  return <>
    <WindowBar maximized={maximized}
      onOpenFolder={() => bridge.send('open-root')}
      onBack={available.back ? () => history.back() : undefined}
      onForward={available.forward ? () => history.forward() : undefined}
      onInformation={() => setShowLicense(true)}
      onMinimize={() => bridge.send('minimize')}
      onToggleMaximized={() => bridge.send('toggle-maximize')}
      onHide={() => bridge.send('hide')} />
    {showLicense && <SourceLicenseDialog onClose={() => setShowLicense(false)} />}
  </>
}
