import { QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'

import { DesktopTitleBar } from './DesktopTitleBar'
import { initializeTheme } from './Shell'
import { refreshAuth, showShutdown } from './lib/auth'
import { prepareEntryLocation } from './lib/bookmarks'
import { initializeDensity } from './lib/density'
import { desktopBridge } from './lib/desktop'
import { initializeFont } from './lib/font'
import { claimLauncherReceipt, watchLauncherExit } from './lib/launcher'
import { queryClient } from './lib/query'
import { initializeThemePack } from './lib/theme-pack'
import { createConsoleRouter } from './router'
import { TooltipHost } from './ui/FieldHelp'
import './styles.css'

const receipt = claimLauncherReceipt()
if (prepareEntryLocation()) {
  initializeTheme()
  initializeFont()
  initializeDensity()
  const host = document.getElementById('root')
  if (!host) throw new Error('Aureus 控制台缺少挂载节点。')
  void refreshAuth()
  if (receipt) watchLauncherExit(receipt, showShutdown)
  void initializeThemePack().then(() => createRoot(host).render(
    <QueryClientProvider client={queryClient}>
      <TooltipHost />
      {desktopBridge && <DesktopTitleBar bridge={desktopBridge} />}
      <RouterProvider router={createConsoleRouter()} />
    </QueryClientProvider>,
  ))
}
