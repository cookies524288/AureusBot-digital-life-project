import { QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from '@tanstack/react-router'
import { useState } from 'react'
import { createRoot } from 'react-dom/client'

import { refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import MonitorPage, { LogsPanel, StatusPanel } from './index'
import { monitorDestination, MONITOR_LOGS_PATH, MONITOR_STATUS_PATH } from './paths'
import '../../styles.css'

function Fixture() {
  const auth = useAuth()
  const [open, setOpen] = useState(true)
  if (auth.mode !== 'ready') return <p>没有活动会话</p>
  return <main className="console-main">
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开观察' : '进入观察'}</button>
    <button type="button" onClick={() => { document.documentElement.dataset.theme = 'dark' }}>深色主题</button>
    {open && <Outlet />}
  </main>
}

const destination = monitorDestination(location.pathname, location.hash)
if (destination) history.replaceState(history.state, '', destination)
const rootRoute = createRootRoute({ component: Fixture })
const monitorLayoutRoute = createRoute({ getParentRoute: () => rootRoute, id: 'monitor-workbench', component: MonitorPage })
const statusRoute = createRoute({ getParentRoute: () => monitorLayoutRoute, path: MONITOR_STATUS_PATH, component: StatusPanel })
const logsRoute = createRoute({ getParentRoute: () => monitorLayoutRoute, path: MONITOR_LOGS_PATH, component: LogsPanel })
const router = createRouter({ routeTree: rootRoute.addChildren([monitorLayoutRoute.addChildren([statusRoute, logsRoute])]) })

void refreshAuth()
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}>
  <RouterProvider router={router} />
</QueryClientProvider>)
