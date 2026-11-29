import { QueryClientProvider } from '@tanstack/react-query'
import { createRootRoute, createRoute, createRouter, Link, Outlet, RouterProvider } from '@tanstack/react-router'
import { createRoot } from 'react-dom/client'

import { refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import ConfigPage from '../config'
import QQSettings from '../inbox/qq-settings'
import OrgansPage from './index'
import '../../styles.css'

function Fixture() {
  const auth = useAuth()
  if (auth.mode !== 'ready') return <p>没有活动会话</p>
  return <main className="console-main">
    <nav aria-label="候选导航"><Link to="/">候选首页</Link> <a href="/config" onClick={event => {
      event.preventDefault(); void router.navigate({ to: '/config', search: {} })
    }}>普通设置</a> <button type="button" onClick={() => router.history.push('/organs')}>打开器官</button>{' '}
      <button type="button" onClick={() => router.history.push('/inbox-qq-fixture')}>打开平台 QQ 设置</button>{' '}
      <button type="button" onClick={() => { document.documentElement.dataset.theme = 'dark' }}>深色主题</button></nav>
    <Outlet />
  </main>
}

const root = createRootRoute({ component: Fixture })
const home = createRoute({ getParentRoute: () => root, path: '/', component: () => <h1>候选首页</h1> })
const organs = createRoute({ getParentRoute: () => root, path: '/organs', component: OrgansPage })
const config = createRoute({ getParentRoute: () => root, path: '/config', component: ConfigPage,
  validateSearch: (search: Record<string, unknown>) => typeof search.focus === 'string' ? { focus: search.focus } : {} })
const qq = createRoute({ getParentRoute: () => root, path: '/inbox-qq-fixture', component: () =>
  <QQSettings onBack={() => router.history.push('/organs')} /> })
const router = createRouter({ routeTree: root.addChildren([home, organs, config, qq]) })

void refreshAuth()
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}>
  <RouterProvider router={router} />
</QueryClientProvider>)
