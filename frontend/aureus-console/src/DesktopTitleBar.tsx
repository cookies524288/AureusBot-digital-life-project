import { useEffect, useState } from 'react'

import type { DesktopBridge } from './lib/desktop'
import { SourceLicenseDialog } from './SourceLicenseDialog'
import { IconButton } from './ui/Button'

export function DesktopTitleBar({ bridge }: { bridge: DesktopBridge }) {
  const [maximized, setMaximized] = useState(false)
  const [showLicense, setShowLicense] = useState(false)

  useEffect(() => bridge.watchMaximized(setMaximized), [bridge])

  return <>
    <header className="desktop-titlebar" aria-label="窗口操作">
      <IconButton variant="ghost" icon="folder" label="打开根目录" title="" onClick={() => bridge.send('open-root')} />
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
