import { QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'
import { refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import ProfileMaintenanceView from './profiles'
import '../../styles.css'

function Candidate() {
  const session = useAuth()
  return session.mode === 'ready' ? <ProfileMaintenanceView /> : <p>{session.mode === 'checking' ? '正在检查登录' : '需要登录'}</p>
}

const root = document.getElementById('fixture')
if (!root) throw Error('缺少画像候选挂载点。')
const rootRoute = createRootRoute()
const route = createRoute({ getParentRoute: () => rootRoute, path: '/__profiles/src/routes/memory/profile-fixture.html', component: Candidate })
const router = createRouter({ routeTree: rootRoute.addChildren([route]) })
void refreshAuth()
createRoot(root).render(<QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>)
