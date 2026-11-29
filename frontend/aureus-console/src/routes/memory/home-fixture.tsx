import { QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'

import { refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import '../../styles.css'
import MemoryHome from './home'
import MemoryInspectionView from './inspection'
import { MEMORY_INSPECTION_PATH, PROFILE_MAINTENANCE_PATH, TEXT_MEMORY_PATH } from './paths'
import ProfileMaintenanceView from './profiles'
import TextMemoryRoute from './text-route'

const fixture = '/__pictures/src/routes/memory/home-fixture.html'

function Frame() {
  const auth = useAuth()
  if (auth.mode !== 'ready') return <p>{auth.mode === 'checking' ? '正在检查登录' : '需要登录'}</p>
  return <main className="console-main">
    <button type="button" onClick={() => router.history.push(fixture)}>返回候选主页</button>
    <Outlet />
  </main>
}

const root = createRootRoute({ component: Frame })
const router = createRouter({ routeTree: root.addChildren([
  createRoute({ getParentRoute: () => root, path: fixture, component: MemoryHome }),
  createRoute({ getParentRoute: () => root, path: MEMORY_INSPECTION_PATH, component: MemoryInspectionView }),
  createRoute({ getParentRoute: () => root, path: TEXT_MEMORY_PATH, component: TextMemoryRoute }),
  createRoute({ getParentRoute: () => root, path: PROFILE_MAINTENANCE_PATH, component: ProfileMaintenanceView }),
]) })

void refreshAuth()
createRoot(document.getElementById('fixture')!).render(<QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>)
