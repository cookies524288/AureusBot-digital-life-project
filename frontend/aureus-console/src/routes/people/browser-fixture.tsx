import { QueryClientProvider } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from '@tanstack/react-router'
import { useState } from 'react'
import { createRoot } from 'react-dom/client'

import { refreshAuth, useAuth } from '../../lib/auth'
import { queryClient } from '../../lib/query'
import { ToastHost } from '../../notices/ToastHost'
import { PageFrame } from '../../ui'
import '../../styles.css'
import PeoplePage from './index'

function Fixture() {
  const auth = useAuth()
  const [open, setOpen] = useState(true)
  if (auth.mode !== 'ready') return <p>没有活动会话</p>
  return <ToastHost><main className="console-main">
    <button type="button" onClick={() => setOpen(value => !value)}>{open ? '离开人际' : '进入人际'}</button>
    <button type="button" onClick={() => { document.documentElement.dataset.theme = 'dark' }}>深色主题</button>
    {open && <PageFrame><PeoplePage /></PageFrame>}
  </main></ToastHost>
}

void refreshAuth()
const router = createRouter({ routeTree: createRootRoute({ component: Fixture }), history: createMemoryHistory() })
createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queryClient}><RouterProvider router={router} /></QueryClientProvider>)
